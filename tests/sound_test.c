/* VeedPack: speaker and microphone do here what test_sound.py asks for. It writes function calls into a box, the main thread carries them out
 * one after the other. */
#include "../src/drivers/drv.h"

struct call { u32 function, a, b, c, d; s32 result; u32 us; };
struct { volatile u32 count; struct call call[50]; } box;

static void calculate(u32 us) { for (us *= 36; us; us--) __asm__ volatile(""); }           /* two instructions; in the model each of them needs two cycles */

/* ---------------------------------------------------------------- what the driver calls */

struct side { s16 *data; u32 pieces, count, every, us, sleeps; } out, in;                  /* count: pieces so far. Every n-th call takes so many us longer */

/* Comes before the samples are touched: they have to stay what they are until fill or take is over */
static void slow(const struct side *s)
{
    if (!s->every || s->count % s->every) return;
    if (s->sleeps) sleep_ms(s->us / 1000);                  /* this is forbidden, but it must not do any harm */
    else calculate(s->us);
}

void fill(s16 *to)                                          /* delivers the pieces of out.data again and again */
{
    slow(&out);
    memcpy(to, out.data + out.count % out.pieces * SOUND_PIECE, SOUND_PIECE * 2);
    out.count++;
}

void take(const s16 *samples)                               /* collects them in in.data until that is full */
{
    slow(&in);
    if (in.count < in.pieces) memcpy(in.data + in.count * SOUND_PIECE, samples, SOUND_PIECE * 2);
    in.count++;
}

/* ---------------------------------------------------------------- quick starts and stops */

struct quick { u32 rate, count, played; s32 result; };      /* count: out.count or in.count after the stop */

static u32 random(void)
{
    static u32 seed = 1;
    seed = seed * 1664525 + 1013904223;
    return seed >> 8;
}

void quick_speaker(const u32 *rates, u32 kinds, struct quick *q, u32 times)
{
    for (; times--; q++) {
        q->rate = rates[random() % kinds];
        q->result = speaker_start(q->rate, fill);
        if (times & 1) calculate(random() % 60000);         /* every second one is stopped at once */
        speaker_stop();
        q->count = out.count;
        q->played = speaker_played();
        if (times & 2) sleep_ms(random() % 3);
    }
}

void quick_microphone(const u32 *rates, u32 kinds, struct quick *q, u32 times)
{
    for (; times--; q++) {
        q->rate = rates[random() % kinds];
        q->result = microphone_start(q->rate, take);
        if (times & 1) calculate(random() % 90000);
        microphone_stop();
        q->count = in.count;
        sleep_ms(random() % 3);
        q->played = in.count;                               /* nothing may come after the stop */
    }
}

/* ---------------------------------------------------------------- others that need the processor */

static void urgent(void *none) { for (;;) { calculate(6000); sleep_ms(1); } (void)none; }                                   /* just behind the sound */
static void endless(void *none) { for (;;) calculate(1000); (void)none; }
static void deaf(void *none) { for (;;) { u32 s = irq_off(); calculate(300); irq_restore(s); sleep_ms(1); } (void)none; }

void others_calculate(void)
{
    thread_start("urgent", urgent, 0, PRIO_USB, 1024);
    thread_start("endless", endless, 0, PRIO_BACKGROUND, 1024);
}

void others_block(void) { thread_start("deaf", deaf, 0, PRIO_USB, 1024); }

void no_interrupts(u32 us)
{
    u32 s = irq_off();
    calculate(us);
    irq_restore(s);
}

static void soon(void *rate) { sleep_ms(1); microphone_start((u32)rate, take); }

void start_together(u32 rate, u32 us)                       /* two threads are the first ones to use the sound, nearly at the same moment */
{
    thread_start("soon", soon, (void *)rate, PRIO_USB, 1024);
    calculate(us);
    speaker_start(rate, fill);
}

u32 stack_left(u32 letters)                                 /* bytes of a thread's stack that were never used, 0 = there is none. letters: the first two of its name */
{
    struct thread_info t;
    u32 i;
    for (i = 0; thread_get_info(i, &t); i++) if ((u32)((u8)t.name[0] | (u8)t.name[1] << 8) == letters) return t.stack_free;
    return 0;
}

/* ---------------------------------------------------------------- start */

static void *const functions[] = {                          /* so that all of them are part of the program */
    sound_init, speaker_start, speaker_stop, speaker_played, speaker_volume, microphone_start, microphone_stop, microphone_gain,
    quick_speaker, quick_microphone, others_calculate, others_block, no_interrupts, start_together, stack_left, mem_alloc, mem_available, sleep_ms,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    for (;;) {
        u32 i, t;
        while (!box.count) sleep_ms(1);
        for (i = 0; i < box.count; i++) {
            struct call *c = &box.call[i];
            t = now_us();
            c->result = ((s32 (*)(u32, u32, u32, u32))c->function)(c->a, c->b, c->c, c->d);
            c->us = now_us() - t;
        }
        box.count = 0;
    }
}
