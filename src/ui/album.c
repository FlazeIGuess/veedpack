/* VeedPack: the album
 *
 *   LEFT, RIGHT   the one before, the next one        OK    menu        POWER    back
 * Enlarged: LEFT, RIGHT, PROJECTOR (up), SHUTTER (down) move, OK makes it larger, POWER goes back.
 * In the effect show every photo goes through a video feedback loop of its own. */
#include "ui.h"
#include "effects.h"
#include "../services/audio.h"
#include "../services/media.h"
#include "../services/photo.h"
#include "../services/reel.h"

enum { PIECE = 0x10000, WHOLE = 0x300000, SHOW_MS = 5000 }; /* files up to WHOLE stay in memory, so that they can be drawn again quickly */

static struct media_list all;
static struct { u8 *data; u32 bytes, w, h; struct file *file; bool film; struct avi_info info; } now;            /* what is shown; file: read in pieces */

/* ---------------------------------------------------------------- loading and drawing */

static void unload(void)
{
    if (now.file) file_close(now.file);
    mem_free(now.data);
    memset(&now, 0, sizeof now);
}

static int load(const struct media *m)
{
    int r;
    u32 room = m->bytes <= WHOLE && mem_largest() > m->bytes + 0x80000 ? MAX(m->bytes, 32) : PIECE;
    unload();
    now.film = m->kind == MEDIA_FILM;
    if (now.film) room = 0x40000;
    if (!(now.data = mem_alloc(room))) return E_NO_MEMORY;
    if (now.film) {
        if ((r = film_first_picture(m->path, now.data, room, &now.info)) < 0) return r;
        now.bytes = r;
        now.w = now.info.width;
        now.h = now.info.height;
        return 0;
    }
    if ((r = file_open(&now.file, m->path, FILE_READ)) < 0) { now.file = 0; return r; }
    if ((r = file_read(now.file, now.data, room)) < 0) return r;
    now.bytes = r;
    if (now.bytes == m->bytes) { file_close(now.file); now.file = 0; }
    r = jpeg_size(now.data, now.bytes, &now.w, &now.h);
    return r == E_FULL ? E_BAD_DATA : r;                    /* the file ends in the middle of its head */
}

static int more(void *who, void *to, u32 bytes) { return file_read(who, to, bytes); }

static int draw(u16 *p, u32 zoom, u32 x, u32 y)
{
    struct jpeg_source s = { .data = now.data, .bytes = now.bytes };
    struct jpeg_view v = { p, W, W, H, zoom, x, y };
    if (now.file) {                                         /* from the beginning again */
        int r = file_seek(now.file, 0);
        if (r >= 0) r = file_read(now.file, now.data, PIECE);
        if (r < 0) return r;
        s.bytes = r;
        s.more = more;
        s.who = now.file;
    }
    return jpeg_draw(&s, &v);
}

static void play_sign(u16 *p)                               /* a triangle in the middle */
{
    s32 i;
    for (i = 0; i < 28; i++) box(p, 146 + i, 92 + i, 1, 56 - 2 * i, WHITE);
    frame(p, 128, 82, 64, 76, 2, WHITE);
}

static void draw_state(u16 *p, u32 i)
{
    const struct media *m = all.item[i];
    char s[48];
    if (now.w) {                                            /* how many dots it really has */
        fmt(s, sizeof s, "%u x %u", now.w, now.h);
        shade(p, 0, 0, text_width(s, MEDIUM) + 16, 26, 2);
        text(p, 8, 3, s, MEDIUM, WHITE);
    }
    shade(p, 0, 212, W, 28, 2);
    fmt(s, sizeof s, "%u / %u", i + 1, all.count);
    text(p, 8, 216, s, MEDIUM, WHITE);
    if (m->locked) symbol(p, 98, 219, SY_LOCK, AMBER);
    if (now.film) fmt(s, sizeof s, "%u:%02u    %u-%02u-%02u  %u:%02u", now.info.ms / 60000, now.info.ms / 1000 % 60, m->taken.year, m->taken.month, m->taken.day, m->taken.hour, m->taken.minute);
    else fmt(s, sizeof s, "%u-%02u-%02u  %u:%02u", m->taken.year, m->taken.month, m->taken.day, m->taken.hour, m->taken.minute);
    text_right(p, 312, 216, s, MEDIUM, AMBER);
}

/* ---------------------------------------------------------------- enlarged */

static u32 zoomed(void)                                     /* GONE or 0 */
{
    static const u16 steps[] = { 200, 400, 800 };
    u32 s = 0, x = 500, y = 500;
    bool fresh = true;
    for (;;) {
        u32 k = key(20), half = 50000 / steps[s], by = half / 2;                     /* of 1000: half of what can be seen, and a quarter */
        u16 *p;
        if (k == GONE) return GONE;
        if (k == (KEY_CLICK | KEY_POWER)) return 0;
        if (k == (KEY_CLICK | KEY_OK)) { s = (s + 1) % COUNT(steps); fresh = true; }
        if (k & (KEY_PRESS | KEY_REPEAT) && k & (KEY_LEFT | KEY_RIGHT | KEY_PROJECTOR | KEY_SHUTTER)) {
            if (k & KEY_LEFT) x = MAX(x, half + by) - by;
            if (k & KEY_RIGHT) x = MIN(x + by, 1000 - half);
            if (k & KEY_PROJECTOR) y = MAX(y, half + by) - by;
            if (k & KEY_SHUTTER) y = MIN(y + by, 1000 - half);
            fresh = true;
        }
        if (!fresh || !light_get()) continue;
        p = picture();
        draw(p, steps[s], x, y);
        show(p);
        fresh = false;
    }
}

/* ---------------------------------------------------------------- shows */

