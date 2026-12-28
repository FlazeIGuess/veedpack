/* VeedPack: what the microphone hears or the speaker plays, as two numbers for the effects */
#include "listen.h"

#define FLOOR 90                                            /* quieter than this is the noise of the microphone: no light show in a silent room */

static void (*others)(const s16 *samples);
static bool on;
static struct { s32 low; u32 top, mean, level, beat, pause; } ear;

void listen_feed(const s16 *s)                              /* every 16 ms */
{
    u32 i, all = 0, deep = 0, level;
    s32 low = ear.low;
    for (i = 0; i < SOUND_PIECE; i++) {
        s32 x = s[i];
        low += (x * 256 - low) >> 4;                        /* lets pass what is below about 160 Hz */
        all += x < 0 ? -x : x;
        deep += (low < 0 ? -low : low) >> 8;
    }
    ear.low = low;
    all /= SOUND_PIECE;
    deep /= SOUND_PIECE;
    ear.top = MAX(ear.top - ear.top / 256, MAX(all, FLOOR * 3));                    /* the loudest of the last seconds is 255 */
    level = all > FLOOR ? (all - FLOOR) * 255 / ear.top : 0;
    ear.level = level > ear.level ? level : (ear.level * 7 + level) / 8;            /* up at once, down slowly */
    ear.beat = ear.beat * 7 / 8;
    if (ear.pause) ear.pause--;
    else if (deep > FLOOR && deep * 2 > ear.mean / 16 * 3) { ear.beat = 255; ear.pause = 12; }                       /* clearly louder than the average, at most 5 per second */
    ear.mean += deep - ear.mean / 16;                       /* 16 times the average of the last quarter of a second */
}

static void take(const s16 *s)
{
    if (others) others(s);
    listen_feed(s);
}

int listen_start(void (*also)(const s16 *samples))
{
    int e;
    others = also;
    if (on) return 0;
    memset(&ear, 0, sizeof ear);
    e = microphone_start(LISTEN_RATE, take);
    on = e >= 0;
    return e;
}

void listen_stop(void)
{
    if (on) microphone_stop();
    on = false;
    others = 0;
    ear.level = ear.beat = 0;
}

void listen(u32 *level, u32 *beat) { *level = ear.level; *beat = ear.beat; }
