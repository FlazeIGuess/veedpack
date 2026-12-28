/* VeedPack: the rescue mode. The boot ROM of the chip shows a drive on USB, and tools/rescue.py or tools/ram.py on the PC talk to it. What
 * the ROM needs before, and in which order: docs/hardware/boot-rom.md, "Ways into it".
 *
 * The PC writes programs to address 0 and starts them there. So everything that is marked LOADER runs at 0x7E0000, behind the heap of every
 * program, and works without the kernel, without variables and without anything else that lies below. src/loader.ld makes a program of its
 * own out of it, build/loader.bin, which the PC can load, too; it cannot be built if something is missing.
 * A program that has come over USB gets back to the loader when it ends or crashes, see system_restart(). */
#include "drv.h"

#define LOADER __attribute__((section(".loader")))
#define LOADER_TABLE __attribute__((section(".loader.table")))

#define INPUTS REG(0xD0000068)
#define POWER_KEY 1
#define SUPPLY 0xD0000064
#define USB_LINK 0xD1100080
#define OFF_THE_BUS (1u << 31)
#define USB_OFF 0x8100                                      /* in CLOCKS: transceiver */
#define CLOCKS 0xD0000008                                   /* bits 4:0 belong to the colour processor of the camera */
#define PINS_C 0xC0000044                                   /* image sensor 0x10, light 0x20, lamp 0x40, LED 0x80 */

#define DMA(n) REG(0xD0300000 + (n) * 0x40)                 /* control of a channel */
enum { DMA_RUNS = 1 << 1, DMA_RESET = 1 << 9, DMA_HAS_UNIT = 3 << 10 };             /* without a unit it is a copy */

#define TIMER(o) REG(0xC0020020 + (o))                      /* timer 1: the ROM does not use it, and it goes on when most of the chip has no clock */
enum { CONTROL = 0x00, RELOAD = 0x08, COUNTER = 0x10 };
#define MS(n) ((n) * 1125 / 2)                              /* steps of the timer */
enum { SLOW_10_MS = 234 };                                  /* the same with the slow clock */

enum { WATCHDOG_ON = 0x8005, WATCHDOG_OFF = 0x0005, WATCHDOG_SOON = 0x8003 };

#define NOTE (((volatile u32 *)SURVIVOR)[1023])             /* for the next start, see power.c */
#define KEY_PRESSED 0x79656B21
#define AT_RESET (*(volatile u8 *)0xF840001E)               /* why the program has been started, see power.c */
#define ANSWERED 0x80

/* The PC can have a function called: go is written last. A function that takes longer than 50 ms has to feed the watchdog */
struct mailbox { u32 go, function, argument[4], result, finished, starts; };
#define MAILBOX ((volatile struct mailbox *)0x7EF000)
#define GO 0x4C4C4143

/* ---------------------------------------------------------------- tools */

__attribute__((naked, section(".loader.start"))) _Noreturn void loader_start(void)     /* at 0x7E0000, ARM code */
{
    __asm__("msr    cpsr_c, #0xD3       \n"                 /* supervisor mode, no interrupts */
            "mov    sp, #0x7F0000       \n"
            "sub    sp, sp, #0x1000     \n"                 /* below the mailbox */
            "b      loader_main         \n");
}

/* Calls a function of the ROM on the ROM's own stack. They are Thumb code, and nobody promises that they change back to ARM code at their
 * end (pop {pc} does not do that on this processor). So they come back to Thumb code. */
__attribute__((naked, noinline)) LOADER static void rom(u32 a, u32 b, u32 function)
{
    __asm__("push   {r4, lr}            \n"
            "mov    r4, sp              \n"
            "mov    sp, #0xF8000000     \n"
            "add    sp, sp, #0xF70      \n"
            "add    r3, pc, #1          \n"                 /* the place behind the bx, as Thumb code */
            "bx     r3                  \n"
            ".thumb                     \n"
            "bl     1f                  \n"
            "bx     pc                  \n"                 /* to the ARM code behind the nop */
            "nop                        \n"
            ".arm                       \n"
            "mov    sp, r4              \n"
            "pop    {r4, lr}            \n"
            "bx     lr                  \n"
            ".thumb                     \n"
            "1: bx  r2                  \n"
            ".arm                       \n");
}

LOADER static void change(u32 at, u32 clear, u32 set) { REG(at) = (REG(at) & ~clear) | set; }

