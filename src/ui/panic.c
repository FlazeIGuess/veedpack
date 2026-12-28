/* VeedPack: the last page. Something has gone so wrong that only this function still runs; when it is finished the camera restarts */
#include "gfx.h"

#define AT 0x7B0000                                         /* over the end of the heap: nobody needs what is in there any more */

void panic_screen(const char *s)
{
    char line[56];
    u16 *p = (u16 *)AT;
    s32 y;
    u32 n;
    if ((u32)line - AT < W * H * 2) p -= 0x20000;           /* the stack we stand on is there, so 256 KB further down */
    clear(p);
    text(p, 14, 14, "VeedPack has stopped", LARGE, WHITE);
    text(p, 14, 50, "It starts again in a few seconds.", MEDIUM, AMBER);
    for (y = 88; *s && y < 225; y += 16) {
        for (n = 0; s[n] && s[n] != '\n' && n < sizeof line - 1; n++) {
            line[n] = s[n];
            line[n + 1] = 0;
            if (text_width(line, SMALL) > W - 28) break;    /* this letter belongs to the next line */
        }
        line[n] = 0;
        text(p, 14, y, line, SMALL, WHITE);
        s += n;
        if (*s == '\n') s++;
    }
    lcd_show_raw(p);
}
