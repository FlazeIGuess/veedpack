/* VeedPack example: moving pictures. Two buffers, dots, colours, and how many pictures per second the screen can show.
 *
 *     python examples/run.py drawing -k 2500:POWER -p 2000:drawing.png                 docs/programming/drivers.md */
#include "../src/ui/gfx.h"

static void rainbow(u16 *p, u32 t)                          /* every dot is calculated: line y, column x is p[y * W + x] */
{
    u32 x, y;
    for (x = 0; x < W; x++) p[x] = rgb565(hsv(x * 256 / W + t, 255, 200));
    for (y = 1; y < 60; y++) memcpy(p + y * W, p, W * 2);   /* the other lines are the same */
}

static void ball(u16 *p, s32 mx, s32 my, s32 radius, u16 color)
{
    s32 x, y;
    for (y = MAX(my - radius, 0); y <= MIN(my + radius, H - 1); y++)
        for (x = MAX(mx - radius, 0); x <= MIN(mx + radius, W - 1); x++)
            if ((x - mx) * (x - mx) + (y - my) * (y - my) <= radius * radius) p[y * W + x] = color;
}

void main_thread(void *none)
{
    u16 *buffer[2], *p;
    u32 n, k, t, since, rate = 0;
    char s[32];
    (void)none;
    power_init();
    input_init();
    lcd_init();
    for (n = 0; n < 2; n++) if (!(buffer[n] = mem_alloc(W * H * 2))) panic("no memory for the pictures");
    since = now_ms();
    for (n = 0; ; n++) {
        p = buffer[n & 1];                                  /* one buffer is being sent, the other one belongs to us */
        t = now_ms();
        clear(p);
        rainbow(p, t / 20);
        ball(p, 160 + isin(t * 40) * 130 / 16384, 150 + icos(t * 60) * 60 / 16384, 22, AMBER);                    /* isin: 65536 = once around, result -16384 ... 16384 */
        fmt(s, sizeof s, "%u pictures/s", rate);
        text(p, 14, 208, s, MEDIUM, WHITE);
        lcd_show(p);                                        /* waits until the other buffer has been sent */
        if (n == 0) { lcd_wait(); light_set(true); }
        if (n % 32 == 31) {
            rate = 32000 / (now_ms() - since);
            since = now_ms();
            log_line("%u pictures/s", rate);
        }
        if (queue_get(&key_queue, &k, 0) && k == (KEY_PRESS | KEY_POWER)) break;                                     /* 0 = does not wait */
    }
    system_restart();
}
