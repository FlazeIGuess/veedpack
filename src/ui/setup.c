/* VeedPack: the settings */
#include "ui.h"
#include "../services/settings.h"
#include "../services/storage.h"
#include "../services/audio.h"

/* ---------------------------------------------------------------- date and time */

static void around_clock(u16 *p, struct field *a)
{
    static const char *const days[] = { "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun" };
    char s[24];
    a[2].max = month_days(a[0].value, a[1].value);
    a[2].value = MIN(a[2].value, a[2].max);
    if (!p) return;
    text(p, 90, 74, "-", LARGE, AMBER);
    text(p, 150, 74, "-", LARGE, AMBER);
    text(p, 59, 126, ":", LARGE, AMBER);
    fmt(s, sizeof s, "%s, %u %s", days[weekday(a[0].value, a[1].value, a[2].value)], a[2].value, month_names[a[1].value - 1]);
    text(p, 14, 178, s, MEDIUM, ORANGE);
}

static void set_clock(void)
{
    struct date d;
    rtc_get(&d);
    struct field a[] = {
        { d.year, 2000, 2099, 14, 74, "%u", 0 }, { d.month, 1, 12, 106, 74, "%02u", 0 }, { d.day, 1, 31, 166, 74, "%02u", 0 },
        { d.hour, 0, 23, 14, 126, "%02u", 0 }, { d.minute, 0, 59, 74, 126, "%02u", 0 },
    };
    if (!fields("Date and time", a, COUNT(a), around_clock)) return;
    d = (struct date){ .year = a[0].value, .month = a[1].value, .day = a[2].value, .hour = a[3].value, .minute = a[4].value };
    if (rtc_set(&d) < 0) note("It did not work", "The clock does not answer.", "");
    alarm_plan();
}

/* ---------------------------------------------------------------- things to do */

static void update(void) { if (with_card()) install_page(VEEDPACK_FILES); }
static void go_back(void) { if (with_card()) install_page(OTHER_FILES); }
static void save_chip(void) { if (with_card()) backup_page(); }

static void format(void)
{
    if (storage_card() == CARD_NONE) { note("No memory card", "Please put one in", "and try again."); return; }
    if (ask("Format card?", "Deletes everything that is", "on the memory card.", "Delete") != 1) return;
    if (storage_format() < 0) note("It did not work", "Please try another card.", "");
    else note("Done", "The card is empty and ready.", "");
}

static void defaults(void) { if (ask("Defaults?", "Puts all settings back.", "Photos and videos stay.", "Reset") == 1) settings_reset(); }
static void restart(void) { if (ask("Restart?", "Starts the camera again.", "Nothing is lost.", "Restart") == 1) { settings_save(); system_restart(); } }

/* ---------------------------------------------------------------- the list */

struct choice { u8 value; const char *name; };
static const struct choice dark[] = { { 1, "1 min" }, { 2, "2 min" }, { 5, "5 min" }, { 10, "10 min" }, { 0, "never" } };
static const struct choice volume[] = { { 0, "off" }, { 1, "1" }, { 2, "2" }, { 3, "3" }, { 4, "4" }, { 5, "5" }, { 6, "6" }, { 7, "7" }, { 8, "8" }, { 9, "9" }, { 10, "10" } };
static const struct choice on_off[] = { { 0, "off" }, { 1, "on" } };
static const struct choice timer[] = { { 0, "off" }, { 3, "3 s" }, { 10, "10 s" } };
static const struct choice series[] = { { 1, "off" }, { 3, "3 photos" }, { 5, "5 photos" }, { 10, "10 photos" } };
static const struct choice photo[] = { { PHOTO_4_3, "960 x 720" }, { PHOTO_16_9, "1280 x 720" } };
static const struct choice film[] = { { VIDEO_SMALL, "640 x 480" }, { VIDEO_4_3, "960 x 720" }, { VIDEO_16_9, "1280 x 720" } };
static const struct choice loop[] = { { 0, "off" }, { 1, "1 min" }, { 3, "3 min" }, { 5, "5 min" }, { 10, "10 min" } };
static const struct choice mains[] = { { 50, "50 Hz" }, { 60, "60 Hz" } };
static const struct choice off[] = { { 3, "3 min" }, { 5, "5 min" }, { 10, "10 min" }, { 30, "30 min" }, { 0, "never" } };

