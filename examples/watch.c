/* VeedPack example: finding something out. Watches registers and writes down every change with its time. Here: the way of one picture to the panel,
 * because docs/hardware/display.md asks how long the rotator and the display block need.
 *
 *     python examples/run.py watch                     the model answers with the times that somebody has written into it
 *     python tools/ram.py run build/examples/watch.bin                                 the real ones           docs/programming/finding-out.md */
#include "../src/drivers/drv.h"

static const struct { const char *name; u32 address, mask; } watched[] = {          /* only registers that do not mind being read */
    { "rotator works", 0xC0240014, 1 },
    { "display block sends", 0xD05002C0, 1 },
};
static struct { u32 us, which, value; } seen[32];           /* first remember, print later: log_line takes longer than some of these things */

static u32 watch(u32 start, u32 us)                         /* from now on until us after start; returns the number of changes */
{
    u32 last[COUNT(watched)] = { 0 }, n = 0, i, t, v;       /* 0: a bit that is 1 already is a change, too */
    while ((t = now_us() - start) < us)
        for (i = 0; i < COUNT(watched); i++) {
            v = REG(watched[i].address) & watched[i].mask;
            if (v == last[i] || n == COUNT(seen)) continue;
            last[i] = v;
            seen[n].us = t;
            seen[n].which = i;
            seen[n++].value = v;
        }
    return n;
}

void main_thread(void *none)
{
    u16 *picture;
    u32 round, start, i, n;
    (void)none;
    power_init();
    lcd_init();
    picture = mem_alloc(LCD_W * LCD_H * 2);
    if (!picture) panic("no memory");
    memset(picture, 0x55, LCD_W * LCD_H * 2);
    for (round = 1; round <= 3; round++) {
        sleep_ms(100);
        start = now_us();
        lcd_show(picture);                                  /* returns at once. The interrupts of the driver lead the picture through the units */
        n = watch(start, 40000);
        log_line("picture %u", round);
        for (i = 0; i < n; i++) log_line("%6u us  %s: %u", seen[i].us, watched[seen[i].which].name, seen[i].value);
    }
    system_restart();
}
