/* VeedPack: the alarm clock. The camera may be off: then the clock in its always-on part switches it on */
#include "ui.h"
#include "../services/settings.h"
#include "../services/audio.h"

#define RING_MS 90000

static const char *const modes[] = { "off", "once", "every day" };

static bool tomorrow(const struct date *now, u32 hour, u32 minute) { return now->hour * 60 + now->minute >= hour * 60 + minute; }

void alarm_plan(void)
{
    struct date d;
    if (settings.alarm == ALARM_OFF) { rtc_alarm_set(0); return; }
    rtc_get(&d);
    if (tomorrow(&d, settings.alarm_hour, settings.alarm_minute) && ++d.day > month_days(d.year, d.month)) {
        d.day = 1;
        if (++d.month > 12) { d.month = 1; d.year++; }
    }
    d.hour = settings.alarm_hour;
    d.minute = settings.alarm_minute;
    d.second = 0;
    if (rtc_alarm_set(&d) < 0) log_line("the alarm could not be set");
}

/* ---------------------------------------------------------------- the time has come */

bool alarm_ring(void)
{
    u32 start = now_ms(), k;
    bool lamp = lamp_get(), seen = false;
    struct date d;
    char s[8];
    if (settings.alarm == ALARM_ONCE) settings.alarm = ALARM_OFF;
    settings_save();
    alarm_plan();
    wake();
    audio_signal(SIGNAL_ALARM);
    while (!seen && !leave && now_ms() - start < RING_MS) {
        bool bright = (now_ms() - start) / 400 & 1;
        u16 *p = picture();
        busy();
        if (bright) box(p, 0, 0, W, H, WHITE);
        rtc_get(&d);
        fmt(s, sizeof s, "%u:%02u", d.hour, d.minute);
        text_center(p, 160, 62, s, NUMBERS, bright ? BLACK : WHITE);
        text_center(p, 160, 160, "Wake up", LARGE, bright ? BLACK : AMBER);
        show(p);
        lamp_set(bright);
        k = key(40);
        seen = k != GONE && k & (KEY_CLICK | KEY_HOLD);
    }
    audio_signal(SIGNAL_NONE);
    lamp_set(lamp);
    return seen;
}

/* ---------------------------------------------------------------- the page */

static void draw(u16 *p, struct field *a)
{
    struct date now;
    if (!p) return;
    rtc_get(&now);
    text(p, 59, 74, ":", LARGE, AMBER);
    if (a[2].value == ALARM_OFF) { text(p, 14, 126, "The alarm is off.", MEDIUM, ORANGE); return; }
    text(p, 14, 126, tomorrow(&now, a[0].value, a[1].value) ? "Rings tomorrow," : "Rings today,", MEDIUM, ORANGE);
    text(p, 14, 148, "also when the camera is off.", MEDIUM, ORANGE);
}

void alarm_page(void)
{
    struct field a[] = {
        { settings.alarm_hour, 0, 23, 14, 74, "%02u", 0 }, { settings.alarm_minute, 0, 59, 74, 74, "%02u", 0 },
        { settings.alarm == ALARM_OFF ? ALARM_ONCE : settings.alarm, 0, 2, 160, 74, 0, modes },         /* who opens this page wants to be woken up */
    };
    if (!fields("Alarm clock", a, COUNT(a), draw)) return;
    settings.alarm_hour = a[0].value;
    settings.alarm_minute = a[1].value;
    settings.alarm = a[2].value;
    settings_save();
    alarm_plan();
}
