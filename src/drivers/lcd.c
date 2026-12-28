/* VeedPack: the screen. Registers, start sequence and times: docs/hardware/display.md
 *
 * The panel is mounted sideways and has a picture memory of its own. Interrupts lead a picture through these steps:
 *
 *   TURNING   the rotator writes it, turned by a quarter, into a buffer of this driver
 *   WAITING   for the pulse that the panel gives before it shows its memory from the start again. The transfer is faster than the
 *             panel, so with this start nobody ever sees parts of two pictures
 *   SENDING   the display block sends the buffer to the panel
 *   FREE
 *
 * No step takes longer than PATIENCE. If one does, the next thread that needs the screen goes on without the part that does not
 * answer (rescue). */
#include "drv.h"

#define BYTES (LCD_W * LCD_H * 2)
#define PATIENCE 50                                         /* ms */
#define REST 120                                            /* ms that the panel needs after its supply has come up and between sleeping and waking */

/* ---- registers ---- */
#define ROTATOR(o) REG(0xC0240000 + (o))
enum { FROM = 0x00, TO = 0x04, WIDTH = 0x08, HEIGHT = 0x0C, MODE = 0x10, START = 0x14, CLEAR = 0x18, TELL = 0x1C, FROM_TOO = 0x20, RESET = 0x24 };
enum { BASIC = 1 << 9, GO = 1 << 11, RGB565 = 2 << 12, ALWAYS = 1 << 16 };          /* MODE; direction 0 = a quarter clockwise */

#define DISPLAY(o) REG(0xD0500000 + (o))
enum { ENABLE = 0x188, FLAGS = 0x18C, PICTURE = 0x1E0, SOURCE = 0x1FC, OUTPUT = 0x2C0, OPTIONS = 0x3C8 };
#define OVER (1 << 19)                                      /* in ENABLE and FLAGS: the picture has been sent */
#define SEND 1                                              /* in OUTPUT, 0 again at the end */

#define EXTERNAL 0xD0100020                                 /* external interrupts; number 0 is the pulse of the panel */
enum { PULSE_ON = 1 << 0, PULSE_EDGE = 1 << 3, PULSE_FLAG = 1 << 6, ALL_FLAGS = 7 << 6 };             /* flags: writing 1 clears, 0 keeps */

#define PORT_A 0xC0000004                                   /* output values; bits 7:0 are the data lines of the panel */
#define PIN_USE 0xC0000108                                  /* which unit uses which pins */
#define OUTPUT_CLOCK 0xD0000074
enum { IRQ_PULSE = 0x26, IRQ_DISPLAY = 0x3B, IRQ_ROTATOR = 0x40 };
enum { PIN_RD = 0x10, PIN_RS = 0x11, PIN_CS = 0x12, PIN_WR = 0x13 };

/* ---- commands of the panel ---- */
enum { SLEEP = 0x10, AWAKE = 0x11, DARK = 0x28, BRIGHT = 0x29, WRITE = 0x2C };      /* WRITE: pixels follow, from the first one on */

static const u8 start_sequence[] = {                        /* number of parameters, command, parameters */
    2, 0xFD, 0x06, 0x08,
    2, 0x61, 0x07, 0x04,
    3, 0x62, 0x00, 0x44, 0x40,
    3, 0x65, 0x08, 0x10, 0x21,
    3, 0x66, 0x08, 0x10, 0x21,
    2, 0x67, 0x21, 0x40,
    4, 0x68, 0x9F, 0x30, 0x2A, 0x21,
    3, 0xB1, 0x0F, 0x02, 0x04,
    1, 0xB4, 0x01,
    4, 0xB5, 0x02, 0x02, 0x0A, 0x14,
    5, 0xB6, 0x44, 0x00, 0x9F, 0x00, 0x02,
    2, 0xE6, 0x00, 0xFF,
    6, 0xE7, 0x01, 0x04, 0x03, 0x03, 0x00, 0x12,
    3, 0xE8, 0x00, 0x70, 0x00,
    1, 0xEC, 0x52,
    1, 0xDF, 0x11,
    8, 0xE0, 0x04, 0x05, 0x0C, 0x0F, 0x0E, 0x10, 0x0C, 0x16,
    8, 0xE3, 0x16, 0x13, 0x10, 0x0D, 0x0E, 0x09, 0x04, 0x05,
    2, 0xE1, 0x37, 0x79,
    2, 0xE4, 0x7F, 0x37,
    6, 0xE2, 0x26, 0x1F, 0x23, 0x36, 0x38, 0x3F,
    6, 0xE5, 0x3F, 0x3A, 0x36, 0x20, 0x27, 0x26,
    2, 0xF6, 0x01, 0x30,
    3, 0xF1, 0x01, 0x01, 0x20,
    2, 0xFD, 0xFA, 0xFC,
    1, 0x3A, 0x55,                                          /* 16 bits per pixel */
    1, 0x35, 0x00,                                          /* a pulse at the start of every pause */
    1, 0x36, 0x00,
};

