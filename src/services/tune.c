/* VeedPack: playing music. A thread turns the file into samples and keeps about a second of them ready */
#include "tune.h"
#include "audio.h"
#include "listen.h"
#include "mp3.h"

enum { INPUT = 16384, RING = 65536 };                       /* bytes of the file, samples */

static struct {
    struct file *file;
    struct tune t;
    struct mp3 *mp3;                                        /* 0 = WAV */
    u8 *input;
    s16 *pcm, *data;                                        /* one frame; the ring */
    u32 from, bytes;                                        /* sound in the file */
    u32 rate, channels, bits;
    volatile u32 in, out, given;
    volatile u32 wish;                                      /* where to jump, in ms */
    volatile bool jump, quit, paused, at_end;
    u32 base;                                               /* ms at the beginning of the samples that are counted in `out` */
    struct sem ended;
} now;
static bool running;

/* ---------------------------------------------------------------- what the file says about itself */

static u32 big(const u8 *p, u32 bits) { return p[0] << 3 * bits | p[1] << 2 * bits | p[2] << bits | p[3]; }

static void word(char *to, const u8 *p, u32 bytes)          /* text of a tag -> UTF-8. The first byte tells how it is written */
{
    char *end = to + sizeof now.t.title - 4;
    u32 kind = p[0], i, swap = kind == 2;
    p++; bytes--;
    if (kind == 1 && bytes >= 2) { swap = p[0] == 0xFE; p += 2; bytes -= 2; }
    for (i = 0; to < end; i += kind == 1 || kind == 2 ? 2 : 1) {
        u32 c;
        if (kind == 1 || kind == 2) { if (i + 2 > bytes) break; c = p[i + !swap] << 8 | p[i + swap]; }
        else { if (i >= bytes) break; c = p[i]; }
        if (!c) break;
        if (c < 0x80 || kind == 3) *to++ = c;
        else if (c < 0x800) { *to++ = 0xC0 | c >> 6; *to++ = 0x80 | (c & 63); }
        else { *to++ = 0xE0 | c >> 12; *to++ = 0x80 | (c >> 6 & 63); *to++ = 0x80 | (c & 63); }
    }
    *to = 0;
}

static u32 tags(void)                                       /* ID3v2 in front of the music: title and artist; returns its length */
{
    u8 *b = now.input;
    u32 all, i, n;
    if (file_read(now.file, b, INPUT) < 128 || memcmp(b, "ID3", 3)) return 0;
    all = 10 + big(b + 6, 7);
    for (i = 10; b[3] >= 3 && i + 11 < MIN(all, INPUT) && b[i]; i += 10 + n) {
        n = big(b + i + 4, b[3] == 4 ? 7 : 8);
        if (n > INPUT || i + 10 + n > INPUT) break;
        if (n > 1 && !memcmp(b + i, "TIT2", 4)) word(now.t.title, b + i + 10, n);
        if (n > 1 && !memcmp(b + i, "TPE1", 4)) word(now.t.artist, b + i + 10, n);
    }
    return all;
}

static void name_as_title(const char *path)
{
    const char *s = path;
    u32 n;
    for (; *path; path++) if (*path == '/') s = path + 1;
    n = strlen(s);
    n = MIN(n > 4 && s[n - 4] == '.' ? n - 4 : n, sizeof now.t.title - 1);
    memcpy(now.t.title, s, n);
    now.t.title[n] = 0;
}

static u32 get32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }

static int look_wav(void)                                   /* E_BAD_DATA = this is something else */
{
    u8 b[44];
    u32 at = 12, n;
    if (file_seek(now.file, 0) < 0 || file_read(now.file, b, 12) != 12 || memcmp(b, "RIFF", 4) || memcmp(b + 8, "WAVE", 4)) return E_BAD_DATA;
    for (;; at += 8 + n + (n & 1)) {
        if (file_seek(now.file, at) < 0 || file_read(now.file, b, 8) != 8) return E_BAD_DATA;
        n = get32(b + 4);
        if (!memcmp(b, "data", 4)) break;
        if (n >= file_size(now.file)) return E_BAD_DATA;
        if (memcmp(b, "fmt ", 4)) continue;
        if (n < 16 || file_read(now.file, b, 16) != 16 || b[0] != 1) return E_BAD_DATA;               /* only PCM */
        now.channels = b[2];
        now.rate = get32(b + 4);
        now.bits = b[14];
    }
    if (!now.channels || now.channels > 2 || (now.bits != 8 && now.bits != 16) || now.rate < 8000 || now.rate > 48000) return E_BAD_DATA;
    now.from = at + 8;
    now.bytes = MIN(n, file_size(now.file) - now.from);
    now.t.all_ms = (u64)now.bytes * 1000 / (now.rate * now.channels * now.bits / 8);
    return 0;
}

static int look_mp3(void)
{
    struct mp3_info i;
    u32 skip, at, got, used = 0;
    int r;
    if (file_seek(now.file, 0) < 0) return E_HARDWARE;
    at = tags();
    if (file_seek(now.file, at) < 0 || (r = file_read(now.file, now.input, INPUT)) < 0) return E_HARDWARE;
    if (!(now.mp3 = mp3_new())) return E_NO_MEMORY;
    got = r;
    now.t.all_ms = mp3_length(now.input, got, file_size(now.file) - at, &skip);
    for (i.samples = 0; !i.samples; used += r) if (!(r = mp3_decode(now.mp3, now.input + used, got - used, now.pcm, &i))) return E_BAD_DATA;
    now.rate = i.rate;
    now.from = at + MIN(skip, got);
    now.bytes = file_size(now.file) - now.from;
    mp3_reset(now.mp3);
    return 0;
}

