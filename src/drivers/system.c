/* VeedPack: start and restart of the chip, watchdog, cache. Registers: docs/hardware/system.md */
#include "drv.h"

/* ---------------------------------------------------------------- watchdog: restarts the whole chip when nobody feeds it for some time */

static void watchdog_on(void)
{
    REG(0xD0000088) = 0xA12B;                               /* the next write is ignored without these two */
    REG(0xD000008C) = 0x2495;
    REG(0xD0000028) = 0x8005;                               /* 5 is the only time that is known to work */
}

void watchdog_feed(void) { REG(0xD000002C) = 0xA005; }

/* ---------------------------------------------------------------- cache: one for code and data, 16 KB, 4 ways, lines of 16 bytes
 *
 * It works in write-through mode: whatever the processor writes also goes to the RAM, at most it is still in the write buffer. */

#define CACHE(o) REG(0xFF000000 + (o))
enum { CONTROL = 0, OPTIONS = 4, DRAIN = 0x10, WAY = 0x18, BYTES = 0x1C, RANGE = 0x20 };
#define FORGET 0x80000001

void cache_on(void)
{
    u32 i;
    CACHE(CONTROL) = 0;
    CACHE(OPTIONS) = 0;
    for (i = 0; i < 4; i++) CACHE(WAY) = FORGET + 4 * i;    /* after the start they contain anything */
    CACHE(CONTROL) = 3;                                     /* cache and write buffer on */
}

void cache_off(void)
{
    if (CACHE(CONTROL)) cache_flush();                      /* nobody knows what the command does in a cache that is off already */
    CACHE(CONTROL) = 0;
}

void cache_flush(void) { CACHE(DRAIN) = 1; }

void cache_forget(const void *p, u32 bytes)
{
    u32 start = (u32)p & ~15, end = ((u32)p + bytes + 15) & ~15, state;
    if (!bytes) return;
    state = irq_off();
    CACHE(BYTES) = end - start;
    CACHE(RANGE) = (start & 0x3FFFFFF0) + FORGET;
    CACHE(DRAIN) = 1;
    irq_restore(state);
}

/* ---------------------------------------------------------------- start
 *
 * The order is that of "Start order" in system.md, which is known to work; what single registers do is only known where it is said here.
 * Not here: DMA (dma.c), the always-on part (rtc.c) and with it the regulator in 0xD0000050 (power.c). */

static const struct { u32 at, clear, set; } registers[] = {
    { 0xC0000114, 1, 0 },                                   /* the debug port gives its pins away */
    { 0xC0000044, 0xF1, 0 },                                /* image sensor, light, lamp, LED and pin 0x20: level 0 ... */
    { 0xC000004C, 0, 0xF1 },
    { 0xC0000048, 0, 0xF1 },                                /* ... and only then outputs */
    { 0xC0000064, 0x200, 0 },                               /* the same for pin 0x39 */
    { 0xC000006C, 0, 0x200 },
    { 0xC0000068, 0, 0x200 },
    { 0xD0000010, ~0u, 0x7FFF },                            /* clock for all units */
    { 0xD0000014, ~0u, 0xEFFF },
    { 0xD00000E0, ~0u, 0x193E },
    { 0xD000000C, 0x1000, 0 },
    { 0xD000005C, 0, 0x100 },
    { 0xD00000AC, 0xF, 4 },                                 /* supply of the RAM: normal */
    { 0xD0000050, 0x30, 0x10 },
    { 0xC001002C, 0, 1 },                                   /* connects the flash chip: its controller, ... */
    { 0xC0000108, 1 << 30, 0 },                             /* ... its pins, ... */
    { 0xC000006C, 0, 8 },                                   /* ... its clock. Usually the boot ROM has done it, but not if it has found no program and waits on USB (boot-rom.md) */
}, after_cache[] = {
    { 0xD0000064, 0xF0, 0x40 },                             /* regulator. Bit 0 keeps the camera on, never clear it here */
    { 0xD0000008, 0, 0x8100 },                              /* USB transceiver off */
    { 0xD0000064, 0x700, 0x100 },                           /* supply of the analog part */
    { 0xD0000020, 0x70, 0x10 },
};

static const u8 bus[][2] = {                                /* priorities of the units in the bus: 0xD0200000 + first = second */
    { 0x80, 0x8F }, { 0x84, 0x0F }, { 0x88, 0x8F }, { 0x8C, 0x01 }, { 0x90, 0x0F }, { 0xA0, 0x03 }, { 0xA4, 0x01 }, { 0xA8, 0x8F }, { 0xAC, 0x01 }, { 0xBC, 0x8F },
    { 0xC0, 0x8F }, { 0xC4, 0x8F }, { 0xC8, 0x8F }, { 0xCC, 0x8F }, { 0xDC, 0x8F }, { 0xE0, 0xBF }, { 0xE4, 0xBF }, { 0xE8, 0xBF }, { 0xEC, 0x01 },
};

void system_init(void)                                      /* called by start.S: no interrupts, no time, no log yet */
{
    u32 i;
    watchdog_on();                                          /* usually it is on already, but that depends on who has started the program */
    for (i = 0; i < COUNT(registers); i++) REG(registers[i].at) = (REG(registers[i].at) & ~registers[i].clear) | registers[i].set;
    for (i = 0; i < COUNT(bus); i++) REG(0xD0200000 + bus[i][0]) = bus[i][1];
    cache_on();
    for (i = 0; i < COUNT(after_cache); i++) REG(after_cache[i].at) = (REG(after_cache[i].at) & ~after_cache[i].clear) | after_cache[i].set;
}

u32 system_clock(void) { return 13500000 + 4500000 * (REG(0xD000005C) & 0x3F); }

/* ---------------------------------------------------------------- restart */

/* Also the end of panic(), so it has to work in every mode of the processor. The DMA is still running: a copy must not be broken off (dma_stop in
 * drv.h). The loader waits for it, and the watchdog resets the DMA, too. */
_Noreturn void system_restart(void)
{
    const struct survivor *s = SURVIVOR;
    irq_off();
    cache_off();                                            /* also brings the last lines of the log into the RAM */
    if (s->magic == SURVIVOR_MAGIC && s->loader) {
        register u32 to __asm__("r0") = s->loader;          /* not in lr, every mode has its own one */
        __asm__ volatile("msr cpsr_c, #0xD3\n\tbx %0" : : "r"(to));                 /* supervisor mode without interrupts, like at the start of every program */
    }
    watchdog_on();
    for (;;) ;                                              /* until it bites */
}
