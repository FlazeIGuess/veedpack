/* VeedPack: switching on and off, the charger. Registers: docs/hardware/power.md and system.md */
#include "drv.h"

#define SUPPLY 0xD0000064
enum { STAY_ON = 1 << 0, ANALOG = 7 << 8, ANALOG_ON = 1 << 8 };
#define INPUTS REG(0xD0000068)
enum { KEY = 1 << 0, PLUG = 1 << 2 };
enum { REGULATOR = 0x03, FLAGS = 0x40, ENABLE = 0x50 };     /* registers of the always-on part, see rtc.c */
#define ALARM (1 << 1)                                      /* in FLAGS and ENABLE */

bool power_key(void) { return INPUTS & KEY; }
u32 power_charger(void) { return INPUTS & PLUG ? 1 : 0; }

u32 power_charging(void)                                    /* no signal of the charger is known, only the voltage tells when the battery is full */
{
    static bool full;
    full = power_charger() && battery_raw() >= (full ? 490 : 500);
    return power_charger() && !full;
}

/* ---------------------------------------------------------------- regulator */

static void regulator(u32 level)                            /* bit 3 = on, bits 2:0 = voltage */
{
    int r = always_on_read(REGULATOR);
    if (r & 1 << 4) r = always_on_write(REGULATOR, r & ~(1 << 4));
    if (r >= 0) reg_change(0xD0000050, 0xF, level);         /* nobody knows what happens if this bit is still set */
}

void power_analog_on(void)
{
    pin_write(PIN_SENSOR, 1);
    regulator(0xA);
}

/* ---------------------------------------------------------------- why has the camera been started? */

#define AT_RESET (*(volatile u8 *)0xF840001E)               /* what INPUTS showed directly after the reset, from the boot ROM */
#define ANSWERED 0x80                                       /* in AT_RESET, from us or from the loader in rescue.c: the cause is known already, bits 1:0 */
#define NOTE (((volatile u32 *)SURVIVOR)[1023])             /* for the next start: the last word of the page that survives a restart, in every version of recovery and system */
enum { RUNNING = 0x6E757221, PRESSED = 0x79656B21 };        /* NOTE: the camera is on; POWER was pressed while it was only looking switched off */

static enum start_cause cause;

static enum start_cause find_cause(void)
{
    u32 inputs = AT_RESET, note = NOTE;
    int happened;
    if (inputs & ANSWERED) return inputs & 3;               /* the recovery has started the system, or the loader a program. There was no reset in between */
    if (inputs & KEY || note == PRESSED) return START_KEY;
    happened = always_on_read(FLAGS) & always_on_read(ENABLE);
    if (happened > 0 && happened & ALARM) return START_ALARM;
    return note == RUNNING || !(inputs & PLUG) ? START_RESTART : START_CHARGER;     /* RESTART: the watchdog, wanted or not */
}

enum start_cause power_start_cause(void) { return cause; }

void power_init(void)
{
    static const char *const names[] = { "the key", "the alarm", "the charger", "a restart" };
    if (!(AT_RESET & ANSWERED)) SURVIVOR->loader = 0;       /* the boot ROM has just started us. A loader from before the reset must not get the camera back */
    reg_change(SUPPLY, ANALOG, STAY_ON | ANALOG_ON);
    regulator(0xC);
    cause = find_cause();
    log_line("started by %s (%x)", names[cause], AT_RESET);
    AT_RESET = ANSWERED | cause;
    NOTE = RUNNING;
}

/* ---------------------------------------------------------------- off */

#define TIMER(o) REG(0xC0020020 + (o))                      /* timer 1 is known to go on when most of the chip has no clock any more */
enum { CONTROL = 0x00, RELOAD = 0x08, COUNTER = 0x10 };
enum { WATCHDOG_OFF = 0x0005, WATCHDOG_SOON = 0x8003 };
#define ALWAYS_ON 0x23                                      /* interrupt */

static void dark(void)
{
    pin_write(PIN_LAMP, 0);
    pin_write(PIN_LIGHT, 0);
    pin_write(PIN_SENSOR, 0);
    pin_write(PIN_LED, 0);
}

static void watchdog(u32 control)
{
    REG(0xD0000088) = 0xA12B;
    REG(0xD000008C) = 0x2495;
    REG(0xD0000028) = control;
}

static void clock_settles(void)
{
    volatile u32 n;
    for (n = 0; n < 10; n++) ;                              /* before that it does not say that it is changing */
    for (n = 0; n < 100000 && !REG(0xD000003C); n++) ;
}

static void slow_clock(void)                                /* 144 -> 6 MHz */
{
    REG(0xD0000018) = 0x1C;
    clock_settles();
    reg_change(0xD000005C, 0x3F, 2);
    REG(0xD000001C) = 0x8000;
    clock_settles();
}

static void wait_10_ms(void)                                /* with the slow clock, 234 steps of SYSCLK / 256 */
{
    u32 start = TIMER(COUNTER), n;
    for (n = 0; n < 20000 && (u16)(TIMER(COUNTER) - start) < 234; n++) ;
}

/* The cable still supplies the chip, the camera only looks switched off. No interrupts, no threads, no time of the kernel any more.
 * If the cable is pulled out, the camera really goes off. */
static _Noreturn void wait_for_key(bool alarm)
{
    u32 pressed = 0, i;
    for (i = 1; i <= 0x40; i++) irq_disable(i);
    TIMER(CONTROL) = 0;
    TIMER(RELOAD) = 0;
    TIMER(CONTROL) = 0x2061;
    slow_clock();
    watchdog(WATCHDOG_OFF);
    wait_10_ms();
    if (alarm) irq_enable(ALWAYS_ON);                       /* nobody knows which clocks the alarm needs, so all stay on */
    else {
        REG(0xD0000010) = 0x17;
        REG(0xD0000014) = 0xC080;
    }
    reg_change(SUPPLY, ANALOG, 0);
    while (pressed <= 20 && !(alarm && REG(0xD0100028) == ALWAYS_ON)) {
        wait_10_ms();
        pressed = power_key() ? pressed + 1 : 0;
    }
    if (pressed > 20) NOTE = PRESSED;                       /* the key may be released before the chip has started again */
    watchdog(WATCHDOG_SOON);
    for (;;) ;
}

_Noreturn void power_off(void)
{
    u32 released = 0;
    int enabled;
    dark();                                                 /* so everybody sees that the key may be released now */
    while (released < 5) {                                  /* POWER supplies the camera as long as it is pressed, so there is nothing else to do */
        sleep_ms(10);
        released = power_key() ? 0 : released + 1;
    }
    enabled = always_on_read(ENABLE);                       /* here, because it waits for a transfer of another thread, too: the supply must not go before */
    irq_off();
    dark();                                                 /* other threads have been running meanwhile */
    NOTE = 0;
    cache_off();
    reg_change(SUPPLY, STAY_ON, 0);                         /* without a cable this is the end */
    wait_for_key(enabled > 0 && enabled & ALARM);
}
