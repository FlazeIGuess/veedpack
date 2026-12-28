/* VeedPack: playing films. A thread reads pictures and sound from the card, the sound is the clock */
#include "reel.h"
#include "audio.h"
#include "listen.h"

enum { SLOTS = 5, SLOT_BYTES = 0x38000, RING = 32768, CHUNK = 2048 };
#define END 0xFFFFFFFF
#define NONE 0xFFFFFFFE

static struct {
    struct avi *avi;
    struct avi_info info;
    struct { u8 *data; u32 bytes, ms; } slot[SLOTS];
    struct queue empty, full;
    u32 places[2][SLOTS + 1];
    u32 shown;                                              /* the picture that the program is looking at */
    volatile bool halt, quit;                               /* halt: the thread shall wait, somebody else uses the film */
    struct sem halted, go, ended;
    bool paused;
    u32 base, since;                                        /* the clock: film time at the beginning of the sound or, without sound, at the moment `since` */
} reel;
static struct { s16 *data; volatile u32 in, out, given; } ring;    /* given: all samples that the speaker has got, also silence */

/* ---------------------------------------------------------------- the clock */

static void fill(s16 *to)                                   /* the speaker wants something */
{
    u32 n = reel.paused || reel.halt ? 0 : MIN(ring.in - ring.out, SOUND_PIECE), i;
    for (i = 0; i < n; i++) to[i] = ring.data[(ring.out + i) % RING];
    for (; i < SOUND_PIECE; i++) to[i] = 0;
    ring.out += n;
    ring.given += SOUND_PIECE;
    listen_feed(to);
}

u32 reel_ms(void)
{
    u32 state, out, waiting;
    if (!reel.info.rate) return reel.paused ? reel.base : reel.base + now_ms() - reel.since;
    state = irq_off();
    out = ring.out;
    waiting = ring.given - audio_played();
    irq_restore(state);
    return reel.base + (u32)((u64)(out > waiting ? out - waiting : 0) * 1000 / reel.info.rate);
}

/* ---------------------------------------------------------------- reading */

static bool stopped(void) { return reel.halt || reel.quit; }

static void read_sound(u32 bytes)
{
    static u8 b[CHUNK] ALIGN(4);
    u32 frame = reel.info.channels * reel.info.bits / 8, n, i;
    int r;
    for (; bytes >= frame && !stopped(); bytes -= r) {
        if ((r = avi_take(reel.avi, b, MIN(bytes, CHUNK / frame * frame))) <= 0) return;
        n = r / frame;
        while (ring.in - ring.out > RING - n) { if (stopped()) return; sleep_ms(10); }
        for (i = 0; i < n; i++) {
            s32 l, m;
            if (reel.info.bits == 8) { l = (b[i * frame] - 128) * 256; m = frame > 1 ? (b[i * frame + 1] - 128) * 256 : l; }
            else { const s16 *s = (const s16 *)(b + i * frame); l = s[0]; m = frame > 2 ? s[1] : l; }
            ring.data[(ring.in + i) % RING] = (l + m) >> 1;
        }
        ring.in += n;
    }
}

static bool read_picture(u32 bytes)
{
    u32 i;
    int r;
    while (!queue_get(&reel.empty, &i, 50)) if (stopped()) return false;
    r = bytes ? avi_take(reel.avi, reel.slot[i].data, SLOT_BYTES) : 0;
    reel.slot[i].bytes = MAX(r, 0);
    reel.slot[i].ms = avi_time(reel.avi);
    queue_put(&reel.full, i);
    return r >= 0;
}

static void read_on(void)                                   /* until the end of the film or until somebody wants something else */
{
    for (;;) {
        u32 bytes;
        enum avi_kind k = stopped() ? AVI_END : avi_next(reel.avi, &bytes);
        if (k == AVI_SOUND) read_sound(bytes);
        else if (k == AVI_END || !read_picture(bytes)) break;
    }
    if (!stopped()) queue_put(&reel.full, END);
}

static void reader(void *none)
{
    (void)none;
    while (!reel.quit) {
        read_on();
        while (!stopped()) sleep_ms(20);
        if (reel.quit) break;
        sem_post(&reel.halted);
        sem_wait(&reel.go, FOREVER);
    }
    sem_post(&reel.ended);
}

static void drain(void) { u32 i; while (queue_get(&reel.full, &i, 0)) if (i != END) queue_put(&reel.empty, i); }

/* ---------------------------------------------------------------- for the program */

static bool ours(const char *path) { u32 n = strlen(path); return n > 17 && !memcmp(path + n - 17, "VEED/VEED", 9); }                    /* 100VEED/VEED0001.AVI */

