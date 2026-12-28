/* VeedPack example: a new page for the firmware, tried alone: a counter. OK counts, LEFT takes one away, LEFT held goes back to 0, POWER ends it.
 *
 *     python examples/run.py page -s 5 -k 500:OK 800:OK 1100:OK 1400:LEFT 4500:POWER -p 4000:page.png          docs/programming/firmware-map.md */
#include "../src/ui/ui.h"
#include "../src/services/settings.h"

static u32 count;                                           /* a static variable: the page finds it again when it is opened the next time */

static void counter(void)
{
    char s[12];
    for (;;) {
        u32 k = page_key(20);                               /* waits for at most 20 ms, and does what every page has to do: light, lamp, switching off */
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;                      /* GONE: end at once, the main program knows why */
        if (k == (KEY_PRESS | KEY_OK)) count++;
        if (k == (KEY_PRESS | KEY_LEFT) && count) count--;
        if (k == (KEY_REPEAT | KEY_LEFT)) count = 0;
        if (!(p = page(500))) continue;                     /* nothing to draw: the screen is dark, or nothing has changed for a while */
        head(p, "Counter", 0, 0);
        fmt(s, sizeof s, "%u", count);
        text_center(p, 160, 70, s, NUMBERS, WHITE);
        foot(p, "OK: one more    LEFT: one less");
        show(p);
    }
}

void main_thread(void *none)                                /* only for trying it. In the firmware the page is called from src/ui/home.c */
{
    (void)none;
    power_init();
    settings_reset();                                       /* the usual settings, without reading the flash chip */
    rtc_init();
    input_init();
    lcd_init();
    sound_init();
    show(picture());
    wake();                                                 /* light on */
    counter();
    log_line("the counter was at %u", count);
    lcd_wait();
    system_restart();
}