static const struct item { const char *name, *hint; void (*run)(void); u8 *value; const struct choice *choice; u32 choices; } items[] = {
    { "Volume", 0, 0, &settings.volume, volume, COUNT(volume) },
    { "Key sound", 0, 0, &settings.key_sound, on_off, COUNT(on_off) },
    { "Photo", "Real size. With an effect: 320 x 240.", 0, &settings.photo_size, photo, COUNT(photo) },
    { "Self-timer", 0, 0, &settings.self_timer, timer, COUNT(timer) },
    { "Series", "So many photos with one press.", 0, &settings.series, series, COUNT(series) },
    { "Video", "Real size. With an effect: 320 x 240.", 0, &settings.video_size, film, COUNT(film) },
    { "Video sound", 0, 0, &settings.video_sound, on_off, COUNT(on_off) },
    { "Loop video", "Deletes the oldest videos.", 0, &settings.loop_minutes, loop, COUNT(loop) },
    { "Lamp light", "Against stripes. America: 60 Hz.", 0, &settings.mains, mains, COUNT(mains) },
    { "Date and time", 0, set_clock, 0, 0, 0 },
    { "Screen off", "When nobody touches the camera.", 0, &settings.dark_after, dark, COUNT(dark) },
    { "Switch off", "When nobody touches the camera.", 0, &settings.off_after, off, COUNT(off) },
    { "Format card", "Deletes everything on the card.", format, 0, 0, 0 },
    { "Defaults", "Puts all settings back.", defaults, 0, 0, 0 },
    { "Update", "Installs a version from the card.", update, 0, 0, 0 },
    { "Save the chip", "Copies the whole chip to the card.", save_chip, 0, 0, 0 },
    { "Back to the original", "Installs your copy from the card.", go_back, 0, 0, 0 },
    { "Restart", 0, restart, 0, 0, 0 },
    { "About VeedPack", "Version, keys, live values.", about, 0, 0, 0 },
};

static u32 chosen_value(const struct item *a)
{
    u32 i;
    for (i = 0; i < a->choices; i++) if (a->choice[i].value == *a->value) return i;
    return 0;
}

static void value_text(u32 i, char *out)
{
    struct date d;
    out[0] = 0;
    if (items[i].value) fmt(out, 24, "%s", items[i].choice[chosen_value(items + i)].name);
    if (items[i].run == set_clock) { rtc_get(&d); fmt(out, 24, "%u:%02u", d.hour, d.minute); }
}

void setup(void)
{
    static u32 place;
    struct line l[COUNT(items)];
    s32 slide = place * 256;
    bool edit = false;
    u32 i;
    for (i = 0; i < COUNT(items); i++) l[i] = (struct line){ items[i].name, items[i].hint };
    for (;;) {
        const struct item *a = items + place;
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE) break;
        if (edit) {
            i = chosen_value(a);
            *a->value = a->choice[moved(k, i, a->choices)].value;
            if (k & (KEY_PRESS | KEY_REPEAT)) audio_volume(settings.volume);
            if (k == (KEY_CLICK | KEY_OK) || k == (KEY_CLICK | KEY_POWER)) edit = false;
        } else {
            if (k == (KEY_CLICK | KEY_POWER)) break;
            if (k == (KEY_CLICK | KEY_OK)) {
                if (a->value) edit = true;
                else { a->run(); if (leave) break; }
            }
            place = moved(k, place, COUNT(items));
        }
        if (!(p = page(500))) continue;
        slide = approach(slide, place * 256);
        draw_lines(p, l, COUNT(items), place, slide, value_text, edit);
        head(p, "Settings", place, COUNT(items));
        if (edit) foot(p, "LEFT/RIGHT: change    OK: done");
        else if (l[place].hint) foot(p, l[place].hint);
        show(p);
    }
    settings_save();
}