LOADER static u32 passed(u32 *before)                       /* steps of the timer since the last call, at most 116 ms */
{
    u32 now = TIMER(COUNTER), n = (u16)(now - *before);
    *before = now;
    return n;
}

LOADER static void feed(void) { REG(0xD000002C) = 0xA005; }

LOADER static void wait(u32 steps)
{
    u32 before = TIMER(COUNTER), n = 0;
    while (n < steps) {
        feed();
        n += passed(&before);
    }
}

LOADER static void watchdog(u32 control)
{
    REG(0xD0000088) = 0xA12B;                               /* the next write is ignored without these two */
    REG(0xD000008C) = 0x2495;
    REG(0xD0000028) = control;
}

/* ---------------------------------------------------------------- the program before is over */

LOADER_TABLE static const struct { u32 at, clear, set; } quiet[] = {
    { 0xD0000010, ~0u, 0x7FFF },                            /* clock for all units, otherwise their registers must not be touched */
    { 0xD0000014, ~0u, 0xEFFF },
    { 0xD00000E0, ~0u, 0x193E },
    { 0xD0100038, 0, 1 },                                   /* no interrupts */
    { 0xD0100030, 0, ~0u },
    { 0xD0100034, 0, 0xF },
    { 0xD0100054, 0, ~0u },
    { 0xC0020080, ~0u, 0 },                                 /* the speaker has no clock (timer 4) and is mute */
    { 0xC00E0000, 0, 0x40 },
    { 0xD0000070, 0x400, 0 },                               /* the microphone has none, too */
    { 0xD1400000, ~0u, 0 },                                 /* scalers. This one follows the camera and never ends by itself */
    { 0xD1300000, ~0u, 0 },
    { 0xD07023C0, ~0u, 0 },                                 /* JPEG */
    { 0xD04023C0, ~0u, 0 },
    { 0xD0500240, ~0u, 0 },                                 /* image sensor: way in, clock */
    { 0xD0500244, ~0u, 0 },
    { 0xC0000114, 1, 0 },                                   /* the debug port gives its pins away */
    { PINS_C, 0x70, 0x80 },                                 /* image sensor, light and lamp off, LED on ... */
    { 0xC000004C, 0, 0xF0 },
    { 0xC0000048, 0, 0xF0 },                                /* ... and only then outputs */
};

/* Nothing can be heard or seen any more, and nobody but the DMA writes into the RAM. The rotator ends by itself after some ms. The memory card
 * is left alone: its controller must not be switched off during a transfer, and its driver stops an old one when it starts. */
LOADER static void be_quiet(void)
{
    u32 i;
    for (i = 0; i < COUNT(quiet); i++) change(quiet[i].at, quiet[i].clear, quiet[i].set);
    for (i = 0; i < 8; i++) REG(0xC0020000 + i * 0x20) = 0;                         /* all timers */
    if (REG(CLOCKS) & 1 << 4) change(0xD0800228, 0x30, 0x10);                       /* colour processor: stop */
}

/* A copy must come to its end. If it is broken off, all other channels stand still, and only a real reset of the chip helps (docs/hardware/system.md).
 * The longest one, 256 KB out of the flash chip, takes 103 ms. Transfers with a unit may be broken off. Nobody starts anything new meanwhile. */
LOADER static void stop_dma(void)
{
    u32 n, before = TIMER(COUNTER), waited = 0;
    for (n = 0; n < 4; n++) {
        while ((DMA(n) & (DMA_RUNS | DMA_HAS_UNIT)) == DMA_RUNS && waited < MS(200)) {
            feed();
            waited += passed(&before);
        }
    }
    for (n = 0; n < 4; n++) DMA(n) = DMA_RESET;
}

/* ---------------------------------------------------------------- off: the same as power_off() in power.c, which is not there any more */

LOADER static void clock_settles(void)
{
    u32 n;
    wait(2);                                                /* before that it does not say that it is changing */
    for (n = 0; n < 1000 && !REG(0xD000003C); n++) wait(1);
}

