/* VeedPack example: finding something out. How fast are the 16 rates of time base A? docs/hardware/system.md, "Timers", knows its register, but not the rates.
 *
 *     python examples/run.py timebase -s 20            the model does not have this unit, so nothing comes
 *     python tools/ram.py run build/examples/timebase.bin --seconds 60                 the camera knows the answer            docs/programming/finding-out.md */
#include "../src/drivers/drv.h"

#define TIME_BASE REG(0xC0030000)
enum { ON = 1 << 13, INTERRUPT = 1 << 14, FLAG = 1 << 15 }; /* bits 3:0: the rate */
#define TIME_BASE_IRQ 0x22

static volatile u32 count, first, last;                     /* interrupts, us of the first and the last one */
static u32 control;

static void tick(void)
{
    TIME_BASE = control | FLAG;                             /* writing 1 clears the flag */
    last = now_us();
    if (!count++) first = last;
}

static void measure(u32 rate)
{
    u32 n, us;
    control = rate | ON | INTERRUPT;
    count = 0;
    TIME_BASE = FLAG;                                       /* stopped, and an old flag is gone */
    irq_enable(TIME_BASE_IRQ);
    TIME_BASE = control;
    sleep_ms(1000);
    irq_disable(TIME_BASE_IRQ);
    TIME_BASE = FLAG;
    n = count;
    us = last - first;                                      /* n interrupts have n - 1 pauses between them */
    if (n < 2) log_line("rate %u: %u in one second", rate, n);
    else log_line("rate %u: %u in one second, one every %u.%03u ms", rate, n, us / (n - 1) / 1000, us / (n - 1) % 1000);
}

void main_thread(void *none)
{
    u32 rate;
    (void)none;
    power_init();
    log_line("the register reads %x", TIME_BASE);
    irq_set(TIME_BASE_IRQ, tick);
    for (rate = 0; rate < 16; rate++) measure(rate);
    system_restart();
}
