/* VeedPack: the live picture with effects, photos and films, and the menu that lies over it
 *
 *   LEFT, RIGHT   the next effect. In the menu: from line to line; in an open line: another value
 *   OK            opens the menu, opens and closes a line
 *   POWER         one step back
 *   PROJECTOR     hides or shows everything that lies over the picture, so that it does not appear in the feedback loop. Held: lamp
 *   SHUTTER       photo; film: start and stop
 *
 * Without an effect photos and films have all the dots of the sensor. With one they are what the screen shows, 320 x 240. Nothing is ever made larger
 * than it is, and the numbers at the top say what the next photo or film really has.
 * As a webcam it sends the same pictures to the computer, in the size that the computer has asked for. */
#include "ui.h"
#include "effects.h"
#include "../services/audio.h"
#include "../services/film.h"
#include "../services/listen.h"
#include "../services/photo.h"
#include "../services/usb.h"

static bool film;                                           /* what SHUTTER does here */
static bool recording;
static u32 record_start;
static bool cable;                                          /* webcam */
static struct { bool on, screen; u32 zoom, w; } sent;       /* what the computer gets */

/* ---------------------------------------------------------------- signs and words over the picture */

static char said[40];                                       /* a message for two seconds */
static u32 said_at;

static void say(const char *s) { fmt(said, sizeof said, "%s", s); said_at = now_ms(); }

static void label(u16 *p, s32 x, s32 y, const char *s, u16 color)                  /* the shadow makes it readable on every picture */
{
    text(p, x + 1, y + 1, s, MEDIUM, BLACK);
    text(p, x, y, s, MEDIUM, color);
}

static void label_right(u16 *p, s32 x, s32 y, const char *s, u16 color) { label(p, x - text_width(s, MEDIUM), y, s, color); }

static void sign(u16 *p, s32 x, s32 y, u32 which, u16 color)
{
    symbol(p, x + 1, y + 1, which, BLACK);
    symbol(p, x, y, which, color);
}

static void size_now(u32 *w, u32 *h);

static void signs(u16 *p)
{
    enum card_state card = storage_card();
    char s[16];
    u32 w, h;
    sign(p, 8, 8, film ? SY_VIDEO : SY_CAMERA, WHITE);
    if (!recording && !cable) { size_now(&w, &h); fmt(s, sizeof s, "%u x %u", w, h); label(p, 34, 6, s, WHITE); }
    if (lamp_get()) sign(p, 262, 8, SY_LAMP, WHITE);
    battery(p, 287, 10, battery_level(), BLACK);
    battery(p, 286, 9, battery_level(), WHITE);
    if (cable) label_right(p, 312, 214, sent.on ? "Webcam" : "Webcam, nobody is watching", sent.on ? WHITE : AMBER);
    else if (card == CARD_READY) sign(p, 300, 216, SY_CARD, WHITE);
    else label_right(p, 312, 214, card == CARD_NONE ? "no card" : "card not readable", AMBER);
    if (settings.effect) label(p, 8, cable ? 194 : 214, effect_names[settings.effect], AMBER);
}

static void record_sign(u16 *p)
{
    u32 t = (now_ms() - record_start) / 1000;
    char s[16];
    if ((now_ms() - record_start) % 1000 < 600) sign(p, 34, 8, SY_DOT, RED);
    fmt(s, sizeof s, "%u:%02u", t / 60, t % 60);
    label(p, 52, 6, s, WHITE);
}

/* ---------------------------------------------------------------- the menu */

static const u16 zooms[] = { 100, 150, 200, 300, 400 };
static const char *const zoom_names[] = { "off", "1.5 x", "2 x", "3 x", "4 x" };
static u8 zoom;

static const struct row { const char *name; u8 *value; const char *const *names; u8 count; } rows[] = {
    { "Effect", &settings.effect, effect_names, FX_COUNT },
    { "Strength", &settings.strength, strength_names, STRENGTHS },
    { "Motion", &settings.motion, motion_names, MO_COUNT },
    { "Delay", &settings.delay, delay_names, DELAYS },
    { "Sound", &settings.sound, sound_names, SOUNDS },
    { "Picture", &settings.picture, picture_names, PIC_COUNT },
    { "Zoom", &zoom, zoom_names, COUNT(zooms) },
    { "Reset all", 0, 0, 0 },
};
static u32 chosen;
static bool menu, edit;                                     /* edit: the chosen line is open */

