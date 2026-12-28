/* VeedPack example: an interrupt without the kernel. Timer 0 counts the time, the program switches the LED every half second.
 *
 *     python examples/run.py ticks --pins                                              docs/programming/bare-chip.md */
typedef unsigned int u32;
#define REG(address) (*(volatile u32 *)(address))

__asm__(
"    .syntax unified\n"
"    .section .vectors, \"ax\"\n"
"    .global _start\n"
"_start:                        \n"
"    b       start              \n"                         /* 0x00: start */
"    b       .                  \n"                         /* 0x04: undefined instruction. The watchdog ends these loops */
"    b       .                  \n"                         /* 0x08: SWI */
"    b       .                  \n"                         /* 0x0C: prefetch abort */
"    b       .                  \n"                         /* 0x10: data abort */
"    b       .                  \n"                         /* 0x14: not used */
"    b       interrupt          \n"                         /* 0x18: IRQ */
"    b       .                  \n"                         /* 0x1C: FIQ */
"start:                         \n"
"    msr     cpsr_c, #0xD2      \n"                         /* the mode for interrupts has a stack pointer of its own */
"    ldr     sp, =heap_end      \n"
"    msr     cpsr_c, #0xD3      \n"                         /* supervisor mode, interrupts still off */
"    ldr     sp, =heap_end - 4096\n"
"    ldr     r0, =bss_start     \n"
"    ldr     r1, =bss_end       \n"
"    mov     r2, #0             \n"
"1:  cmp     r0, r1             \n"
"    strlo   r2, [r0], #4       \n"
"    blo     1b                 \n"
"    b       program            \n"
"interrupt:                     \n"
"    sub     lr, lr, #4         \n"                         /* where the program has to go on */
"    stmdb   sp!, {r0-r3, r12, lr}\n"                       /* the registers that a C function may change */
"    bl      interrupts         \n"
"    ldmia   sp!, {r0-r3, r12, pc}^\n"                      /* ^: the old mode comes back, too */
"    .ltorg                     \n"
"    .text                      \n"
);

enum { SOURCE = 0x60, RUN = 1 << 13, INTERRUPT = 1 << 14, OVERFLOW = 1 << 15 };     /* timer: docs/hardware/system.md. SOURCE: SYSCLK / 2 = 72 MHz */
#define TIMER_0(o) REG(0xC0020000 + (o))
#define TIMER_0_IRQ 0x39

static volatile u32 halves;                                 /* half milliseconds since the start */

__attribute__((used)) void interrupts(void)
{
    u32 n;
    while ((n = REG(0xD0100028))) {                         /* the number of an interrupt that waits, 0 = none */
        if (n != TIMER_0_IRQ) for (;;) ;                    /* nobody has allowed it: a mistake, let the watchdog come */
        TIMER_0(0x00) = SOURCE | RUN | INTERRUPT | OVERFLOW;                        /* clears the flag, and with it the number disappears */
        halves++;
    }
}

static void feed(void) { REG(0xD000002C) = 0xA005; }

__attribute__((used)) void program(void)
{
    u32 next = 1000;
    feed();
    REG(0xC0000044) &= ~(1 << 7);                           /* LED, pin 0x27: level 0, attribute, output */
    REG(0xC000004C) |= 1 << 7;
    REG(0xC0000048) |= 1 << 7;

    REG(0xD0100054) = 0xFFFFFFFF;                           /* interrupt controller: everything blocked ... */
    REG(0xD0100030) = 0xFFFFFFFF;
    REG(0xD0100034) = 0xF;
    REG(0xD0100038) = 0;
    TIMER_0(0x00) = 0;
    TIMER_0(0x08) = 0x10000 - 36000;                        /* 72 MHz / 36000 = 2000 per second. 72000 for a whole millisecond do not fit into 16 bits */
    TIMER_0(0x00) = OVERFLOW;
    REG(0xD0100030) = ~(1u << (0x40 - TIMER_0_IRQ));        /* ... except timer 0 */
    TIMER_0(0x00) = SOURCE | RUN | INTERRUPT;
    __asm__ volatile("msr cpsr_c, #0x53");                  /* supervisor mode, interrupts on */

    while (next <= 4000) {                                  /* on, off, on, off */
        feed();                                             /* nothing to do. For the model this also means: go on to the next interrupt */
        if (halves < next) continue;
        REG(0xC0000044) ^= 1 << 7;
        next += 1000;
    }
    __asm__ volatile("msr cpsr_c, #0xD3");
    TIMER_0(0x00) = 0;
    if (REG(0x7FF000) == 0x56504B31 && REG(0x7FFD10)) ((void (*)(void))REG(0x7FFD10))();     /* back to the loader, if there is one */
    for (;;) ;
}
