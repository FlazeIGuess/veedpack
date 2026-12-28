@ VeedPack example: the smallest program for this chip. No kernel, no drivers, no C. The LED blinks ten times, then the camera gets back to where it came from.
@
@     python examples/run.py blink --pins -s 12                                        docs/programming/bare-chip.md
    .syntax unified
    .arm

    .equ    SYSTEM, 0xD0000000              @ docs/hardware/system.md: "System block", "Watchdog"
    .equ    PORT_C, 0xC0000040              @ "Pins": the pins 0x20 to 0x2F. The LED is pin 0x27, so bit 7 here
    .equ    TIMER_3, 0xC0020060             @ "Timers"
    .equ    LED, 1 << 7
    .equ    HALF_SECOND, 281250             @ counts of 562.5 kHz

    .section .vectors, "ax"
    .global _start
_start:                                     @ address 0: here the boot ROM or the loader jumps to
    b       start
    b       .                               @ undefined instruction
    b       .                               @ SWI
    b       .                               @ prefetch abort
    b       .                               @ data abort
    b       .                               @ not used
    b       .                               @ IRQ: does not come, interrupts stay off
    b       .                               @ FIQ

    .text
start:
    msr     cpsr_c, #0xD3                   @ supervisor mode, interrupts off
    ldr     r0, =SYSTEM
    ldr     r1, =0xA005
    str     r1, [r0, #0x2C]                 @ feeds the watchdog: it has been running since before the program was loaded
    ldr     r2, =0xA12B                     @ switches it on, for the case that somebody else has started us
    str     r2, [r0, #0x88]
    ldr     r2, =0x2495
    str     r2, [r0, #0x8C]
    ldr     r2, =0x8005
    str     r2, [r0, #0x28]

    ldr     r2, =PORT_C
    ldr     r3, [r2, #0x04]                 @ first the level ...
    bic     r3, r3, #LED
    str     r3, [r2, #0x04]
    ldr     r3, [r2, #0x0C]
    orr     r3, r3, #LED
    str     r3, [r2, #0x0C]
    ldr     r3, [r2, #0x08]                 @ ... then the direction: output
    orr     r3, r3, #LED
    str     r3, [r2, #0x08]

    ldr     r3, =TIMER_3
    mov     r4, #0
    str     r4, [r3, #0x08]                 @ all 16 bits
    ldr     r4, =0x2061                     @ runs, SYSCLK / 256
    str     r4, [r3]

    ldr     r5, [r3, #0x10]                 @ r5: counter at the last look
    mov     r7, #0                          @ r7: counts since the last change of the LED
    mov     r8, #20                         @ r8: changes that are left
    ldr     r9, =HALF_SECOND
loop:
    str     r1, [r0, #0x2C]                 @ watchdog
    ldr     r4, [r3, #0x10]
    sub     r6, r4, r5                      @ the counter starts again after 65536 counts = 0.116 s. The difference is right all the same ...
    mov     r5, r4
    mov     r6, r6, lsl #16                 @ ... if only its 16 bits are used
    add     r7, r7, r6, lsr #16
    cmp     r7, r9
    blo     loop
    sub     r7, r7, r9
    ldr     r4, [r2, #0x04]
    eor     r4, r4, #LED
    str     r4, [r2, #0x04]
    subs    r8, r8, #1
    bne     loop

    ldr     r2, =0x7FF000                   @ a loader for development (tools/ram.py) has left its address there
    ldr     r3, [r2]
    ldr     r4, =0x56504B31
    cmp     r3, r4
    ldreq   r4, [r2, #0xD10]
    movne   r4, #0
    cmp     r4, #0
    movne   pc, r4
    b       .                               @ no loader: the watchdog restarts the camera
