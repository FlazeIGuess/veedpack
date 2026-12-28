/* VeedPack: what the files of the kernel share with each other and with start.S. Nobody else needs this */
#ifndef VEEDPACK_INTERNAL_H
#define VEEDPACK_INTERNAL_H
#include "../drivers/drv.h"

#define STACK_PATTERN 0x57ACC57A                            /* fills unused stacks; the lowest words of a stack have to keep it */

/* start.S */
extern u32 interrupt_stack[];                               /* lower end */
void thread_switch(void);                                   /* interrupts are off: gives the processor to the first ready thread, returns when that is this one again */
_Noreturn void thread_load(void);                           /* goes on with thread_current */

/* thread.c */
extern struct thread *thread_current;                       /* has the processor; 0 = the threads do not run yet */
extern struct waiters thread_ready;                         /* all that could run, the most urgent one first */
void clock_start(void);
void thread_choose(void);
void thread_check(void);                                    /* panic if the current thread has used up its stack */
const char *thread_name(void);

/* irq.c, heap.c, log.c */
extern bool irq_running;                                    /* a handler is at work */
void irq_start(void);
void mem_start(void);
void log_start(void);

/* fast.S; both need word aligned addresses and a multiple of 32 bytes, not 0 */
void copy_words(void *to, const void *from, u32 bytes);
void fill_words(void *to, u32 value, u32 bytes);
#endif