static u32 slide_show(u32 *i, bool fx)                      /* photos only, from this one on, endless. GONE or 0 */
{
    struct settings kept = settings;
    u16 *still = mem_alloc(W * H * 2);
    u32 k = 0, shown = now_ms() - SHOW_MS, tries = 0;
    bool first = true, pause = false;
    if (!still) return 0;
    for (;;) {
        k = key(fx ? 0 : 20);
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) break;
        busy();
        wake();                                             /* a show is watched, not touched */
        if (k == (KEY_CLICK | KEY_OK)) pause = !pause;
        if ((!pause && now_ms() - shown >= SHOW_MS) || k == (KEY_CLICK | KEY_RIGHT)) {
            if (!first) *i = (*i + 1) % all.count;
            first = false;
            if (all.item[*i]->kind != MEDIA_PHOTO || load(all.item[*i]) < 0 || draw(still, 100, 500, 500) < 0) {
                if (++tries > all.count) break;
                shown = now_ms() - SHOW_MS;
                continue;
            }
            tries = 0;
            shown = now_ms();
            if (fx) {
                effects_end();
                settings.effect = 1 + rnd() % (FX_COUNT - 1);
                settings.motion = 1 + rnd() % (MO_COUNT - 1);           /* a photo stands still, so something else has to move */
                settings.strength = 1 + rnd() % 2;
                settings.picture = settings.delay = 0;
            } else { u16 *p = picture(); copy_words(p, still, W * H * 2); show(p); }
        }
        if (fx) {
            u16 *p = picture();
            copy_words(p, still, W * H * 2);
            effects(p, now_ms() / 10, 0, 0);
            show(p);
        }
    }
    effects_end();
    settings = kept;
    mem_free(still);
    return k == GONE ? GONE : 0;
}

/* ---------------------------------------------------------------- the menu */

static bool lost(int r)                                     /* tells what has gone wrong */
{
    if (r >= 0) return false;
    note("It did not work", r == E_BUSY ? "It is protected." : "The card does not work", r == E_BUSY ? "" : "or is read-only.");
    return true;
}

static void delete_all(void)
{
    u32 i = 0, n = 0;
    if (ask("Delete everything?", "All photos and videos that", "are not protected.", "Delete") != 1) return;
    while (i < all.count) {
        u16 *p = picture();
        char s[24];
        if (all.item[i]->locked || file_remove(all.item[i]->path) < 0) i++; else { media_drop(&all, i); n++; }
        busy();
        if (n % 8) continue;
        fmt(s, sizeof s, "%u deleted", n);
        text(p, 14, 14, "One moment", LARGE, WHITE);
        text(p, 14, 58, s, MEDIUM, AMBER);
        show(p);
    }
}

static u32 menu(u32 *i)                                     /* GONE or 0 */
{
    struct media *m = all.item[*i];
    const struct line l[] = {
        { now.film ? "Play" : "Enlarge", 0 }, { "Slide show", "All photos, one after the other." }, { "Effect show", "Every photo in a feedback loop." },
        { m->locked ? "Unprotect" : "Protect", "Protected ones cannot be deleted." }, { "Delete", 0 }, { "Delete all", "Except protected ones." },
    };
    u32 place = 0, c = list(now.film ? "Video" : "Photo", l, COUNT(l), &place);
    int r;
    switch (c) {
    case GONE: return GONE;
    case 0: if (now.film) { unload(); play_film(m->path); return leave ? GONE : 0; } return zoomed();
    case 1: case 2: return slide_show(i, c == 2);
    case 3: if (!lost(r = file_protect(m->path, !m->locked))) m->locked = !m->locked; break;
    case 4:
        if (m->locked) { note("It is protected", "Choose Unprotect first.", ""); break; }
        if (ask(now.film ? "Delete this video?" : "Delete this photo?", m->path + 3, "", "Delete") != 1) break;
        unload();
        if (!lost(file_remove(m->path))) media_drop(&all, *i);
        break;
    case 5: unload(); delete_all(); break;
    }
    return leave ? GONE : 0;
}

/* ---------------------------------------------------------------- the program */

static void browse(void)
{
    u32 i = all.count - 1, touched = now_ms(), shown = GONE; /* the newest one first */
    bool state = false;
    int r = 0;
    for (;;) {
        u32 k = page_key(20), was = i;
        bool want = now_ms() - touched < 3000;
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
        if (k) touched = now_ms();
        if (k == (KEY_CLICK | KEY_OK)) {
            if (menu(&i) == GONE) return;
            if (!all.count) return;
            i = MIN(i, all.count - 1);
            shown = GONE;
            touched = now_ms();
        }
        i = moved(k, i, all.count);
        if (!light_get() || (i == shown && i == was && want == state)) continue;
        if (i != shown || !now.data) r = load(all.item[i]);
        p = picture();
        if (r >= 0) r = draw(p, 100, 500, 500);
        if (r < 0 && r != E_BAD_DATA) text_center(p, 160, 100, "The card does not work", MEDIUM, AMBER);
        else if (r < 0) text_center(p, 160, 100, "This file cannot be shown", MEDIUM, AMBER);
        if (now.film && r >= 0) play_sign(p);
        if (want) draw_state(p, i);
        show(p);
        shown = i;
        state = want;
    }
}

void album(void)
{
    int r = media_find(&all, MEDIA_PHOTO | MEDIA_FILM);
    if (r < 0) note("Album", "The files cannot be read.", "Is the card damaged?");
    else if (!r) note("Album", "Photos and videos that you", "take appear here.");
    else browse();
    unload();
    media_forget(&all);
    if (drive_ready(DRIVE_CARD)) drive_sync(DRIVE_CARD);    /* something may have been deleted or protected */
    if (drive_ready(DRIVE_STORE)) drive_sync(DRIVE_STORE);
}
