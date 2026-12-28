/* VeedPack: music. A list of folders and files, and a page for the one that is playing: the music drives a feedback loop
 *
 *   OK            pause              LEFT, RIGHT   the one before, the next one. Held: moves inside of it
 *   SHUTTER       volume             POWER         back to the list, the music goes on */
#include "ui.h"
#include "../services/listen.h"
#include "../services/settings.h"
#include "../services/storage.h"
#include "../services/tune.h"

#define ROWS 400

struct row { bool folder; char name[]; };
static struct { char path[256]; struct row *row[ROWS]; struct line line[ROWS]; u32 count, place; } here;
static u32 playing = ROWS;                                  /* the row that is being played, ROWS = none in this folder */

/* ---------------------------------------------------------------- the folder */

static bool is_music(const char *s)
{
    u32 n = strlen(s), k;
    if (n < 5 || s[0] == '.' || s[n - 4] != '.') return false;
    k = (s[n - 3] | 32) << 16 | (s[n - 2] | 32) << 8 | (s[n - 1] | 32);
    return k == ('m' << 16 | 'p' << 8 | '3') || k == ('w' << 16 | 'a' << 8 | 'v');
}

static bool behind(const struct row *a, const struct row *b)                         /* folders first, then by name */
{
    const char *s = a->name, *t = b->name;
    if (a->folder != b->folder) return b->folder;
    while (*s && (*s | 32) == (*t | 32)) { s++; t++; }
    return (u8)(*s | 32) > (u8)(*t | 32);
}

static void forget(void) { while (here.count) mem_free(here.row[--here.count]); playing = ROWS; }

static void add(const char *name, bool folder)
{
    struct row *r = here.count < ROWS ? mem_alloc(sizeof *r + strlen(name) + 1) : 0;
    u32 i;
    if (!r) return;
    r->folder = folder;
    memcpy(r->name, name, strlen(name) + 1);
    for (i = here.count++; i && behind(here.row[i - 1], r); i--) here.row[i] = here.row[i - 1];
    here.row[i] = r;
}

static int look(void)
{
    struct entry *e = mem_alloc(sizeof *e);
    struct folder *f;
    u32 i;
    int r = e ? folder_open(&f, here.path) : E_NO_MEMORY;
    forget();
    here.place = 0;
    if (r >= 0) {
        while ((r = folder_next(f, e)) > 0)
            if (e->folder ? e->name[0] != '.' && strcmp(e->name, "System Volume Information") : is_music(e->name)) add(e->name, e->folder);
        folder_close(f);
    }
    mem_free(e);
    for (i = 0; i < here.count; i++) here.line[i] = (struct line){ here.row[i]->name, here.row[i]->folder ? "Folder" : "OK: play    POWER: back" };
    return r;
}

static bool down(const char *name)                          /* into a folder */
{
    u32 n = strlen(here.path);
    if (n + strlen(name) + 2 > sizeof here.path) return false;
    fmt(here.path + n, sizeof here.path - n, "/%s", name);
    return true;
}

static bool up(void)                                        /* false = this was the main folder */
{
    u32 n = strlen(here.path);
    while (n > 2 && here.path[n - 1] != '/') n--;
    if (n <= 2) return false;
    here.path[n - 1] = 0;
    return true;
}

/* ---------------------------------------------------------------- playing */

static bool start(u32 i)
{
    char path[sizeof here.path + 256];
    fmt(path, sizeof path, "%s/%s", here.path, here.row[i]->name);
    playing = ROWS;
    if (tune_start(path) < 0) return false;
    playing = i;
    return true;
}

static bool step(s32 by)                                    /* the next one that can be played; false = there is none */
{
    u32 i = playing, tries;
    for (tries = 0; tries < here.count; tries++) {
        i = (i + by + here.count) % here.count;
        if (!here.row[i]->folder && start(i)) return true;
    }
    return false;
}

static void go_on(void)                                     /* one is over: the next one begins, also while the list is shown. After the last one it is quiet */
{
    struct tune t;
    if (!tune_get(&t)) return;
    if (t.playing) busy();
    if (!t.ended) return;
    if (playing + 1 < here.count) step(1); else { tune_stop(); playing = ROWS; }
}

