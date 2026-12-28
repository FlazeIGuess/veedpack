/* VeedPack example: a picture on the screen without kernel and drivers. All that a program in C needs on this chip is in this file.
 *
 *     python examples/run.py bare -p bare.png                                          docs/programming/bare-chip.md */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
#define REG(address) (*(volatile u32 *)(address))
#define COUNT(a) (sizeof(a) / sizeof((a)[0]))

/* ---------------------------------------------------------------- start: vectors, stack, variables */

__asm__(
"    .syntax unified\n"
"    .section .vectors, \"ax\"\n"
"    .global _start\n"
"_start:                        \n"                         /* address 0 */
"    b       start              \n"
"    .rept   7                  \n"                         /* the other exceptions stay here until the watchdog comes. Interrupts are off */
"    b       .                  \n"
"    .endr                      \n"
"start:                         \n"
"    msr     cpsr_c, #0xD3      \n"                         /* supervisor mode, interrupts off */
"    ldr     sp, =heap_end      \n"                         /* 0x7E0000, see src/system.ld */
"    ldr     r0, =bss_start     \n"
"    ldr     r1, =bss_end       \n"
"    mov     r2, #0             \n"
"1:  cmp     r0, r1             \n"                         /* variables without a start value begin with 0 */
"    strlo   r2, [r0], #4       \n"
"    blo     1b                 \n"
"    b       program            \n"
"    .ltorg                     \n"
"    .text                      \n"
);

/* ---------------------------------------------------------------- chip: watchdog, clock gates, cache, time. docs/hardware/system.md */

static void feed(void) { REG(0xD000002C) = 0xA005; }
static void change(u32 at, u32 clear, u32 set) { REG(at) = (REG(at) & ~clear) | set; }

static void chip_start(void)
{
    u32 i;
    feed();
    REG(0xD0000088) = 0xA12B;                               /* watchdog on; it is on already if the boot ROM has started us */
    REG(0xD000008C) = 0x2495;
    REG(0xD0000028) = 0x8005;
    REG(0xD0000010) = 0x7FFF;                               /* the clock of all units */
    REG(0xD0000014) = 0xEFFF;
    REG(0xD00000E0) = 0x193E;
    change(0xD000000C, 0x1000, 0);
    change(0xD000005C, 0, 0x100);
    change(0xD00000AC, 0x00F, 0x004);                       /* supplies: the values that are known to work */
    change(0xD0000050, 0x030, 0x010);
    change(0xD0000064, 0x7F0, 0x140);
    change(0xD0000020, 0x070, 0x010);
    REG(0xFF000000) = 0;                                    /* cache: forget everything, then on */
    REG(0xFF000004) = 0;
    for (i = 0; i < 4; i++) REG(0xFF000018) = 0x80000001 + 4 * i;
    REG(0xFF000000) = 3;
    REG(0xC0020068) = 0;                                    /* timer 3 counts from now on, 562.5 per ms */
    REG(0xC0020060) = 0x2061;
}

static void wait_ms(u32 ms)
{
    u32 left = ms * 1125 / 2, last = REG(0xC0020070) & 0xFFFF;                      /* the compiler turns / 2 into a shift: there is no division here */
    while (left) {
        u32 now = REG(0xC0020070) & 0xFFFF, passed = (now - last) & 0xFFFF;
        last = now;
        left = passed < left ? left - passed : 0;
        feed();
    }
}

/* ---------------------------------------------------------------- pins. docs/hardware/system.md, "Pins" */

enum { RS = 0x11, CS = 0x12, WR = 0x13, LIGHT = 0x25, LAMP = 0x26 };

static void output(u32 pin, u32 value)
{
    u32 port = 0xC0000000 + (pin >> 4) * 0x20, bit = 1 << (pin & 15);
    change(port + 0x04, bit, value ? bit : 0);              /* the level first: no wrong one for a moment */
    change(port + 0x0C, 0, bit);
    change(port + 0x08, 0, bit);
}

static void set(u32 pin, u32 value) { change(0xC0000004 + (pin >> 4) * 0x20, 1 << (pin & 15), value << (pin & 15)); }

/* ---------------------------------------------------------------- screen. docs/hardware/display.md */

static void to_panel(u32 data, u32 value)                   /* one byte over the 8 lines; data: 0 = command, 1 = parameter */
{
    set(CS, 0);
    set(RS, data);
    change(0xC0000004, 0xFF, value);
    set(WR, 0);
    set(WR, 1);                                             /* now the panel takes it */
    set(CS, 1);
}