LOADER static _Noreturn void switch_off(void)
{
    u32 n;
    change(PINS_C, 0xF0, 0);                                /* so everybody sees that the key may be released now */
    change(USB_LINK, 0, OFF_THE_BUS);
    change(CLOCKS, 0, USB_OFF);
    for (n = 0; n < 5; n = INPUTS & POWER_KEY ? 0 : n + 1) wait(MS(10));            /* as long as it is pressed it supplies the camera */
    SURVIVOR->loader = 0;                                   /* the next program comes from the flash chip again */
    NOTE = 0;
    change(SUPPLY, 1, 0);                                   /* without a cable this is the end */

    REG(0xD0000018) = 0x1C;                                 /* 144 -> 6 MHz */
    clock_settles();
    change(0xD000005C, 0x3F, 2);
    REG(0xD000001C) = 0x8000;
    clock_settles();
    watchdog(WATCHDOG_OFF);
    wait(SLOW_10_MS);
    REG(0xD0000010) = 0x17;
    REG(0xD0000014) = 0xC080;
    change(SUPPLY, 0x700, 0);
    for (n = 0; n <= 20; n = INPUTS & POWER_KEY ? n + 1 : 0) wait(SLOW_10_MS);
    NOTE = KEY_PRESSED;                                     /* it may be released before the chip has started again */
    watchdog(WATCHDOG_SOON);
    for (;;) ;
}

/* ---------------------------------------------------------------- the rescue mode itself */

LOADER static void look_into_mailbox(void)
{
    volatile struct mailbox *m = MAILBOX;
    if (m->go != GO) return;
    m->go = 0;                                              /* before the call: if it ends in a crash, it is not repeated */
    m->result = ((u32 (*)(u32, u32, u32, u32))m->function)(m->argument[0], m->argument[1], m->argument[2], m->argument[3]);
    m->finished++;
}

LOADER static void remember_loader(void)                    /* the next program shall come back to us */
{
    volatile u32 *p = (volatile u32 *)SURVIVOR;
    u32 i;
    if (*p != SURVIVOR_MAGIC) for (i = 0; i < sizeof(struct survivor) / 4; i++) p[i] = 0;
    SURVIVOR->magic = SURVIVOR_MAGIC;
    SURVIVOR->loader = (u32)loader_start;
    AT_RESET = ANSWERED | START_RESTART;                    /* otherwise power_init() would forget us, and think that the charger has started the program */
}

LOADER __attribute__((used)) _Noreturn void loader_main(void)
{
    u32 i, before, held = 0;
    bool released = false;                                  /* POWER may still be pressed from the start of the camera */

    if (REG(0xFF000000)) {                                  /* cache: write buffer empty, then off */
        REG(0xFF000010) = 1;
        REG(0xFF000000) = 0;
    }
    feed();
    watchdog(WATCHDOG_ON);
    be_quiet();
    TIMER(RELOAD) = 0;
    TIMER(CONTROL) = 0x2061;
    stop_dma();
    remember_loader();
    MAILBOX->starts++;

    change(USB_LINK, 0, OFF_THE_BUS);                       /* long enough for the PC to forget the drive that was there before */
    wait(MS(400));
    change(CLOCKS, USB_OFF | 0x1F, 0);
    for (i = 0; i < 0xE8; i += 4) REG(0xF8000000 + i) = REG(0xF0004910 + i);        /* the variables of the ROM */
    for (; i < 0xE8 + 0x91C; i += 4) REG(0xF8000000 + i) = 0;
    rom(0, 0, 0xF00024C1);                                  /* its timer. The addresses are odd: Thumb code */
    rom(0x11, 1, 0xF0003647);                               /* USB on */

    before = TIMER(COUNTER);
    for (;;) {
        feed();
        rom(0, 0, 0xF00030BD);                              /* what the PC wants. Its programs are started in here */
        rom(0, 0, 0xF0000E11);
        rom(0, 0, 0xF000085B);
        look_into_mailbox();
        i = passed(&before);
        if (!(INPUTS & POWER_KEY)) { released = true; held = 0; }
        else if (released && (held += i) > MS(1000)) switch_off();                  /* nobody else looks at the key */
    }
}

_Noreturn void rescue_mode(void)
{
    extern const u32 loader_image[], loader_image_end[];    /* src/system.ld: there it waits inside of this program */
    volatile u32 *to = (volatile u32 *)(u32)loader_start;
    const u32 *from;
    irq_off();
    for (from = loader_image; from < loader_image_end; from++) *to++ = *from;
    cache_off();                                            /* the copy arrives in the RAM */
    loader_start();
}
