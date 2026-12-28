/* VeedPack: hello and good-bye, made of the loop: every picture is the one before with something new on top */
#include "ui.h"

void hello(void)
{
    u32 start = now_ms();
    for (;;) {
        s32 now = (now_ms() - start) / 10, sink = now < 130 ? 0 : now - 130;                         /* 1/100 s */
        u16 *old = last, *p;
        if (now >= 270) break;
        p = picture();
        /* first a tunnel that twists to and fro, then the point where everything vanishes sinks */
        if (old) feed(p, old, now < 130 ? isin(now * 330) >> 4 : 0, 0x11400, 160, 108 + (sink > 80 ? 80 : sink));
        if (now < 105) frame(p, 2, 2, W - 4, H - 4, 5, WHITE);
        if (now >= 40) {                                    /* the name comes out of the tunnel, a little too far, and settles */
            s32 d = now - 40, size = d < 32 ? 24 + d * 9 : d < 48 ? 312 - (d - 32) * 7 / 2 : 256;
            glyph_scaled(p, 160, 104, WORDMARK, 0, size, WHITE);
        }
        if (now >= 205) {
            box(p, 60, 204, 200, 18, BLACK);
            text_center(p, 160, 206, "video + projector + feedback", SMALL, WHITE);
        }
        show(p);
        if (!old) { lcd_wait(); light_set(true); }          /* not before the first picture is there */
        sleep_ms(5);
    }
    wake();
}

void bye(void)
{
    static const u16 high[9] = { 140, 60, 20, 6, 3, 2, 2, 2, 2 }, wide[9] = { 320, 320, 320, 320, 320, 220, 90, 24, 0 };
    s32 i;
    for (i = 0; i < 28; i++) {                              /* the last picture disappears in the loop */
        u16 *old = last, *p = picture();
        if (old) feed(p, old, i * i * 5, 0x10400 + i * 800, 160, 84);
        if (i > 8 && i < 25) text_center(p, 160, 160, "See you", LARGE, WHITE);
        show(p);
        sleep_ms(20);
    }
    for (i = 0; i < 9; i++) {                               /* and the tube goes dark */
        u16 *p = picture();
        box(p, 160 - wide[i] / 2, 120 - high[i] / 2, wide[i], high[i], i < 1 ? AMBER : WHITE);
        show(p);
        sleep_ms(20);
    }
    lcd_wait();
    light_set(false);
}