static void draw(const struct tune *t)
{
    static u32 turn;
    u16 *old = last, *p = picture();
    u32 level, beat, i;
    char s[24];
    listen(&level, &beat);
    turn += 40 + level;
    if (old) feed(p, old, isin(turn * 7) >> 5, 0x10800 + beat * 24, 160, 104);
    if (t->playing) {                                       /* the new light in the loop: a bar that dances */
        s32 h = 4 + level * 150 / 255, x = 160 + (isin(turn * 23) >> 8);
        box(p, x - 60, 104 - h / 2, 120, 3, WHITE);
        box(p, x - 60, 104 + h / 2, 120, 3, beat > 128 ? WHITE : AMBER);
        if (beat > 200) frame(p, 6, 6, W - 12, 196, 4, WHITE);
    }
    box(p, 0, 178, W, 62, BLACK);
    text(p, 14, 180, t->title, MEDIUM, WHITE);
    text(p, 14, 199, t->artist[0] ? t->artist : t->playing ? "" : "Pause", SMALL, AMBER);
    fmt(s, sizeof s, "%u:%02u", t->ms / 60000, t->ms / 1000 % 60);
    text(p, 14, 218, s, SMALL, WHITE);
    if (t->all_ms) {
        fmt(s, sizeof s, "%u:%02u", t->all_ms / 60000, t->all_ms / 1000 % 60);
        text_right(p, 306, 218, s, SMALL, WHITE);
        box(p, 56, 224, 208, 3, EMBER);
        box(p, 56, 222, MIN(t->ms, t->all_ms) / 16 * 208 / MAX(t->all_ms / 16, 1), 7, WHITE);
    }
    for (i = 0; !t->playing && i < 2; i++) box(p, 146 + i * 18, 84, 10, 40, WHITE);
    draw_volume(p);
    show(p);
}

static u32 play_page(void)                                  /* GONE or 0 */
{
    struct tune t;
    bool moved_inside = false;
    for (;;) {
        u32 k = key(5);
        if (k == GONE) return GONE;
        go_on();
        if (!tune_get(&t) || k == (KEY_CLICK | KEY_POWER)) return 0;
        if (volume_key(k)) ;
        else if (k == (KEY_CLICK | KEY_OK)) tune_pause(t.playing);
        else if (k == (KEY_REPEAT | KEY_LEFT)) { tune_jump(t.ms > 3000 ? t.ms - 3000 : 0); moved_inside = true; }
        else if (k == (KEY_REPEAT | KEY_RIGHT)) { tune_jump(t.ms + 3000); moved_inside = true; }
        else if (k == (KEY_CLICK | KEY_LEFT)) { if (t.ms > 4000) tune_jump(0); else if (!step(-1)) return 0; }
        else if (k == (KEY_CLICK | KEY_RIGHT) && !moved_inside) { if (!step(1)) return 0; }
        if (k & (KEY_CLICK | KEY_UP)) moved_inside = false;
        if (light_get()) draw(&t);
    }
}

/* ---------------------------------------------------------------- the list */

static u32 choose(void)                                     /* like list(), but the music goes on meanwhile. The row, here.count = back, GONE */
{
    s32 slide = here.place * 256;
    for (;;) {
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE) return GONE;
        go_on();
        if (k == (KEY_CLICK | KEY_POWER)) return here.count;
        if (k == (KEY_CLICK | KEY_OK)) return here.place;
        here.place = moved(k, here.place, here.count);
        if (!(p = page(500))) continue;
        slide = approach(slide, here.place * 256);
        draw_lines(p, here.line, here.count, here.place, slide, 0, false);
        head(p, "Music", here.place, here.count);
        foot(p, here.line[here.place].hint);
        show(p);
    }
}

void music(void)
{
    if (!with_card()) return;
    fmt(here.path, sizeof here.path, "C:/MUSIC");
    if (look() < 0 || !here.count) { fmt(here.path, sizeof here.path, "C:"); look(); }
    for (;;) {
        u32 i;
        if (!here.count) { note("No music here", "Copy MP3 or WAV files to the", "card, into the folder MUSIC."); i = 0; }
        else i = choose();
        if (i == GONE || leave) break;
        if (i == here.count) { tune_stop(); if (!up()) break; look(); continue; }
        if (here.row[i]->folder) { tune_stop(); if (down(here.row[i]->name)) look(); continue; }
        if (i != playing && !start(i)) { note("Not playable", here.row[i]->name, "is damaged or something else."); continue; }
        if (play_page() == GONE) break;
        if (playing < here.count) here.place = playing;
    }
    tune_stop();
    forget();
    settings_save();
}