/* ---- state ---- */
static enum { FREE, TURNING, WAITING, SENDING, STUCK } state;
static struct sem idle = { 1, { 0 } };                      /* 1 = no picture is on its way */
static u32 since;                                           /* ms, when the state has begun */
static u32 pulse;                                           /* ms, the last one from the panel */
static const u16 *source;
static u16 *turned;                                         /* the buffer for the panel; keeps the last picture */
static bool started, asleep, light, lamp;
static u32 resting;                                         /* ms, since when the panel sleeps; 0 = since the start */
static bool dead;                                           /* lcd_show_raw: no kernel is left that could wait for us */

/* ---------------------------------------------------------------- panel */

static void pause(u32 ms)
{
    if (dead) delay_us(ms * 1000);
    else sleep_ms(ms);
}

static void bus(u32 data, u32 byte)                         /* one byte by switching the pins; only possible while the display block is off */
{
    pin_write(PIN_CS, 0);
    pin_write(PIN_RS, data);
    reg_change(PORT_A, 0xFF, byte);
    pin_write(PIN_WR, 0);
    pin_write(PIN_WR, 1);                                   /* now the panel takes it */
    pin_write(PIN_CS, 1);
}

static void command(u32 c) { bus(0, c); }

static void display_off(void)
{
    u32 i;
    for (i = 0; i < 50 && DISPLAY(OUTPUT) & SEND; i++) delay_us(1);     /* the last dots after the interrupt, if there are any */
    DISPLAY(OUTPUT) = 0;
    DISPLAY(SOURCE) = 0;
    DISPLAY(ENABLE) = 0;
    DISPLAY(FLAGS) = OVER | 0xFFFF;
    DISPLAY(OPTIONS) &= ~(1 << 21);
}

static void display_on(void)                                /* the values and their order are known to work, the meaning of some is not known */
{
    DISPLAY(OUTPUT) = 0x2004;                               /* 8 data lines, clock = SYSCLK / 3 */
    DISPLAY(0x2E4) = 0;
    DISPLAY(0x2D8) = 2;
    DISPLAY(0x2C8) = 2;
    DISPLAY(0x2D4) = LCD_W - 1;
    DISPLAY(0x2C4) = LCD_H - 1;
    DISPLAY(0x2DC) = 1;
    DISPLAY(0x2CC) = 1;
    DISPLAY(OPTIONS) &= ~(3 << 10);
    DISPLAY(OUTPUT) = 0x20D4;                               /* + a panel with a memory of its own. From now on the pins belong to this block */
    DISPLAY(SOURCE) = 0x01000080;                           /* RGB565 from the RAM */
    DISPLAY(FLAGS) = OVER;
    DISPLAY(ENABLE) = OVER;
}

static void wake_up(void)                                   /* the panel, from the sleep after its start or after lcd_sleep */
{
    u32 t = now_ms() - resting;
    if (t < REST) pause(REST - t);
    command(AWAKE);
}

/* Clocks, supplies and the pins of light and lamp are ready since system_init. All this is also right for a panel that has kept running
 * while the chip or only the program was restarted. */
