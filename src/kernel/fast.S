@ VeedPack: fast copy and division for the ARM7TDMI
    .syntax unified
    .arm
    .text
    .global copy_words, fill_words, __aeabi_uidiv, __aeabi_uidivmod, __aeabi_idiv, __aeabi_idivmod
copy_words:                             @ (dst, src, bytes): multiple of 32 bytes
    push    {r4-r10, lr}
1:  ldmia   r1!, {r3-r10}
    stmia   r0!, {r3-r10}
    subs    r2, r2, #32
    bhi     1b
    pop     {r4-r10, pc}

fill_words:                             @ (dst, value, bytes): multiple of 32 bytes
    push    {r4-r9, lr}
    mov     r3, r1
    mov     r4, r1
    mov     r5, r1
    mov     r6, r1
    mov     r7, r1
    mov     r8, r1
    mov     r9, r1
1:  stmia   r0!, {r1, r3-r9}
    subs    r2, r2, #32
    bhi     1b
    pop     {r4-r9, pc}

__aeabi_idiv:
__aeabi_idivmod:
    push    {r4, r5, lr}
    mov     r4, r0
    eor     r5, r0, r1
    cmp     r0, #0
    rsbmi   r0, r0, #0
    cmp     r1, #0
    rsbmi   r1, r1, #0
    bl      __aeabi_uidivmod
    cmp     r5, #0
    rsbmi   r0, r0, #0
    cmp     r4, #0
    rsbmi   r1, r1, #0
    pop     {r4, r5, pc}

__aeabi_uidiv:
__aeabi_uidivmod:                       @ r0 / r1 -> r0 quotient, r1 remainder; x / 0 = 0xFFFFFFFF
    cmp     r1, #0
    mvneq   r0, #0
    moveq   pc, lr
    mov     r2, r0
    mov     r3, #1
    mov     r0, #0
1:  cmp     r1, #0x80000000             @ move the divisor up until it is larger than the rest
    cmplo   r1, r2
    lsllo   r1, r1, #1
    lsllo   r3, r3, #1
    blo     1b
2:  cmp     r2, r1
    subhs   r2, r2, r1
    addhs   r0, r0, r3
    lsr     r1, r1, #1
    lsrs    r3, r3, #1
    bne     2b
    mov     r1, r2
    mov     pc, lr
