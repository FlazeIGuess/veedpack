/* VeedPack: what is running here - version, keys, live values */
#include "ui.h"

static void row(u16 *p, s32 y, const char *name, const char *v)
{
    text(p, 14, y, name, MEDIUM, AMBER);
    text(p, 116, y, v, MEDIUM, WHITE);
}

static void about_version(u16 *p)
{
    static const char *const battery_text[] = { "empty", "low", "half", "good", "full" };
    char s[48];
    u32 t = now_ms() / 1000;
    struct date d;
    text(p, 14, 12, "VeedPack " VERSION, LARGE, WHITE);
    text(p, 14, 42, "free software, written from zero", SMALL, ORANGE);
    fmt(s, sizeof s, "%s%s", battery_text[battery_level()], power_charging() ? ", charging" : "");
    row(p, 76, "Battery", s);
    rtc_get(&d);
    fmt(s, sizeof s, "%u-%02u-%02u  %u:%02u:%02u", d.year, d.month, d.day, d.hour, d.minute, d.second);
    row(p, 98, "Clock", s);
    fmt(s, sizeof s, "%u:%02u:%02u", t / 3600, t / 60 % 60, t % 60);
    row(p, 120, "Running", s);
}

static void about_keys(u16 *p)
{
    static const char *const l[][2] = {
        { "LEFT, RIGHT", "move" }, { "OK", "opens or confirms" }, { "POWER", "one step back" }, { "... hold", "switches the camera off" },
        { "SHUTTER", "leads to the camera" }, { "PROJECTOR, hold", "projector lamp on or off" },
    };
    u32 i;
    text(p, 14, 12, "Keys", LARGE, WHITE);
    for (i = 0; i < COUNT(l); i++) { text(p, 14, 52 + i * 23, l[i][0], SMALL, AMBER); text(p, 130, 52 + i * 23, l[i][1], SMALL, WHITE); }
}

static void about_live(u16 *p)
{
    struct thread_info t;
    char s[48];
    u32 i, y;
    text(p, 14, 8, "Live values", MEDIUM, WHITE);
    fmt(s, sizeof s, "%u KB free, %u MHz, battery %u, keys %02x", mem_available() / 1024, system_clock() / 1000000, battery_raw(), keys_down());
    text(p, 14, 32, s, SMALL, WHITE);
    text(p, 14, 54, "Thread", SMALL, ORANGE); text_right(p, 118, 54, "level", SMALL, ORANGE);
    text_right(p, 230, 54, "stack free", SMALL, ORANGE); text_right(p, 306, 54, "ms used", SMALL, ORANGE);
    for (i = 0, y = 70; y < 215 && thread_get_info(i, &t); i++, y += 15) {
        text(p, 14, y, t.name, SMALL, AMBER);
        fmt(s, sizeof s, "%u", t.prio); text_right(p, 118, y, s, SMALL, WHITE);
        fmt(s, sizeof s, "%u of %u", t.stack_free, t.stack_size); text_right(p, 230, y, s, SMALL, WHITE);
        fmt(s, sizeof s, "%u", t.run_ms); text_right(p, 306, y, s, SMALL, WHITE);
    }
}

void about(void)
{
    static void (*const part[])(u16 *) = { about_version, about_keys, about_live };
    u32 n = 0, i;
    for (;;) {
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_OK) || k == (KEY_CLICK | KEY_POWER)) return;
        n = moved(k, n, COUNT(part));
        if (!(p = page(250))) continue;
        part[n](p);
        for (i = 0; i < COUNT(part); i++) box(p, 142 + i * 14, 226, 8, 4, i == n ? WHITE : EMBER);
        show(p);
    }
}