static void panel_start(void)
{
    const u8 *p = start_sequence, *end = p + sizeof start_sequence;
    u32 i, n;
    display_off();
    reg_change(OUTPUT_CLOCK, 0, 3 << 6);
    reg_change(PIN_USE, 1 << 27 | 1 << 13, 0);              /* the bus is at the pins 0 to 7 and 0x11 to 0x13 */
    reg_change(PORT_A, 0xFF, 0);
    for (i = 0; i < 8; i++) pin_setup(i, PIN_OUT);
    for (i = PIN_RD; i <= PIN_WR; i++) { pin_write(i, 1); pin_setup(i, PIN_OUT); }
    while (p < end) {
        n = *p++;
        command(*p++);
        while (n--) bus(1, *p++);
    }
    wake_up();
    pause(200);
    command(BRIGHT);
    pause(10);
    command(WRITE);
    asleep = false;
    started = true;
}

/* ---------------------------------------------------------------- the way of a picture. Everything here runs with interrupts off */

static void enter(u32 s)
{
    state = s;
    since = now_ms();
}

static void leave(void)
{
    enter(FREE);
    sem_post(&idle);
}

static void turn_start(const u16 *picture)
{
    enter(TURNING);
    ROTATOR(MODE) = 0;
    ROTATOR(MODE) = BASIC;
    ROTATOR(CLEAR) = 1;
    ROTATOR(TELL) = 1;
    ROTATOR(MODE) = ALWAYS | BASIC;
    ROTATOR(WIDTH) = LCD_W;
    ROTATOR(HEIGHT) = LCD_H;
    ROTATOR(FROM) = (u32)picture;
    ROTATOR(FROM_TOO) = (u32)picture;
    ROTATOR(TO) = (u32)turned;
    ROTATOR(MODE) = ALWAYS | BASIC | RGB565;
    ROTATOR(MODE) = ALWAYS | BASIC | RGB565 | GO;
    ROTATOR(START) = 1;
}

static void send(void)
{
    enter(SENDING);
    DISPLAY(PICTURE) = (u32)turned;
    DISPLAY(OUTPUT) |= SEND;
}

static void turned_ready(void)
{
    if (asleep) leave();                                    /* the panel gets it when it wakes up */
    else if (now_ms() - pulse >= PATIENCE) send();          /* there are no pulses at the moment */
    else enter(WAITING);
}

static void rotator_interrupt(void)
{
    ROTATOR(CLEAR) = 1;
    if (state == TURNING) turned_ready();
}

static void pulse_interrupt(void)
{
    reg_change(EXTERNAL, ALL_FLAGS, PULSE_FLAG);
    pulse = now_ms();
    if (state == WAITING) send();
}

static void display_interrupt(void)
{
    u32 flags = DISPLAY(FLAGS);
    DISPLAY(FLAGS) = flags;
    if (flags & OVER && state == SENDING) leave();
}

/* ---------------------------------------------------------------- when something does not answer */

static void turn(const u16 *from, u16 *to)                  /* what the rotator does, but about ten times as slow */
{
    u32 x, y;
    for (x = 0; x < LCD_W; x++) for (y = LCD_H; y--; ) *to++ = from[y * LCD_W + x];
    cache_flush();
}

static void rotator_stop(void)
{
    u32 i;
    ROTATOR(RESET) = 1;
    for (i = 0; i < 50 && ROTATOR(RESET) & 1; i++) delay_us(1);
    ROTATOR(CLEAR) = 1;
}

static void display_restart(void)                           /* a transfer that was broken off leaves the panel somewhere in the middle */
{
    display_off();
    command(WRITE);
    display_on();
}

static void complain(const char *what, u32 status)
{
    static u32 times;
    if (times++ < 10) log_line("lcd: %s, status %x", what, status);     /* not for every picture, the log is short */
}

static void rescue(void)
{
    u32 irq = irq_off(), stuck = now_ms() - since < PATIENCE ? FREE : state;
    if (stuck != FREE) enter(STUCK);                        /* interrupts and other threads leave it alone now */
    irq_restore(irq);
    switch (stuck) {
    case TURNING:
        complain("the rotator does not answer", ROTATOR(START));
        rotator_stop();
        turn(source, turned);
        break;
    case WAITING:
        complain("no pulses from the panel", REG(EXTERNAL));
        break;
    case SENDING:
        complain("the picture is not sent", DISPLAY(OUTPUT));
        display_restart();
        break;
    }
    irq = irq_off();
    if (stuck == TURNING) turned_ready();
    if (stuck == WAITING) send();
    if (stuck == SENDING) leave();                          /* this picture is lost, the next one may work */
    irq_restore(irq);
}