/* ---------------------------------------------------------------- the clock */

static void fill(s16 *to)
{
    u32 n = now.paused ? 0 : MIN(now.in - now.out, SOUND_PIECE), i;
    for (i = 0; i < n; i++) to[i] = now.data[(now.out + i) % RING];
    for (; i < SOUND_PIECE; i++) to[i] = 0;
    now.out += n;
    now.given += SOUND_PIECE;
    listen_feed(to);
}

static u32 heard_ms(void)
{
    u32 state = irq_off(), out = now.out, waiting = now.given - audio_played();
    irq_restore(state);
    return now.base + (u32)((u64)(out > waiting ? out - waiting : 0) * 1000 / now.rate);
}

/* ---------------------------------------------------------------- from the file to the ring */

static bool wait_for_room(u32 n)
{
    while (now.in - now.out > RING - n) { if (now.quit || now.jump) return false; sleep_ms(20); }
    return true;
}

static void put(const s16 *s, u32 n, u32 channels)
{
    u32 i;
    if (!wait_for_room(n)) return;
    if (channels == 2) for (i = 0; i < n; i++) now.data[(now.in + i) % RING] = (s[2 * i] + s[2 * i + 1]) >> 1;
    else for (i = 0; i < n; i++) now.data[(now.in + i) % RING] = s[i];
    now.in += n;
}

static u32 use(u32 bytes)                                   /* turns the beginning of the input into sound; how much of it has been used up */
{
    u32 done = 0, n, i;
    struct mp3_info f;
    if (now.mp3) {
        while (!now.quit && !now.jump && (n = mp3_decode(now.mp3, now.input + done, bytes - done, now.pcm, &f))) {
            done += n;
            if (f.samples && f.rate == now.rate) put(now.pcm, f.samples, f.channels);
        }
        return done;
    }
    n = MIN(bytes / (now.channels * now.bits / 8), MP3_SAMPLES);
    for (i = 0; i < n * now.channels; i++) now.pcm[i] = now.bits == 8 ? (now.input[i] - 128) * 256 : (s16)(now.input[2 * i] | now.input[2 * i + 1] << 8);
    put(now.pcm, n, now.channels);
    return n * now.channels * now.bits / 8;
}

static void jump_there(void)
{
    u32 ms = now.wish, frame = now.mp3 ? 1 : now.channels * now.bits / 8, at = now.t.all_ms ? (u64)now.bytes * MIN(ms, now.t.all_ms) / now.t.all_ms : 0, state;
    file_seek(now.file, now.from + at / frame * frame);
    if (now.mp3) mp3_reset(now.mp3);
    state = irq_off();
    now.in = now.out = 0;
    now.given = audio_played();
    now.base = now.t.all_ms ? MIN(ms, now.t.all_ms) : 0;
    irq_restore(state);
    now.at_end = false;
    now.jump = false;
}

static void player(void *none)
{
    u32 have = 0, done;
    int r;
    (void)none;
    while (!now.quit) {
        if (now.jump) { jump_there(); have = 0; }
        r = file_read(now.file, now.input + have, INPUT - have);
        have += MAX(r, 0);
        done = use(have);
        if (now.jump) continue;
        have -= done;
        memmove(now.input, now.input + done, have);
        if (r > 0 || (done && have)) continue;
        while (!now.quit && !now.jump) { if (now.in == now.out) now.at_end = true; sleep_ms(20); }
    }
    sem_post(&now.ended);
}

/* ---------------------------------------------------------------- for the program */

static void free_all(void)
{
    if (now.mp3) mp3_free(now.mp3);
    mem_free(now.input);
    mem_free(now.pcm);
    mem_free(now.data);
    if (now.file) file_close(now.file);
}

static int open_all(const char *path)
{
    int r;
    if ((r = file_open(&now.file, path, FILE_READ)) < 0) { now.file = 0; return r; }
    if (!(now.input = mem_alloc(INPUT)) || !(now.pcm = mem_alloc(MP3_SAMPLES * 4)) || !(now.data = mem_alloc(RING * 2))) return E_NO_MEMORY;
    if ((r = look_wav()) == E_BAD_DATA) r = look_mp3();
    if (r < 0) return r;
    if (!now.t.title[0]) name_as_title(path);
    return file_seek(now.file, now.from) < 0 ? E_HARDWARE : 0;
}

int tune_start(const char *path)
{
    int r;
    tune_stop();
    memset(&now, 0, sizeof now);
    if ((r = open_all(path)) >= 0 && !thread_start("music", player, 0, PRIO_FILES, 6144)) r = E_NO_MEMORY;
    if (r < 0) { free_all(); return r; }
    running = true;
    sleep_ms(100);                                          /* something is ready when the speaker asks */
    audio_stream(now.rate, fill);
    return 0;
}

void tune_stop(void)
{
    if (!running) return;
    now.quit = true;
    audio_stream(0, 0);
    sem_wait(&now.ended, FOREVER);
    free_all();
    running = false;
}

void tune_pause(bool on) { now.paused = on; }

void tune_jump(u32 ms)
{
    if (!running) return;
    now.wish = ms;
    now.jump = true;
}

bool tune_get(struct tune *t)
{
    if (!running) return false;
    *t = now.t;
    t->ms = now.jump ? now.wish : heard_ms();
    t->playing = !now.paused;
    t->ended = now.at_end;
    return true;
}