enum { WIDE = 232, TOP = 32, STEP = 23 };

static bool changed(void) { return settings.effect || settings.motion || settings.delay || settings.picture; }                 /* the screen shows something else than the sensor */

static void menu_line(u16 *p, u32 i)
{
    s32 y = TOP + i * STEP, x = WIDE - 10;
    const char *s = rows[i].value ? rows[i].names[*rows[i].value] : "";
    bool here = i == chosen;
    if (here) box(p, 0, y, WIDE, STEP, WHITE);
    if (here && edit) {
        symbol(p, x - 7, y + 6, SY_RIGHT, BLACK);
        x -= 13;
        symbol(p, x - text_width(s, MEDIUM) - 13, y + 6, SY_LEFT, BLACK);
    }
    text(p, 12, y + 1, rows[i].name, MEDIUM, here ? BLACK : AMBER);
    text_right(p, x, y + 1, s, MEDIUM, here ? BLACK : rows[i].value && *rows[i].value ? WHITE : ORANGE);
}

static void draw_menu(u16 *p)
{
    u32 i;
    if (edit) {                                             /* only this line: the picture shows what the change does */
        menu_line(p, chosen);
        return;
    }
    shade(p, 0, 0, WIDE, H, 2);
    text(p, 12, 6, "Effects", MEDIUM, WHITE);
    for (i = 0; i < COUNT(rows); i++) menu_line(p, i);
    text(p, 12, 220, rows[chosen].value ? "OK: change      POWER: close" : "OK: reset      POWER: close", SMALL, ORANGE);
}

static void hear(void)                                      /* the microphone is on only if it changes the picture */
{
    static const u8 gain[SOUNDS] = { 15, 6, 15, 26 };
    if (settings.sound) { microphone_gain(gain[settings.sound]); if (!recording) listen_start(0); }
    else if (!recording) listen_stop();
}

static void change(const struct row *r, u32 k)
{
    u32 v = moved(k, *r->value, r->count);
    if (v == *r->value) return;
    if (r->value != &zoom && r->value != &settings.sound) effects_end();            /* the memory of the old one is free before the new one asks for its own */
    *r->value = v;
    if (r->value == &zoom) camera_zoom(zooms[zoom]);
    if (r->value == &settings.sound) hear();
}

static void reset(void)
{
    u32 i;
    for (i = 0; i < COUNT(rows); i++) if (rows[i].value) *rows[i].value = 0;
    settings.strength = 1;
    camera_zoom(100);
    hear();
    effects_end();
}

static void menu_key(u32 k)
{
    if (edit) {
        change(rows + chosen, k);
        if (k == (KEY_CLICK | KEY_OK) || k == (KEY_CLICK | KEY_POWER)) edit = false;
        return;
    }
    chosen = moved(k, chosen, COUNT(rows));
    if (k == (KEY_CLICK | KEY_POWER)) { menu = false; settings_save(); }
    if (k == (KEY_CLICK | KEY_OK)) { if (rows[chosen].value) edit = true; else reset(); }
}

/* ---------------------------------------------------------------- photos */

static u32 width(void) { return cable ? sent.w == 1280 ? 1280 : 960 : (film ? settings.video_size == VIDEO_16_9 : settings.photo_size == PHOTO_16_9) ? 1280 : 960; }

static void size_now(u32 *w, u32 *h)                        /* what the next photo or film really has: the dots of the sensor or, with zoom, of the part that is seen, or those of the screen */
{
    *w = changed() ? W : width() * 100 / zooms[zoom] & ~15u;
    *h = changed() ? H : CAMERA_LINES * 100 / zooms[zoom] & ~1u;
    if (!film || *w <= 640 || (!zoom && settings.video_size != VIDEO_SMALL)) return;
    *w = 640;                                               /* made smaller */
    *h = width() == 1280 ? 360 : 480;
}

static int photo_of_screen(const u16 *p, char *path)
{
    u8 *yuv = mem_alloc(W * H * 3 / 2);
    int r;
    if (!yuv) return E_NO_MEMORY;
    picture_from_rgb(yuv, p, W, H);
    r = photo_save(yuv, W, H, path);
    mem_free(yuv);
    return r;
}