static void take(void)                                      /* waits until the screen is free; then it belongs to the caller */
{
    while (!sem_wait(&idle, PATIENCE / 5)) rescue();
}

/* ---------------------------------------------------------------- for everybody */

void lcd_init(void)
{
    u32 irq;
    take();
    light_set(false);
    lamp_set(false);
    if (!turned) turned = mem_alloc(BYTES + 63);
    if (!turned) panic("no memory for the screen");
    turned = (u16 *)(((u32)turned + 63) & ~63);             /* the units have only been seen with multiples of 64 */
    if (ROTATOR(START) & 1) rotator_stop();                 /* the program before this one may have started it */
    panel_start();
    display_on();
    irq_set(IRQ_ROTATOR, rotator_interrupt);
    irq_set(IRQ_DISPLAY, display_interrupt);
    irq_set(IRQ_PULSE, pulse_interrupt);
    irq_enable(IRQ_ROTATOR);
    irq_enable(IRQ_DISPLAY);
    irq_enable(IRQ_PULSE);
    reg_change(EXTERNAL, ALL_FLAGS | PULSE_ON, PULSE_EDGE);
    reg_change(EXTERNAL, ALL_FLAGS, PULSE_FLAG);
    reg_change(EXTERNAL, ALL_FLAGS, PULSE_ON);
    memset(turned, 0, BYTES);
    cache_flush();
    irq = irq_off();
    pulse = now_ms() - PATIENCE;                            /* no pulse so far, do not wait for one */
    send();
    irq_restore(irq);
    lcd_wait();
}

void lcd_show(const u16 *picture)
{
    u32 irq;
    if (!turned) return;                                    /* lcd_init comes first */
    take();
    source = picture;
    cache_flush();
    irq = irq_off();
    turn_start(picture);
    irq_restore(irq);
}

void lcd_wait(void)
{
    take();
    sem_post(&idle);
}

void lcd_sleep(bool sleep)
{
    u32 irq;
    take();
    if (sleep == asleep || !started) { sem_post(&idle); return; }
    display_off();
    if (sleep) {
        command(DARK);
        command(SLEEP);
        resting = now_ms();
        asleep = true;
        sem_post(&idle);
        return;
    }
    wake_up();
    pause(REST);
    command(BRIGHT);
    command(WRITE);
    display_on();
    irq = irq_off();
    asleep = false;
    send();                                                 /* the last picture once more */
    irq_restore(irq);
    lcd_wait();
}

void light_set(bool on) { pin_write(PIN_LIGHT, light = on); }
bool light_get(void) { return light; }
void lamp_set(bool on) { pin_write(PIN_LAMP, lamp = on); }
bool lamp_get(void) { return lamp; }

/* ---------------------------------------------------------------- for panic() */

static bool send_and_look(void)                             /* without interrupts; false = the display block does not work */
{
    u32 i;
    display_on();
    send();
    for (i = 0; i < PATIENCE; i++) {
        pause(1);
        if (DISPLAY(FLAGS) & OVER) return true;
    }
    return false;
}

void lcd_show_raw(const u16 *picture)
{
    u32 i, x, y;
    irq_off();
    dead = true;
    if (started) {                                          /* let the picture that is on its way arrive */
        for (i = 0; i < PATIENCE && (ROTATOR(START) | DISPLAY(OUTPUT)) & 1; i++) pause(1);
        rotator_stop();
        display_off();
    }
    if (!started || asleep) panel_start();
    else command(WRITE);
    if (turned) {
        turn(picture, turned);
        if (send_and_look()) return;
        display_off();
        command(WRITE);
    }
    for (x = 0; x < LCD_W; x++) {                           /* slow, but it needs neither a buffer nor the display block */
        watchdog_feed();
        for (y = LCD_H; y--; ) {
            u32 dot = picture[y * LCD_W + x];
            bus(1, dot >> 8);
            bus(1, dot & 0xFF);
        }
    }
}
