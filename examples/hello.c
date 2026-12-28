/* VeedPack example: the first program. Words on the screen, a line in the log, and an answer to the keys.
 *
 *     python examples/run.py hello -k 1000:OK 2000:POWER -p hello.png                  docs/programming/first-program.md */
#include "../src/ui/gfx.h"

void main_thread(void *none)                                /* every program has this function; the kernel calls it */
{
    u32 k, clicks = 0;
    u16 *p;
    char s[40];
    (void)none;

    power_init();                                           /* the camera stays on when POWER is released */
    input_init();                                           /* keys and battery */
    lcd_init();                                             /* the screen is ready and black, its light is still off */

    p = mem_alloc(W * H * 2);                               /* a picture: 320 x 240 dots with 16 bits each */
    if (!p) panic("no memory for a picture");
    clear(p);
    text_center(p, W / 2, 80, "Hello", LARGE, WHITE);
    text_center(p, W / 2, 124, "This is my own program.", MEDIUM, AMBER);
    lcd_show(p);
    lcd_wait();                                             /* the picture is on the screen now ... */
    light_set(true);                                        /* ... so it may be seen */
    log_line("the picture is on the screen, %u KB of memory are free", mem_available() / 1024);

    for (;;) {
        queue_get(&key_queue, &k, FOREVER);                 /* sleeps until something happens with a key */
        if (k == (KEY_PRESS | KEY_POWER)) break;
        if (k != (KEY_CLICK | KEY_OK)) continue;
        fmt(s, sizeof s, "OK: %u", ++clicks);
        log_line("%s", s);
        box(p, 0, 170, W, 24, BLACK);
        text_center(p, W / 2, 170, s, MEDIUM, ORANGE);
        lcd_show(p);
        lcd_wait();                                         /* before p is changed again */
    }
    log_line("the end");
    system_restart();                                       /* back to the firmware in the flash chip, or to the loader if there is one */
}
