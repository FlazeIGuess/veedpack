@ For kernel_test.c: does anything change registers or flags of a thread that has been interrupted?
    .syntax unified
    .arm
    .text
    .global hold, hold_end
hold:                                       @ (const u32 want[15], u32 found[15]): r0-r12, lr, flags
    push    {r1, r4-r11, lr}
    ldr     r2, [r0, #56]
    msr     cpsr_f, r2
    ldmia   r0, {r0-r12, lr}
    .rept   250                             @ here all of them wait for an interrupt
    nop
    .endr
hold_end:
    push    {r0-r12, lr}
    mrs     r2, cpsr
    ldr     r0, [sp, #56]                   @ found
    str     r2, [r0, #56]
    pop     {r1-r7}
    stmia   r0!, {r1-r7}
    pop     {r1-r7}
    stmia   r0!, {r1-r7}
    pop     {r1, r4-r11, lr}
    bx      lr
