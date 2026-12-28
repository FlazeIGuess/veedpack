/* VeedPack: interrupts. Registers: docs/hardware/system.md */
#include "internal.h"

#define SOURCES 0x40
#define WAITING REG(0xD0100028)                             /* number of a source that waits, 0 = none */
#define MASK_HIGH REG(0xD0100030)                           /* 1 = off; source 0x21 is bit 31, 0x40 is bit 0 */
#define MASK_FIQ REG(0xD0100034)
#define MASK_ALL REG(0xD0100038)
#define MASK_LOW REG(0xD0100054)                            /* the same for 1 ... 0x20 */
#define I_BIT 0x80                                          /* in cpsr: no interrupts */
#define TOO_OFTEN 1000                                      /* so many handlers without a break: one of them is too slow or does not clear its cause */

static void (*handlers[SOURCES + 1])(void);
bool irq_running;

u32 irq_off(void)
{
    u32 state, off;
    __asm__ volatile("mrs %0, cpsr\n\torr %1, %0, #0x80\n\tmsr cpsr_c, %1" : "=r"(state), "=r"(off) : : "memory");
    return state;
}

/* A thread that is more urgent does not run before this point. So irq_off protects against other threads, too, and sem_post is allowed
 * in between. In interrupts the state is always "off"; there the switch happens at the end of irq_run. */
void irq_restore(u32 state)
{
    if (!(state & I_BIT) && thread_ready.first != thread_current) thread_switch();
    __asm__ volatile("msr cpsr_c, %0" : : "r"(state) : "memory");
}

void irq_start(void)
{
    MASK_LOW = 0xFFFFFFFF;
    MASK_HIGH = 0xFFFFFFFF;
    MASK_FIQ = 0xF;
    MASK_ALL = 0;
}

static void check(u32 source) { if (!source || source > SOURCES) panic("there is no interrupt %x", source); }

void irq_set(u32 source, void (*handler)(void))
{
    check(source);
    handlers[source] = handler;
}

static void mask(u32 source, bool off)
{
    volatile u32 *m = source > 0x20 ? &MASK_HIGH : &MASK_LOW;
    u32 bit = 1u << (-source & 31), state;
    check(source);
    state = irq_off();
    *m = off ? *m | bit : *m & ~bit;
    irq_restore(state);
}

void irq_enable(u32 source) { mask(source, false); }
void irq_disable(u32 source) { mask(source, true); }

/* Called by start.S, on the stack of the interrupts */
void irq_run(void)
{
    u32 n, count = 0;
    thread_check();
    irq_running = true;
    while ((n = WAITING)) {
        if (n > SOURCES || !handlers[n]) panic("interrupt %x has no handler", n);
        if (++count > TOO_OFTEN) panic("interrupt %x does not end", n);             /* the watchdog may not notice, because the tick still comes */
        handlers[n]();
        if (interrupt_stack[0] != STACK_PATTERN) panic("interrupt %x needs too much stack", n);
    }
    irq_running = false;
    thread_choose();
}
