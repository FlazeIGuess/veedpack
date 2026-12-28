/* VeedPack: what all drivers need to work with registers */
#include "drv.h"

#define SHORT 50                                            /* us that may be spent with looking before others get the processor */

void reg_change(u32 address, u32 clear, u32 set)
{
    u32 state = irq_off();
    REG(address) = (REG(address) & ~clear) | set;
    irq_restore(state);
}

bool reg_wait(u32 address, u32 bits, u32 before, u32 limit_ms)
{
    u32 start = now_us(), t;
    do {
        t = now_us() - start;                               /* before the look: in between a more urgent thread may take a lot of time */
        if ((REG(address) ^ before) & bits) return true;
        if (t > SHORT) sleep_ms(1);
    } while (t <= limit_ms * 1000);
    return false;
}
