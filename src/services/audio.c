/* VeedPack: everything that can be heard */
#include "audio.h"

#define RATE 16000                                          /* when there is only a signal */

struct note { u16 hz, ms; };                                /* hz 0 = pause */
#define NOISE 1
static const struct note key[] = { { 1500, 9 } }, shutter[] = { { NOISE, 22 }, { 0, 45 }, { NOISE, 34 } }, start[] = { { 660, 80 }, { 990, 120 } }, stop[] = { { 990, 80 }, { 660, 120 } },
    done[] = { { 1100, 140 }, { 0, 50 }, { 1100, 140 }, { 0, 50 }, { 1470, 320 } }, alarm[] = { { 740, 130 }, { 990, 130 }, { 1110, 130 }, { 1480, 260 }, { 0, 650 } };
static const struct { const struct note *notes; u8 count, loud; } signals[SIGNALS] = {      /* loud: 0 ... 255 */
    [SIGNAL_KEY] = { key, 1, 70 }, [SIGNAL_SHUTTER] = { shutter, COUNT(shutter), 150 }, [SIGNAL_START] = { start, COUNT(start), 130 },
    [SIGNAL_STOP] = { stop, COUNT(stop), 130 }, [SIGNAL_DONE] = { done, COUNT(done), 200 }, [SIGNAL_ALARM] = { alarm, COUNT(alarm), 90 },
};

static struct mutex lock;                                   /* starting and stopping */
static bool running;
static u32 rate, volume = 7, quiet_since;
static void (*stream)(s16 *to);
static volatile u32 wanted;                                 /* the signal that shall begin with the next piece, + 1 */
static struct { u32 signal, note, left, all, phase, step, loud, noise; } now;        /* belongs to the sound thread */

static bool next_note(void)
{
    const struct note *n;
    if (!now.signal) return false;
    if (now.note == signals[now.signal].count) {
        if (now.signal != SIGNAL_ALARM) { now.signal = SIGNAL_NONE; return false; }
        now.note = 0;
        now.loud = MIN(now.loud + 25, 255);
    }
    n = signals[now.signal].notes + now.note++;
    now.left = now.all = n->ms * rate / 1000;
    now.step = n->hz > NOISE ? n->hz * (0xFFFFFFFFu / rate) : n->hz;
    now.phase = 0x40000000;                                 /* where the triangle goes through 0 */
    return true;
}

static s32 voice(void)                                      /* the next sample of a note, -16384 ... 16384 */
{
    s32 v;
    if (now.step > NOISE) {
        now.phase += now.step;
        v = (s32)(now.phase >> 16) - 32768;
        return (v < 0 ? -v : v) - 16384;
    }
    if (!now.step) return 0;
    now.noise = now.noise * 1664525 + 1013904223;
    return (s32)now.noise >> 17;
}

static void add_signal(s16 *to)
{
    u32 i;
    for (i = 0; i < SOUND_PIECE; i++) {
        s32 v, fade;
        if (!now.left && !next_note()) return;
        fade = now.left * 256 / now.all;                    /* begins loud, sounds like something that has been hit */
        v = to[i] + ((voice() * fade >> 8) * (s32)now.loud >> 7);
        to[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
        now.left--;
    }
}

static void fill(s16 *to)
{
    u32 w = wanted;
    if (w) {
        wanted = 0;
        now.signal = w - 1;
        now.note = now.left = 0;
        now.loud = signals[now.signal].loud;
        if (!now.noise) now.noise = 1;
    }
    if (stream) stream(to); else memset(to, 0, SOUND_PIECE * 2);
    if (stream || now.signal) quiet_since = now_ms();
    if (now.signal) add_signal(to);
}

static void set_volume(bool ringing) { speaker_volume(ringing ? MAX(volume, 8) : volume); }           /* who sets an alarm wants to hear it */

static int start_speaker(u32 r)
{
    int e;
    static bool ready;
    if (!ready) { sound_init(); ready = true; }
    rate = r;
    quiet_since = now_ms();
    set_volume(wanted == SIGNAL_ALARM + 1);
    e = speaker_start(r, fill);
    running = e >= 0;
    return e;
}

static void stop_speaker(void)
{
    if (running) speaker_stop();
    running = false;
}

void audio_signal(enum audio_signal s)
{
    if (!s && !running) return;
    if (!volume && s != SIGNAL_ALARM) s = SIGNAL_NONE;
    mutex_lock(&lock);
    wanted = s + 1;
    if (running) set_volume(s == SIGNAL_ALARM);
    else if (s) start_speaker(RATE);
    mutex_unlock(&lock);
}

int audio_stream(u32 r, void (*f)(s16 *to))
{
    int e = 0;
    mutex_lock(&lock);
    stop_speaker();
    now.signal = now.left = 0;
    stream = f;
    if (f && (e = start_speaker(r)) < 0) stream = 0;
    mutex_unlock(&lock);
    return e;
}

u32 audio_played(void) { return stream ? speaker_played() : 0; }

void audio_volume(u32 v)
{
    volume = MIN(v, 10);
    if (running) set_volume(now.signal == SIGNAL_ALARM);
}

void audio_rest(void)
{
    if (!running || stream || wanted || now_ms() - quiet_since < 400) return;
    mutex_lock(&lock);
    if (!stream && !wanted) stop_speaker();
    mutex_unlock(&lock);
}
