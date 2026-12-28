@ VeedPack recovery: puts the system to address 0, where the recovery itself is, and starts it
    .syntax unified
    .arm
    .text
    .global start_program
start_program:                          @ (program, bytes)
    msr     cpsr_c, #0xD3               @ no interrupts any more
    mov     r4, r0
    add     r5, r0, r1
    ldr     r2, =0xD0300000
    mov     r3, #0x200                  @ stops the four DMA channels: the RAM belongs to the new program now
    str     r3, [r2]
    str     r3, [r2, #0x40]
    str     r3, [r2, #0x80]
    str     r3, [r2, #0xC0]
    adr     r0, 2f                      @ the copying is done from the RAM inside of the chip, nothing else is safe
    adr     r1, 3f
    mov     r2, #0xF8000000
1:  ldr     r3, [r0], #4
    str     r3, [r2], #4
    cmp     r0, r1
    blo     1b
    mov     r2, #0xFF000000
    mov     r3, #1
    str     r3, [r2, #0x10]             @ everything that is still on its way arrives in RAM
    mov     r3, #0
    str     r3, [r2]                    @ cache off, the new program switches it on again
    ldr     r11, =0xD000002C
    ldr     r12, =0xA005
    mov     pc, #0xF8000000
2:  mov     r0, #0
1:  ldmia   r4!, {r1, r2, r3, r6, r7, r8, r9, r10}
    stmia   r0!, {r1, r2, r3, r6, r7, r8, r9, r10}
    str     r12, [r11]                  @ watchdog
    cmp     r4, r5
    blo     1b
    mov     pc, #0
3:
    .ltorg
