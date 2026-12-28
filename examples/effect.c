/* VeedPack example: a new effect for the live picture, tried alone. RIGHT and LEFT change its strength, POWER ends it.
 *
 *     python examples/run.py effect -s 6 -k 2500:RIGHT 5000:POWER -p 2400:effect.png      docs/programming/firmware-map.md */
#include "../src/ui/gfx.h"

static u32 strength = 1;                                    /* in the firmware: settings.strength */

/* Poster: only some steps of each colour are left, and a bright line runs down the picture.
 * There are 76800 dots in a picture and 40 ms until the next one comes, that is 75 cycles of the processor for each dot, and most of
 * them are needed for other things. So two dots at a time, and nothing complicated for each of them. */
static void poster(u16 *pic, u32 t)                         /* t: time in 1/100 s, for everything that moves */
{
    static const u32 keep[] = { 0xE71CE71C, 0xC618C618, 0x84108410 };               /* the highest 3, 2 or 1 bits of red, green and blue, for two dots */
    u32 *p = (u32 *)pic, *end = p + W * H / 2, mask = keep[strength];
    u32 y = t * 2 % H;
    while (p < end) { p[0] &= mask; p[1] &= mask; p[2] &= mask; p[3] &= mask; p += 4; }
    fill_words(pic + y * W, 0xFFFFFFFF, W * 2);
}

void main_thread(void *none)
{
    u32 k, before, us, count = 0;
    u16 *p;
    (void)none;
    power_init();
    input_init();
    lcd_init();
    if (camera_start(960) < 0) panic("the image sensor does not answer");
    for (;;) {
        if (!(p = camera_picture(1000))) continue;
        before = now_us();
        poster(p, now_ms() / 10);
        us = now_us() - before;
        lcd_show(p);
        if (!count++) { lcd_wait(); light_set(true); }
        if (count % 50 == 0) log_line("strength %u: %u us for a picture", strength, us);
        if (!queue_get(&key_queue, &k, 0)) continue;
        if (k == (KEY_PRESS | KEY_POWER)) break;
        if (k == (KEY_PRESS | KEY_RIGHT) && strength < 2) strength++;
        if (k == (KEY_PRESS | KEY_LEFT) && strength) strength--;
    }
    lcd_wait();
    camera_stop();
    system_restart();
}