static int open_film(const char *path)
{
    int r;
    if (ours(path)) avi_repair(path);                       /* the power has failed while it was recorded: it gets its index now. Films of others are played as they are */
    r = avi_open(&reel.avi, path, &reel.info);
    if (r != E_BAD_DATA || avi_repair(path) < 0) return r;
    return avi_open(&reel.avi, path, &reel.info);
}

static void free_all(void)
{
    u32 i;
    if (reel.avi) avi_close(reel.avi);
    for (i = 0; i < SLOTS; i++) mem_free(reel.slot[i].data);
    mem_free(ring.data);
}

int reel_open(const char *path, struct avi_info *info)
{
    u32 i;
    int r;
    memset(&reel, 0, sizeof reel);
    memset(&ring, 0, sizeof ring);
    if ((r = open_film(path)) < 0) return r;
    if (reel.info.rate < 8000 || reel.info.rate > 48000 || (reel.info.bits != 8 && reel.info.bits != 16) || !reel.info.channels) reel.info.rate = 0;                 /* silent is better than nothing */
    *info = reel.info;
    queue_init(&reel.empty, reel.places[0], SLOTS);
    queue_init(&reel.full, reel.places[1], SLOTS + 1);
    r = E_NO_MEMORY;
    for (i = 0; i < SLOTS; i++) { if (!(reel.slot[i].data = mem_alloc(SLOT_BYTES))) goto failed; queue_put(&reel.empty, i); }
    if (reel.info.rate && !(ring.data = mem_alloc(RING * 2))) goto failed;
    reel.shown = NONE;
    reel.since = now_ms();
    if (!thread_start("film", reader, 0, PRIO_FILES, 3072)) goto failed;
    if (reel.info.rate) {
        sleep_ms(60);                                       /* something is there when the speaker asks */
        if (audio_stream(reel.info.rate, fill) < 0) { reel.info.rate = 0; reel.since = now_ms(); }
    }
    return 0;
failed:
    free_all();
    return r;
}

void reel_close(void)
{
    reel.quit = true;
    sem_post(&reel.go);
    if (reel.info.rate) audio_stream(0, 0);
    sem_wait(&reel.ended, FOREVER);
    free_all();
}

void reel_pause(bool on)
{
    if (on == reel.paused) return;
    if (!reel.info.rate) { reel.base = reel_ms(); reel.since = now_ms(); }
    reel.paused = on;
}

void reel_jump(u32 ms)
{
    int r;
    reel.halt = true;
    sem_wait(&reel.halted, FOREVER);
    drain();
    r = avi_jump(reel.avi, MIN(ms, reel.info.ms));
    if (reel.info.rate) audio_stream(0, 0);
    ring.in = ring.out = ring.given = 0;
    reel.base = r < 0 ? 0 : r;
    reel.since = now_ms();
    reel.halt = false;
    sem_post(&reel.go);
    if (reel.info.rate) audio_stream(reel.info.rate, fill);
}

enum reel_next reel_next(const u8 **jpeg, u32 *bytes)
{
    u32 i, now = reel_ms();
    while (reel.full.count) {
        i = reel.full.data[reel.full.head];                 /* only look: it stays in the queue until it is due */
        if (i == END) return ring.in - ring.out > SOUND_PIECE ? REEL_WAIT : REEL_END;
        if ((s32)(reel.slot[i].ms - now) > 0) return REEL_WAIT;
        queue_get(&reel.full, &i, 0);
        if (!reel.slot[i].bytes || (reel.full.count > 1 && now - reel.slot[i].ms > 2 * reel.info.us_per_picture / 1000)) { queue_put(&reel.empty, i); continue; }        /* the one before stays, or too late */
        if (reel.shown != NONE) queue_put(&reel.empty, reel.shown);
        reel.shown = i;
        *jpeg = reel.slot[i].data;
        *bytes = reel.slot[i].bytes;
        return REEL_PICTURE;
    }
    return REEL_WAIT;
}

int film_first_picture(const char *path, u8 *to, u32 room, struct avi_info *info)
{
    struct avi *a;
    enum avi_kind k;
    u32 bytes;
    int r = avi_open(&a, path, info);
    if (r == E_BAD_DATA && avi_repair(path) >= 0) r = avi_open(&a, path, info);
    if (r < 0) return r;
    while ((k = avi_next(a, &bytes)) != AVI_END && !(k == AVI_PICTURE && bytes)) ;
    r = k == AVI_PICTURE ? avi_take(a, to, room) : E_BAD_DATA;
    avi_close(a);
    return r;
}