static int photo_of_sensor(char *path)
{
    u32 w = width(), h = CAMERA_LINES, pw, ph;
    u8 *big = mem_alloc(w * h * 3 / 2);
    int r;
    if (!big) return E_NO_MEMORY;
    if ((r = camera_large(big)) >= 0 && !camera_large_ready(1000)) panic("photo: the image sensor has stopped");
    if (r >= 0 && zoom) {                                   /* only what the screen shows, and not made larger than it is */
        size_now(&pw, &ph);
        u8 *part = mem_alloc(pw * JPEG_LINES(ph) * 3 / 2);
        struct scale_job j = { big, LAYOUT_420, w, h, (w - pw) / 2 & ~1u, (h - ph) / 2 & ~1u, pw, ph, part, LAYOUT_420, pw, ph, pw };
        r = part ? picture_scale(&j) : E_NO_MEMORY;
        if (r >= 0) r = photo_save(part, pw, ph, path);
        mem_free(part);
    } else if (r >= 0) r = photo_save(big, w, h, path);
    mem_free(big);
    return r;
}

static const char *what_went_wrong(int r)
{
    return r == E_NOT_THERE ? "No memory card" : r == E_FULL ? "The card is full" : r == E_NO_MEMORY ? "Not enough memory" : r == E_BUSY ? "The card is read-only" : "The card does not work";
}

static void photo(const u16 *p)
{
    char path[MEDIA_PATH], s[40];
    int r = changed() ? photo_of_screen(p, path) : photo_of_sensor(path);
    if (r < 0) { say(what_went_wrong(r)); return; }
    fmt(s, sizeof s, path[0] == 'C' ? "%s" : "%s  in the camera", strlen(path) > 12 ? path + strlen(path) - 12 : path);
    say(s);
}

/* ---------------------------------------------------------------- films */

static void record(void)
{
    struct film_plan f = { .screen = changed(), .sound = settings.video_sound, .minutes = settings.loop_minutes };
    int r;
    f.w = f.screen ? W : width();
    f.h = f.screen ? H : CAMERA_LINES;
    size_now(&f.to_w, &f.to_h);
    f.zoom = zooms[zoom];
    audio_signal(SIGNAL_START);
    sleep_ms(250);                                          /* not into the film */
    if ((r = film_start(&f)) < 0) { say(what_went_wrong(r)); return; }
    recording = true;
    record_start = now_ms();
    besides = 0;                                            /* no key sounds and no alarm clock in the film */
}

static void (*helper)(u32 event);                           /* what besides was before */

static void stop(void)
{
    struct film_state f;
    char s[40];
    int r = film_stop();
    film_get_state(&f);
    recording = false;
    besides = helper;
    hear();
    audio_signal(SIGNAL_STOP);
    if (r < 0) say(what_went_wrong(r));
    else { fmt(s, sizeof s, "Saved, %u:%02u, %u MB", f.ms / 60000, f.ms / 1000 % 60, f.kb >> 10); say(s); }
    log_line("film: %u ms, %u KB, %u pictures lost, result %d", f.ms, f.kb, f.lost, r);
}

/* ---------------------------------------------------------------- webcam */

static void send_stop(void) { if (sent.on) film_stop(); sent.on = false; }

static bool send(const u16 *p)                              /* false = the computer wants the other shape, the sensor has to be started again for it */
{
    struct film_plan f = { .cable = true, .screen = changed(), .zoom = zooms[zoom] };
    struct film_state now;
    bool wanted = webcam_wanted(&f.to_w, &f.to_h);
    u32 was = width();
    if (sent.on) film_get_state(&now);
    if (sent.on && (!wanted || now.error || sent.screen != f.screen || sent.zoom != f.zoom || sent.w != f.to_w)) send_stop();
    if (!wanted) return true;
    f.w = f.screen ? W : was;
    f.h = f.screen ? H : CAMERA_LINES;
    sent.screen = f.screen;
    sent.zoom = f.zoom;
    sent.w = f.to_w;
    if (width() != was) return false;
    if (!sent.on) sent.on = film_start(&f) >= 0;
    if (sent.on) film_screen(p);
    return true;
}

/* ---------------------------------------------------------------- the program */

