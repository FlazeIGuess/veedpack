/* VeedPack: watching films
 *
 *   OK            pause              LEFT, RIGHT   10 seconds, held: through the whole film in five seconds
 *   SHUTTER       volume             PROJECTOR     effects of the live picture on or off. Held: lamp
 *   POWER         back */
#include "ui.h"
#include "effects.h"
#include "../services/audio.h"
#include "../services/listen.h"
#include "../services/reel.h"

static u32 volume_until;                                    /* LEFT and RIGHT change the volume as long as it is shown */

bool volume_key(u32 k)                                      /* true = it was for the volume. Also for the music */
{
    if (k == (KEY_CLICK | KEY_SHUTTER)) { volume_until = now_ms() + 2500; return true; }
    if ((s32)(volume_until - now_ms()) <= 0) return false;
    if (!(k & (KEY_LEFT | KEY_RIGHT))) return false;
    if (k & (KEY_PRESS | KEY_REPEAT)) settings.volume = k & KEY_LEFT ? MAX(settings.volume, 1) - 1 : MIN(settings.volume + 1, 10);
    audio_volume(settings.volume);
    volume_until = now_ms() + 2500;
    return true;
}

bool draw_volume(u16 *p)                                    /* true = it is shown */
{
    u32 i;
    if ((s32)(volume_until - now_ms()) <= 0) return false;
    shade(p, 60, 96, 200, 48, 2);
    text(p, 72, 100, "Volume", MEDIUM, WHITE);
    for (i = 0; i < 10; i++) box(p, 72 + i * 18, 126, 14, 10, i < settings.volume ? AMBER : EMBER);
    return true;
}

static void time_text(char *s, u32 size, u32 ms) { fmt(s, size, "%u:%02u", ms / 60000, ms / 1000 % 60); }

static void draw_state(u16 *p, const char *name, u32 ms, u32 all, bool paused)
{
    char s[16];
    shade(p, 0, 0, W, 24, 1);
    shade(p, 0, 208, W, 32, 1);
    text(p, 8, 3, name, MEDIUM, WHITE);
    time_text(s, sizeof s, ms); text(p, 8, 214, s, MEDIUM, WHITE);
    time_text(s, sizeof s, all); text_right(p, 312, 214, s, MEDIUM, WHITE);
    box(p, 60, 222, 200, 4, EMBER);
    box(p, 60, 220, MIN(ms, all) / 16 * 200 / MAX(all / 16, 1), 8, WHITE);
    if (paused) { box(p, 146, 100, 10, 40, WHITE); box(p, 164, 100, 10, 40, WHITE); }
}

static u32 wish(u32 k, u32 now, u32 all)                    /* where a key leads to. Who holds it does not fall out of the film at its end */
{
    bool held = k & KEY_REPEAT;
    u32 step = held ? MAX(all / 50, 1000) : 10000, last = held ? MAX(now, all - MIN(all, 2000)) : all;
    return k & KEY_LEFT ? now - MIN(now, step) : MIN(now + step, last);
}

void play_film(const char *path)
{
    struct avi_info info;
    const u8 *jpeg = 0;
    const char *name = path;
    u32 bytes, touched = now_ms(), k, level, beat, i;
    bool paused = false, fx = false;
    int r = reel_open(path, &info);
    if (r < 0) { note("Not playable", r == E_BAD_DATA ? "This is not a film that" : "The card does not", r == E_BAD_DATA ? "this camera can show." : "deliver it."); return; }
    for (i = 0; path[i]; i++) if (path[i] == '/') name = path + i + 1;
    for (;;) {
        bool fresh, shown = now_ms() - touched < 3000 || paused;
        u16 *p;
        k = key(3);
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) break;
        if (!paused) busy();
        if (k) touched = now_ms();
        if (volume_key(k)) ;
        else if (k == (KEY_CLICK | KEY_OK)) reel_pause(paused = !paused);
        else if (k == (KEY_CLICK | KEY_PROJECTOR)) { fx = !fx; if (!fx) effects_end(); }
        else if (k == (KEY_PRESS | KEY_LEFT) || k == (KEY_PRESS | KEY_RIGHT) || k == (KEY_REPEAT | KEY_LEFT) || k == (KEY_REPEAT | KEY_RIGHT)) reel_jump(wish(k, reel_ms(), info.ms));
        switch (reel_next(&jpeg, &bytes)) {
        case REEL_END: goto out;
        case REEL_PICTURE: fresh = true; break;
        default: fresh = false;
        }
        if (!light_get() || !jpeg || (!fresh && !(k || (paused && (shown || fx))))) continue;
        p = picture();
        {
            struct jpeg_source s = { .data = (u8 *)jpeg, .bytes = bytes };
            struct jpeg_view v = { p, W, W, H, 100, 500, 500 };
            jpeg_draw(&s, &v);
        }
        listen(&level, &beat);
        if (fx) effects(p, now_ms() / 10, settings.sound ? level : 0, settings.sound ? beat : 0);
        if (shown) draw_state(p, name, reel_ms(), info.ms, paused);
        draw_volume(p);
        show(p);
    }
out:
    reel_close();
    effects_end();
    settings_save();
}