static const u8 sequence[] = {                              /* "Start sequence": command, number of parameters, parameters */
    0xFD, 2, 0x06, 0x08,  0x61, 2, 0x07, 0x04,  0x62, 3, 0x00, 0x44, 0x40,  0x65, 3, 0x08, 0x10, 0x21,  0x66, 3, 0x08, 0x10, 0x21,  0x67, 2, 0x21, 0x40,  0x68, 4, 0x9F, 0x30, 0x2A, 0x21,
    0xB1, 3, 0x0F, 0x02, 0x04,  0xB4, 1, 0x01,  0xB5, 4, 0x02, 0x02, 0x0A, 0x14,  0xB6, 5, 0x44, 0x00, 0x9F, 0x00, 0x02,  0xE6, 2, 0x00, 0xFF,  0xE7, 6, 0x01, 0x04, 0x03, 0x03, 0x00, 0x12,
    0xE8, 3, 0x00, 0x70, 0x00,  0xEC, 1, 0x52,  0xDF, 1, 0x11,  0xE0, 8, 0x04, 0x05, 0x0C, 0x0F, 0x0E, 0x10, 0x0C, 0x16,  0xE3, 8, 0x16, 0x13, 0x10, 0x0D, 0x0E, 0x09, 0x04, 0x05,
    0xE1, 2, 0x37, 0x79,  0xE4, 2, 0x7F, 0x37,  0xE2, 6, 0x26, 0x1F, 0x23, 0x36, 0x38, 0x3F,  0xE5, 6, 0x3F, 0x3A, 0x36, 0x20, 0x27, 0x26,  0xF6, 2, 0x01, 0x30,  0xF1, 3, 0x01, 0x01, 0x20,
    0xFD, 2, 0xFA, 0xFC,  0x3A, 1, 0x55,  0x35, 1, 0x00,  0x36, 1, 0x00,
};

static const u32 block[][2] = {                             /* "Set-up": register, value */
    { 0xD05002C0, 0x2004 }, { 0xD05002E4, 0 }, { 0xD05002D8, 2 }, { 0xD05002C8, 2 }, { 0xD05002D4, 0x13F }, { 0xD05002C4, 0xEF }, { 0xD05002DC, 1 }, { 0xD05002CC, 1 },
    { 0xD05002C0, 0x20D4 }, { 0xD05001FC, 0x01000080 }, { 0xD050018C, 0x80000 },
};

static void screen_start(void)
{
    u32 i, n;
    output(LIGHT, 0);
    output(LAMP, 0);
    output(0x20, 0);                                        /* nobody knows what these two do, only that they are always 0 */
    output(0x39, 0);
    REG(0xD05002C0) = 0;                                    /* display block off: the pins belong to us */
    REG(0xD05001FC) = 0;
    REG(0xD0500188) = 0;
    REG(0xD050018C) = 0xFFFF;
    change(0xD05003C8, 1 << 21, 0);
    change(0xD0000074, 0, 0xC0);
    change(0xC0000108, 1 << 27 | 1 << 13, 0);
    for (i = 0; i < 8; i++) output(i, 0);
    for (i = 0x10; i < 0x14; i++) output(i, 1);

    for (i = 0; i < sizeof sequence; ) {
        to_panel(0, sequence[i++]);
        for (n = sequence[i++]; n; n--) to_panel(1, sequence[i++]);
    }
    to_panel(0, 0x11);                                      /* wakes up */
    wait_ms(200);
    to_panel(0, 0x29);                                      /* picture on */
    wait_ms(10);
    to_panel(0, 0x2C);                                      /* from now on everything belongs to pictures */
    change(0xD05003C8, 3 << 10, 0);
    for (i = 0; i < COUNT(block); i++) REG(block[i][0]) = block[i][1];
}

static u16 dots[320 * 240] __attribute__((aligned(64)));

static void dot(u32 x, u32 y, u32 red, u32 green, u32 blue) /* 0 ... 255 each. The panel is mounted sideways, so x and y change places */
{
    dots[x * 240 + 239 - y] = (red & 0xF8) << 8 | (green & 0xFC) << 3 | blue >> 3;
}

static void screen_show(void)
{
    REG(0xFF000010) = 1;                                    /* the last words leave the write buffer of the cache */
    REG(0xD05001E0) = (u32)dots;
    REG(0xD05002C0) = 0x20D5;
    while (!(REG(0xD050018C) & 1 << 19)) feed();            /* about 6 ms */
    REG(0xD050018C) = 1 << 19;
}

/* ---------------------------------------------------------------- the program */

static void back(void)                                      /* to the loader if there is one, otherwise the watchdog restarts the camera */
{
    REG(0xFF000010) = 1;
    REG(0xFF000000) = 0;                                    /* cache off */
    if (REG(0x7FF000) == 0x56504B31 && REG(0x7FFD10)) ((void (*)(void))REG(0x7FFD10))();
    for (;;) ;
}

__attribute__((used)) void program(void)
{
    u32 x, y;
    chip_start();
    screen_start();
    feed();                                                 /* the loop takes less than 0.1 s, so once is enough */
    for (y = 0; y < 240; y++) for (x = 0; x < 320; x++) {
        u32 bar = x / 40, level = 255 - y;                  /* eight bars, darker towards the bottom */
        dot(x, y, bar & 1 ? level : 0, bar & 2 ? level : 0, bar & 4 ? level : 0);
    }
    screen_show();
    wait_ms(100);
    set(LIGHT, 1);
    wait_ms(5000);
    set(LIGHT, 0);
    back();
}