static u32 left;                                            /* photos that are still to be taken */
static u32 due;                                             /* when the next one is taken */
static bool again;                                          /* the sensor has to be started with another width */

static bool handle(u32 k)                                   /* false = the user leaves */
{
    if (k == (KEY_CLICK | KEY_PROJECTOR)) {
        settings.clean ^= 1;
        say(settings.clean ? "PROJECTOR shows the signs again" : "Signs on");
    } else if (k == (KEY_CLICK | KEY_SHUTTER)) {
        menu = edit = false;
        if (cable) say("No photos while it is a webcam");
        else if (recording) stop();
        else if (film) record();
        else if (left) left = 0;                            /* changed his mind */
        else { left = MAX(settings.series, 1); due = now_ms() + settings.self_timer * 1000; }
    } else if (menu) menu_key(k);
    else if (recording && !changed() && k != (KEY_CLICK | KEY_POWER)) { if (k & KEY_CLICK) say("Effects: not while this film runs"); }              /* it shows the sensor */
    else if (k == (KEY_CLICK | KEY_OK)) menu = true;
    else if (k == (KEY_CLICK | KEY_POWER)) { if (!recording) return false; stop(); }
    else change(rows, k);
    return true;
}

static void self_timer(u16 *p)                              /* the seconds that are left, large */
{
    static u32 before;
    u32 s = (due - now_ms() + 999) / 1000;
    char t[4];
    if (s != before) audio_signal(SIGNAL_KEY);
    before = s;
    fmt(t, sizeof t, "%u", s);
    text_center(p, 162, 82, t, NUMBERS, BLACK);
    text_center(p, 160, 80, t, NUMBERS, WHITE);
}

static void live(void)
{
    u32 seen = now_ms(), k, level, beat;
    u16 *p;
    for (;;) {
        while ((k = key(0))) if (k == GONE || !handle(k)) return;
        if (!(p = camera_picture(100))) {
            if (now_ms() - seen < 3000) continue;
            if (!recording) note("No picture", "The image sensor does not", "send anything.");
            return;
        }
        seen = now_ms();
        if (left || recording || cable) busy();
        if (!light_get() && !recording && !sent.on && !cable) continue;             /* nobody sees it */
        listen(&level, &beat);
        effects(p, seen / 10, level, beat);
        if (recording) {
            struct film_state f;
            film_screen(p);
            film_get_state(&f);
            if (f.error) stop();
        }
        if (cable && !send(p)) { again = true; return; }
        if (left && (s32)(now_ms() - due) >= 0) {
            audio_signal(SIGNAL_SHUTTER);
            photo(p);
            left--;
            due = now_ms() + 150;
            continue;                                       /* the picture is old by now */
        }
        if (!settings.clean && !menu) signs(p);
        if (recording && !settings.clean) record_sign(p);
        if (menu) draw_menu(p);
        if (left && settings.self_timer) self_timer(p);
        if (said[0] && seen - said_at < 2000) label(p, 160 - text_width(said, MEDIUM) / 2, 184, said, WHITE);
        show(p);
    }
}

static void once(void)
{
    int r;
    camera_mains(settings.mains);
    r = camera_start(width());
    again = false;
    if (r < 0) { note("No picture", r == E_NO_MEMORY ? "There is not enough memory." : "The image sensor does not", r == E_NO_MEMORY ? "" : "answer."); return; }
    if (zoom) camera_zoom(zooms[zoom]);
    hear();
    live();
    if (recording) stop();
    send_stop();
    effects_end();
    listen_stop();
    if (last) {                                             /* the pictures of the sensor are gone in a moment, but the home screen wants to show the last one */
        u16 *old = last, *p = picture();
        memcpy(p, old, W * H * 2);
        show(p);
        lcd_wait();
    }
    camera_stop();
}

static void run(void)
{
    helper = besides;
    menu = edit = false;
    said[0] = left = zoom = 0;
    do once(); while (again);
    settings_save();
}

void camera(void) { film = cable = false; run(); }
void video(void) { film = true; cable = false; run(); }

void webcam(void)
{
    if (webcam_start() < 0) { note("USB does not work", "Switch the camera off", "and on again."); return; }
    film = false;
    cable = true;
    memset(&sent, 0, sizeof sent);
    run();
    usb_stop();
}
