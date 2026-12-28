/* VeedPack example: the live picture of the camera.
 *
 *     python examples/run.py live -s 6 -k 3000:RIGHT 4500:POWER -p 2500:live.png      docs/programming/drivers.md */
#include "../src/ui/gfx.h"

void main_thread(void *none)
{
    struct camera_info i;
    u32 k, zoom = 100, count = 0, second = 0;
    u16 *p;
    char s[40];
    int r;
    (void)none;
    power_init();
    input_init();
    lcd_init();
    r = camera_start(960);                                  /* 4:3; it needs 0.2 s until the first picture and about 600 KB of memory */
    if (r < 0) panic("the image sensor does not answer (%d)", r);
    for (;;) {
        p = camera_picture(1000);                           /* waits for the next one. It belongs to us until the one after the next comes */
        if (!p) { log_line("no picture"); continue; }
        if (!count++) log_line("the first picture");
        fmt(s, sizeof s, "%u.%u x", zoom / 100, zoom / 10 % 10);
        text(p, 14, 208, s, MEDIUM, WHITE);                 /* we may draw in it */
        lcd_show(p);
        if (count == 1) { lcd_wait(); light_set(true); }
        if (now_ms() / 1000 != second) {
            second = now_ms() / 1000;
            camera_get_info(&i);
            log_line("%u pictures, %u lost; exposure %u lines, gain %u/64, brightness %u", i.pictures, i.lost, i.lines, i.gain, i.brightness);
        }
        if (!queue_get(&key_queue, &k, 0)) continue;
        if (k == (KEY_PRESS | KEY_POWER)) break;
        if (k == (KEY_PRESS | KEY_LEFT)) zoom = MAX(zoom - 50, 100);
        if (k == (KEY_PRESS | KEY_RIGHT)) zoom = MIN(zoom + 50, 400);
        camera_zoom(zoom);
    }
    lcd_wait();                                             /* the screen may still be sending one of its pictures */
    camera_stop();
    system_restart();
}
