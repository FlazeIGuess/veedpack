@ VeedPack: start of the program, exceptions, switching between threads
@
@ Threads run in supervisor mode, each on its own stack. A thread that does not run has all its registers on its stack, always in the
@ same order: cpsr, r0-r12, lr, pc. Its sp is the first word of its struct thread.
    .syntax unified
    .arm

    .equ    FIQ_MODE, 0x11
    .equ    IRQ_MODE, 0x12
    .equ    THREAD_MODE, 0x13               @ supervisor
    .equ    ABORT_MODE, 0x17
    .equ    UNDEFINED_MODE, 0x1B
    .equ    NO_IRQ, 0xC0                    @ masks both kinds of interrupts

    .section .vectors, "ax"
    .global _start
_start:
    ldr     pc, at_zero
    b       undefined
    b       software_interrupt
    b       prefetch_abort
    b       data_abort
    b       undefined
    b       interrupt
    b       fast_interrupt
at_zero:
    .word   start                           @ replaced after the start: from then on only a mistake leads to address 0

    .bss
    .balign 8
    .space  2048
exception_stack_end:
    .global interrupt_stack
interrupt_stack:
    .space  4096
interrupt_stack_end:

@ ---------------------------------------------------------------- start
    .text
start:
    ldr     r0, =0xD000002C                 @ feed the watchdog, it has been running since before the program was loaded
    ldr     r1, =0xA005
    str     r1, [r0]
    msr     cpsr_c, #FIQ_MODE | NO_IRQ      @ every exception ends in panic, so one stack is enough for all of them
    ldr     sp, =exception_stack_end
    msr     cpsr_c, #ABORT_MODE | NO_IRQ
    ldr     sp, =exception_stack_end
    msr     cpsr_c, #UNDEFINED_MODE | NO_IRQ
    ldr     sp, =exception_stack_end
    msr     cpsr_c, #IRQ_MODE | NO_IRQ
    ldr     sp, =interrupt_stack_end
    msr     cpsr_c, #THREAD_MODE | NO_IRQ
    ldr     sp, =interrupt_stack_end        @ nobody else uses it before the first thread runs

    ldr     r2, =bss_start
    ldr     r3, =bss_end
    mov     r4, #0
    mov     r5, #0
    mov     r6, #0
    mov     r7, #0
1:  stmia   r2!, {r4-r7}
    str     r1, [r0]                        @ the watchdog again: without the cache this may take a while
    cmp     r2, r3
    blo     1b

    ldr     r0, =at_zero
    ldr     r1, =jump_to_zero
    str     r1, [r0]

    bl      system_init
    bl      kernel_start
    ldr     r0, =main_thread                @ each program has one: the system, the recovery, the tests
    mov     r1, #0
    bl      kernel_run

@ ---------------------------------------------------------------- switching
    .global thread_switch, thread_load
interrupt:
    sub     lr, lr, #4                      @ where the thread has to go on
    stmdb   sp, {r0, r1, lr}                @ only for a moment, therefore sp stays
    sub     r0, sp, #12
    mrs     r1, spsr
    msr     cpsr_c, #THREAD_MODE | NO_IRQ
    sub     sp, sp, #4                      @ place for the pc
    stmdb   sp!, {r2-r12, lr}
    ldmia   r0, {r2, r3, r4}                @ r0, r1, pc
    str     r4, [sp, #48]
    stmdb   sp!, {r1, r2, r3}               @ cpsr, r0, r1
    ldr     r5, =irq_run
    b       save

thread_switch:
    str     lr, [sp, #-4]!                  @ pc: back to the caller
    stmdb   sp!, {r0-r12, lr}
    mrs     r1, cpsr
    str     r1, [sp, #-4]!
    ldr     r5, =thread_choose

save:                                       @ r5: function that decides who comes next
    ldr     r4, =thread_current
    ldr     r0, [r4]
    str     sp, [r0]
    msr     cpsr_c, #IRQ_MODE | NO_IRQ      @ leaves the stack of the thread
    mov     lr, pc
    bx      r5

thread_load:
    msr     cpsr_c, #THREAD_MODE | NO_IRQ
    ldr     r0, =thread_current
    ldr     r0, [r0]
    ldr     sp, [r0]
    ldr     r0, [sp], #4
    msr     spsr_cxsf, r0
    ldmia   sp!, {r0-r12, lr, pc}^          @ also puts spsr into cpsr

@ ---------------------------------------------------------------- exceptions
    .macro  exception name, number
\name:
    stmdb   sp!, {r0-r12, lr}
    mov     r0, #\number
    b       report
    .endm

    exception undefined, 1
    exception software_interrupt, 2
    exception prefetch_abort, 3
    exception data_abort, 4
    exception fast_interrupt, 5

report:
    mov     r1, sp
    mrs     r2, spsr
    mrs     r4, cpsr
    orr     r3, r2, #NO_IRQ
    bic     r3, r3, #0x20                   @ never into Thumb state this way
    msr     cpsr_c, r3                      @ a look at sp and lr of the mode it came from
    mov     r5, sp
    mov     r6, lr
    msr     cpsr_c, r4
    mov     r3, r5
    str     r6, [sp, #-8]!
    bl      exception_panic                 @ (number, r0-r12 and lr of the exception, cpsr, sp, lr)

jump_to_zero:                               @ a call of a null pointer: still in the mode of the caller, lr tells who it was
    stmdb   sp!, {r0-r12, lr}
    mov     r0, #0
    mov     r1, sp
    mrs     r2, cpsr
    add     r3, sp, #56
    str     lr, [sp, #-8]!
    bl      exception_panic
