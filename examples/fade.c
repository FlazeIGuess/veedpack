/* VeedPack example: a driver of one's own. Timer 2 interrupts 10000 times per second and switches the LED so quickly that it looks dimmed.
 *
 *     python examples/run.py fade --pins -s 0.6                                        docs/programming/own-driver.md */
#include "../src/drivers/drv.h"

/* ---------------------------------------------------------------- the driver. Registers: docs/hardware/system.md, "Timers" */

#define TIMER(o) REG(0xC0020040 + (o))                      /* timer 2: nobody else uses it */
enum { CONTROL = 0x00, RELOAD = 0x08 };
enum { RUN = 1 << 13, INTERRUPT = 1 << 14, OVERFLOW = 1 << 15, SOURCE = 0x60 };     /* CONTROL; SOURCE: SYSCLK / 2 = 72 MHz */
#define TIMER_IRQ 0x2A
enum { STEPS = 100 };                                       /* 10000 interrupts / 100 steps = 100 times on and off per second: the eye sees no flicker */

static volatile u32 brightness;                             /* 0 ... STEPS. A single word: an interrupt sees either the old or the new value */

static void led_interrupt(void)                             /* runs with interrupts off: short, and without waiting */
{
    static u32 step;
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT | OVERFLOW;   /* writing 1 clears the flag. Without this the interrupt would never end */
    pin_write(PIN_LED, step < brightness);
    step = (step + 1) % STEPS;
}

static void led_start(void)
{
    TIMER(CONTROL) = 0;
    TIMER(RELOAD) = 0x10000 - 7200;                         /* counts of 72 MHz: 0.1 ms */
    TIMER(CONTROL) = OVERFLOW;                              /* an old flag */
    irq_set(TIMER_IRQ, led_interrupt);                      /* first the handler, then the permission */
    irq_enable(TIMER_IRQ);
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT;
}

static void led_stop(void)
{
    irq_disable(TIMER_IRQ);
    TIMER(CONTROL) = 0;
    pin_write(PIN_LED, 0);
}

/* ---------------------------------------------------------------- the program */

void main_thread(void *none)
{
    u32 i, k = 0;
    (void)none;
    power_init();
    input_init();
    led_start();
    for (i = 0; k != (KEY_PRESS | KEY_POWER); i++) {
        u32 x = i % 100, up = x < 50 ? x : 100 - x;         /* 0 ... 50 ... 0 */
        brightness = up * up * STEPS / 2500;                /* the square: for the eye the steps are equal then */
        if (!queue_get(&key_queue, &k, 20)) k = 0;
    }
    led_stop();
    system_restart();
}
