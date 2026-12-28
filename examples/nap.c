/* VeedPack example: a thread sleeps until a unit has finished its job. Here the unit is timer 2, and the job is to wait for less than a millisecond.
 *
 *     python examples/run.py nap                                                       docs/programming/own-driver.md */
#include "../src/drivers/drv.h"

/* ---------------------------------------------------------------- the driver. Registers: docs/hardware/system.md, "Timers" */

#define TIMER(o) REG(0xC0020040 + (o))                      /* timer 2: nobody else uses it */
enum { CONTROL = 0x00, RELOAD = 0x08 };
enum { RUN = 1 << 13, INTERRUPT = 1 << 14, OVERFLOW = 1 << 15, SOURCE = 0x60 };     /* CONTROL; SOURCE: SYSCLK / 2 = 72 MHz */
#define TIMER_IRQ 0x2A

static struct sem over;

static void timer_interrupt(void)
{
    TIMER(CONTROL) = SOURCE | OVERFLOW;                     /* stops the timer and clears its flag: the cause of the interrupt is gone */
    sem_post(&over);                                        /* the thread goes on */
}

static void nap_init(void)
{
    TIMER(CONTROL) = 0;                                     /* a known state, whatever the program before this one has done */
    TIMER(CONTROL) = OVERFLOW;
    irq_set(TIMER_IRQ, timer_interrupt);                    /* first the handler, then the permission */
    irq_enable(TIMER_IRQ);
}

static int nap(u32 us)                                      /* 1 ... 900 */
{
    while (sem_wait(&over, 0)) ;                            /* left over from a job that was given up */
    TIMER(RELOAD) = 0x10000 - us * 72;                      /* it stands still, so the counter gets this value, too */
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT;
    if (sem_wait(&over, 10)) return 0;                      /* the other threads work meanwhile */
    TIMER(CONTROL) = 0;                                     /* it does not answer: back into a known state */
    return E_TIMEOUT;
}

/* ---------------------------------------------------------------- the program */

void main_thread(void *none)
{
    static const u32 times[] = { 50, 250, 900 };
    u32 i, t;
    int r;
    (void)none;
    power_init();
    nap_init();
    for (i = 0; i < COUNT(times); i++) {
        t = now_us();
        r = nap(times[i]);
        t = now_us() - t;
        log_line("nap(%u): %d, it took %u us", times[i], r, t);
    }
    system_restart();
}
