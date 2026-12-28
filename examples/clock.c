/* VeedPack example: the clock, which goes on while the camera is off.
 *
 *     python examples/run.py clock -k 2500:POWER -p 2000:clock.png                    docs/programming/drivers.md */
#include "../src/ui/gfx.h"

void main_thread(void *none)
{
    static const char *const days[] = { "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday" };
    static const char *const causes[] = { "the key", "the alarm", "the charger", "a restart" };
    u16 *p = mem_alloc(W * H * 2);
    struct date d;
    char s[40];
    u32 k, second = 60;
    (void)none;
    power_init();
    rtc_init();
    input_init();
    lcd_init();
    for (;;) {
        rtc_get(&d);                                        /* quick, may be called for every picture */
        if (d.second != second) {
            second = d.second;
            clear(p);
            fmt(s, sizeof s, "%02u:%02u:%02u", d.hour, d.minute, d.second);
            log_line("%s", s);
            text_center(p, W / 2, 60, s, NUMBERS, WHITE);
            fmt(s, sizeof s, "%s, %04u-%02u-%02u", days[d.weekday], d.year, d.month, d.day);
            text_center(p, W / 2, 150, s, MEDIUM, AMBER);
            fmt(s, sizeof s, "Started by %s", causes[power_start_cause()]);
            text_center(p, W / 2, 200, s, MEDIUM, ORANGE);
            lcd_show(p);
            lcd_wait();
            light_set(true);
        }
        if (queue_get(&key_queue, &k, 50) && k == (KEY_PRESS | KEY_POWER)) break;
    }
    system_restart();
}
