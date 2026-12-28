/* VeedPack example: what happens when a program makes a mistake, and how to read about it afterwards.
 *
 *     python examples/run.py crash -k 1000:OK -p crash.png                              docs/programming/kernel.md */
#include "../src/ui/gfx.h"

static void (*volatile nobody)(void);                       /* 0: a function that nobody has set */

__attribute__((noinline)) static void deeper(u32 n)         /* uses 400 bytes of stack for each step */
{
    volatile u8 room[400];
    room[n % sizeof room] = n;
    sleep_ms(1);
    if (n) deeper(n - 1);
    room[0]++;
}

static void small_stack(void *none) { (void)none; deeper(10); }

void main_thread(void *none)
{
    u16 *p = mem_alloc(W * H * 2);
    u32 k;
    (void)none;
    if (SURVIVOR->crash[0]) log_line("the last crash was: %s", SURVIVOR->crash);    /* survives a restart, not switching off */
    SURVIVOR->crash[0] = 0;
    power_init();
    input_init();
    lcd_init();
    clear(p);
    text(p, 14, 20, "Which mistake?", LARGE, WHITE);
    text(p, 14, 70, "OK: calls a function that does not exist", MEDIUM, AMBER);
    text(p, 14, 95, "LEFT: gives memory back twice", MEDIUM, AMBER);
    text(p, 14, 120, "RIGHT: too little stack for a thread", MEDIUM, AMBER);
    text(p, 14, 145, "SHUTTER: its own panic()", MEDIUM, AMBER);
    text(p, 14, 170, "POWER: none, the end", MEDIUM, AMBER);
    lcd_show(p);
    lcd_wait();
    light_set(true);
    for (;;) {
        queue_get(&key_queue, &k, FOREVER);
        if (k == (KEY_PRESS | KEY_OK)) nobody();
        if (k == (KEY_PRESS | KEY_LEFT)) { mem_free(p); mem_free(p); }
        if (k == (KEY_PRESS | KEY_RIGHT)) thread_start("small", small_stack, 0, PRIO_MAIN, 1024);
        if (k == (KEY_PRESS | KEY_SHUTTER)) panic("SHUTTER was pressed after %u ms", now_ms());
        if (k == (KEY_PRESS | KEY_POWER)) system_restart();
    }
}
