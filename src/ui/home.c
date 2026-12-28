/* VeedPack: the main program and the home screen */
#include "ui.h"
#include "../services/audio.h"
#include "../services/settings.h"

static void extras(void)
{
    static const struct line l[] = {
        { "Music", "MP3 and WAV files from the card." },
        { "Programs", "Everything from the folder VEEDPACK." },
        { "USB", "Drive or webcam for a computer." },
    };
    static void (*const run[COUNT(l)])(void) = { music, program_page, usb_page };
    static u32 place;
    u32 i;
    while ((i = list("Extras", l, COUNT(l), &place)) < COUNT(l)) run[i]();
}

static void tools(void)
{
    static const struct line l[] = { { "Stopwatch", 0 }, { "Countdown", 0 }, { "Calculator", 0 }, { "Calendar", 0 }, { "Alarm clock", 0 } };
    static void (*const run[COUNT(l)])(void) = { stopwatch, countdown, calculator, calendar, alarm_page };
    static u32 place;
    u32 i;
    while ((i = list("Tools", l, COUNT(l), &place)) < COUNT(l)) run[i]();
}

static const struct { const char *name; void (*run)(void); } programs[] = {
    { "Camera", camera }, { "Video", video }, { "Album", album }, { "Extras", extras }, { "Tools", tools }, { "Settings", setup },
};

/* The window on the right shows the picture before this one, and that contains such a window, too: a real feedback loop.
 * It turns a little all the time, so the copies wind into a tunnel. */
static void loop_window(u16 *p, u32 t)                      /* t in 1/100 s */
{
    if (last) aged_window(p, 152, 62, 156, 116, last, isin(t * 160) >> 5, 0x20000 + isin(t * 97) / 3, isin(t * 70) * 10, icos(t * 53) * 8);
    frame(p, 150, 60, 160, 120, 2, WHITE);
}

static u32 choose(void)                                     /* the home screen; returns a program or GONE */
{
    static u32 chosen;
    s32 bar = chosen * 256;
    struct date d;
    char s[16];
    for (;;) {
        u32 k = page_key(5), i;
        u16 *p;
        if (k == GONE) return GONE;
        if (k == (KEY_CLICK | KEY_OK)) return chosen;
        chosen = moved(k, chosen, COUNT(programs));
        if (!(p = page(80))) continue;
        bar = approach(bar, chosen * 256);
        for (i = 0; i < COUNT(programs); i++) if (i != chosen) text(p, 14, 21 + i * 34, programs[i].name, LARGE, AMBER);
        box(p, 0, 20 + (bar * 34 >> 8), 136, 34, WHITE);
        if (ABS(bar - (s32)chosen * 256) < 128) text(p, 14, 21 + chosen * 34, programs[chosen].name, LARGE, BLACK);
        rtc_get(&d);
        fmt(s, sizeof s, "%u:%02u", d.hour, d.minute);
        text(p, 150, 26, s, MEDIUM, WHITE);
        if (lamp_get()) symbol(p, 262, 29, SY_LAMP, WHITE);
        battery(p, 285, 30, battery_level(), WHITE);
        text(p, 150, 190, "VeedPack " VERSION, MEDIUM, AMBER);
        loop_window(p, now_ms() / 10);
        show(p);
    }
}

static void all_the_time(u32 event)
{
    if (event & KEY_PRESS && settings.key_sound) audio_signal(SIGNAL_KEY);
    if (rtc_alarm_rang()) alarm_ring();
    if (!is_busy() && !leave && usb_new()) leave = LEAVE_USB;
    audio_rest();
}

static void empty(void)                                     /* instead of the good-bye */
{
    u16 *p = picture();
    battery(p, 148, 84, 0, WHITE);
    text_center(p, 160, 104, "Battery empty", LARGE, WHITE);
    text_center(p, 160, 146, "Please charge the camera.", MEDIUM, AMBER);
    show(p);
    wake();
    sleep_ms(3000);
    lcd_wait();
    light_set(false);
}

static void off(void)
{
    lamp_set(false);
    if (battery_empty()) empty(); else bye();
    SURVIVOR->starts = 0;
    power_off();
}

void home(void)
{
    audio_volume(settings.volume);
    besides = all_the_time;
    usb_watch();
    if (power_start_cause() != START_ALARM) hello();
    else if (!alarm_ring()) leave = LEAVE_OFF;
    for (;;) {
        enum leave to = leave;
        u32 i;
        leave = STAY;
        switch (to) {
        case LEAVE_OFF: off(); break;
        case LEAVE_USB: usb_page(); break;
        case LEAVE_CAMERA: camera(); break;
        default: if ((i = choose()) != GONE) programs[i].run();
        }
    }
}
