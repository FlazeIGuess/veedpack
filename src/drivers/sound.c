/* VeedPack: speaker and microphone. Registers, order of the steps and times: docs/hardware/sound.md
 *
 * Both are endless DMA streams of pieces. The DMA always has the next piece before it needs it, so there is never a gap; its interrupt only
 * hands over the piece after that one. A thread calls fill and take.
 *
 * Speaker: three pieces go round: one is being played, one waits in the DMA, one is being filled. So a sample is heard two pieces and one
 * FIFO after fill has written it (33 ms at 16 kHz), and fill may be late by nearly a whole piece. If it is later, silence goes in between.
 * Microphone: one piece is being written, one waits in the DMA, one belongs to take. If take still has it when the next one is complete,
 * that one is lost and its memory is used again.
 *
 * Between two sounds the output stays on and is only muted, because switching it (LEVEL) can perhaps be heard. */
#include "drv.h"

/* ---- registers ---- */
#define SPEAKER(o) (0xC00E0000 + (o))                       /* all samples go through channel A */
enum { A_CONTROL = 0x00, A_DATA = 0x04, A_FIFO = 0x08, B_CONTROL = 0x20, B_FIFO = 0x28, VOLUME = 0x2C };
enum { LEVEL = 15, OUTPUT_OFF = 1 << 4, RISING = 1 << 5, MUTE = 1 << 6, ALWAYS = 1 << 11, ANALOG = 1 << 12, CHANNEL = 1 << 13, FLAG = 1 << 15 };     /* A_CONTROL */
#define MONO (3 << 10)                                      /* B_CONTROL; its bits 12 and 13 are like in A_CONTROL */
#define NOT_READY (1 << 8)                                  /* VOLUME: the analog part is still starting */
#define FIFO 16                                             /* samples: what the DMA has moved is heard so much later */
#define TIMER(o) REG(0xC0020080 + (o))                      /* timer 4 is the clock of the speaker */
enum { RELOAD = 8, STANDS = 0x60, RUNS = 0x2060 };

#define AMPLIFIER(o) (0xC00D0040 + (o))                     /* of the microphone; lies in the block of the converter */
enum { INPUT = 0, GAIN = 4 };
#define RECEIVER(o) (0xC0200010 + (o))
enum { CONTROL = 0, DATA = 4 };
enum { ON = 1, BASIC = 0x4820, EMPTY = 1 << 18, UNKNOWN = 1 << 19 };                /* CONTROL; UNKNOWN has to be 1. Bit 21 stays 0, see sample() */
#define RECEIVER_CLOCK 0xD0000070                           /* bits 9:0 divider */
#define CLOCK_ON (1 << 10)

#define DMA_LEFT(n) REG(0xD030000C + (n) * 0x40)            /* of the running piece. These two are only read here, everything else is done by dma.c */
#define DMA_FLAGS REG(0xD03001FC)                           /* bit n: a piece has ended and the interrupt has not seen it yet; bit 8 + n: the channel runs */

/* ---- state ---- */
#define PIECES 3
#define PATIENCE 1000                                       /* ms, several times the longest sound that can be left */
#define SLOW 12                                             /* the average of the microphone follows within 2^SLOW samples, 256 ms at 16 kHz */

static struct sem work;                                     /* wakes the thread */
static bool ready;                                          /* the output is on */
static u32 volume = 6, gain = 15;                            /* may be set before the first start */
static s16 silence[SOUND_PIECE];

static struct {
    void (*fill)(s16 *to);                                  /* 0 = off */
    u32 rate;
    u32 filled, sent, gone;                                 /* pieces of the ring since the start: written, given to the DMA, played */
    u32 kinds;                                              /* pieces of the DMA, 1 = from the ring, 0 = silence. Bit 0 waits, bit 1 is running, bit 2 came before it */
    s32 last;                                               /* sample, there the way down to 0 begins */
    bool stopping, ending;                                  /* speaker_stop waits; the last piece is in the ring */
    struct sem over;
    s16 ring[PIECES][SOUND_PIECE];
} speaker;

static struct {
    void (*take)(const s16 *samples);                       /* 0 = off */
    u32 *running, *waiting, *spare;                         /* the DMA has the first two */
    bool full;                                              /* spare has not been taken yet */
    u32 skip;                                               /* pieces that nobody gets */
    s32 average;                                            /* offset << SLOW */
} microphone;
static u32 ALIGN(32) heard[PIECES][SOUND_PIECE];            /* one word per sample; whole lines of the cache */

/* For the interrupt: if it was blocked for longer than a whole piece, two ends have made one flag, and the channel stands still. If there is a
 * new flag already, the second end has just come and gets an interrupt of its own */
static u32 pieces_over(u32 channel) { return DMA_FLAGS >> channel & 0x101 ? 1 : 2; }

/* ---------------------------------------------------------------- speaker */

static void hand_over(void)                                 /* one more piece for the DMA; silence if fill is too late */
{
    const s16 *p = silence;
    speaker.kinds <<= 1;
    if (speaker.sent != speaker.filled) {
        p = speaker.ring[speaker.sent++ % PIECES];
        speaker.kinds |= 1;
    }
    dma_next(DMA_FOR_SOUND, SPEAKER(A_DATA), (u32)p, SOUND_PIECE);
}

static void speaker_off(void)                               /* a FIFO full of zeros is left; they are heard before the next sound */
{
    TIMER(0) = STANDS;
    reg_change(SPEAKER(A_CONTROL), 0, MUTE);
    dma_stop(DMA_FOR_SOUND);
    speaker.kinds = 0;
    sem_post(&speaker.over);
}

static void speaker_interrupt(void)
{
    u32 n = pieces_over(DMA_FOR_SOUND);
    while (n--) {
        speaker.gone += speaker.kinds >> 1 & 1;
        if (speaker.ending && speaker.gone == speaker.filled) { speaker_off(); return; }
        hand_over();
    }
    sem_post(&work);
}

static void load(const s16 *piece, u32 rate)                /* the DMA fills the FIFO, then it waits for the timer */
{
    TIMER(RELOAD) = 0x10000 - (system_clock() / 4 + rate / 2) / rate;
    dma_start(DMA_FOR_SOUND, DMA_TO_UNIT | DMA_HALF_WORDS, SPEAKER(A_DATA), (u32)piece, SOUND_PIECE, REQUEST_SOUND);
}

static void begin(void)
{
    reg_change(SPEAKER(A_CONTROL), MUTE, 0);
    load(speaker.ring[0], speaker.rate);
    speaker.sent = speaker.kinds = 1;
    hand_over();
    TIMER(0) = RUNS;
}

/* Down to 0 in a straight line, a jump could be heard as a click. When the DMA is ready with this piece, only its zeros are left in the FIFO */
static void fade(s16 *to, s32 from)
{
    s32 i;
    for (i = SOUND_PIECE - 1; i >= 0; i--) *to++ = from * MAX(i - FIFO, 0) / (SOUND_PIECE - FIFO);
}

static void speak(void)
{
    while (ready && speaker.fill && !speaker.ending && speaker.filled - speaker.gone < PIECES) {
        s16 *to = speaker.ring[speaker.filled % PIECES];
        bool end = speaker.stopping;
        if (end) fade(to, speaker.last);
        else {
            speaker.fill(to);
            if (!volume) memset(to, 0, sizeof silence);     /* nobody knows whether VOLUME = 0 is really silent */
            speaker.last = to[SOUND_PIECE - 1];
        }
        cache_flush();                                      /* the piece has to be complete before the interrupt sees it */
        speaker.filled++;
        speaker.ending = end;
    }
    if (speaker.filled && !speaker.sent) begin();
}

int speaker_start(u32 rate, void (*fill)(s16 *to))
{
    u32 state;
    if (rate < 8000 || rate > 48000) return E_BAD_DATA;
    sound_init();
    state = irq_off();
    if (speaker.fill) { irq_restore(state); return E_BUSY; }
    speaker.fill = fill;
    speaker.rate = rate;
    speaker.filled = speaker.sent = speaker.gone = speaker.kinds = speaker.last = 0;
    speaker.stopping = speaker.ending = false;
    sem_init(&speaker.over, 0);
    irq_restore(state);
    sem_post(&work);
    return 0;
}

void speaker_stop(void)
{
    u32 state;
    if (!speaker.fill) return;
    speaker.stopping = true;
    sem_post(&work);
    if (!sem_wait(&speaker.over, PATIENCE)) {
        log_line("speaker: the sound does not end");
        state = irq_off();
        speaker_off();
        irq_restore(state);
    }
    speaker.fill = 0;
}

/* Silence that had to be put in does not count, so a film stays together with its sound */
u32 speaker_played(void)
{
    u32 state = irq_off(), kinds = speaker.kinds, played = speaker.gone, all = speaker.filled - speaker.ending, over, n;
    do {                                                    /* the next piece may begin between two looks */
        over = DMA_FLAGS >> DMA_FOR_SOUND & 1;
        n = SOUND_PIECE - DMA_LEFT(DMA_FOR_SOUND);
    } while ((DMA_FLAGS >> DMA_FOR_SOUND & 1) != over);
    irq_restore(state);
    if (over) {                                             /* the interrupt has not counted this piece yet */
        played += kinds >> 1 & 1;
        kinds <<= 1;
    }
    played = played * SOUND_PIECE + (kinds >> (n < FIFO ? 2 : 1) & 1 ? n - FIFO : 0);           /* what is heard now may belong to the piece before */
    return MIN(played, all * SOUND_PIECE);
}

/* VOLUME multiplies. Equal ratios sound even, so each step is about a third more than the one before */
void speaker_volume(u32 v)
{
    static const u8 values[] = { 0, 4, 6, 8, 10, 14, 19, 26, 35, 47, 63 };
    volume = MIN(v, COUNT(values) - 1);
    if (ready) REG(SPEAKER(VOLUME)) = values[volume];
}

/* ---------------------------------------------------------------- microphone */

static void microphone_interrupt(void)
{
    u32 n = pieces_over(DMA_FOR_MICROPHONE);
    while (n--) {
        u32 *over = microphone.running;
        microphone.running = microphone.waiting;
        microphone.waiting = over;                          /* take is too slow: this piece is lost */
        if (!microphone.full) {
            microphone.waiting = microphone.spare;
            microphone.spare = over;
            microphone.full = true;
            sem_post(&work);
        }
        dma_next(DMA_FOR_MICROPHONE, (u32)microphone.waiting, RECEIVER(DATA), SOUND_PIECE);
    }
}

/* The receiver has two channels, one in each half of the word. The microphone is on one of them, the other one is always 0, and which one it is
 * changes by chance when the amplifier is switched on. The sum is right in both cases. (With bit 21 of CONTROL two samples share a word, but
 * they come from one channel only: silence every second time) */
static s32 sample(u32 word) { return (s16)(word + (word >> 16)); }

/* Where the average begins. With weights like a triangle a tone disturbs it much less than with a plain mean. Their sum is SOUND_PIECE^2 / 4 */
static s32 first_average(const u32 *words)
{
    s32 i, sum = 0;
    for (i = 0; i < SOUND_PIECE; i++) sum += sample(words[i]) * MIN(i, SOUND_PIECE - i);
    return sum / (SOUND_PIECE * SOUND_PIECE / 4 >> SLOW);
}

static const s16 *without_offset(u32 *words)                /* the samples go to the front of the same memory */
{
    s16 *to = (s16 *)words;
    s32 average = microphone.average, i, v;
    for (i = 0; i < SOUND_PIECE; i++) {
        v = sample(words[i]) - (average >> SLOW);
        average += v;
        to[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
    }
    microphone.average = average;
    return to;
}

static void hear(void)
{
    if (!microphone.full) return;
    if (microphone.skip) {
        microphone.skip--;
        microphone.average = first_average(microphone.spare);
    } else microphone.take(without_offset(microphone.spare));
    microphone.full = false;
}

int microphone_start(u32 rate, void (*take)(const s16 *samples))
{
    u32 state;
    if (rate < 8000 || rate > 16000) return E_BAD_DATA;
    sound_init();
    state = irq_off();
    if (microphone.take) { irq_restore(state); return E_BUSY; }
    microphone.take = take;
    irq_restore(state);
    microphone.running = heard[0];
    microphone.waiting = heard[1];
    microphone.spare = heard[2];
    microphone.full = false;
    microphone.skip = 2;                                    /* the first 20 ms may be wrong, and the average needs one good piece to begin with */
    dma_start(DMA_FOR_MICROPHONE, DMA_FROM_UNIT | DMA_WORDS, (u32)microphone.running, RECEIVER(DATA), SOUND_PIECE, REQUEST_MICROPHONE);
    dma_next(DMA_FOR_MICROPHONE, (u32)microphone.waiting, RECEIVER(DATA), SOUND_PIECE);
    REG(RECEIVER(CONTROL)) = BASIC;
    reg_change(RECEIVER(CONTROL), 0, UNKNOWN);
    reg_change(RECEIVER_CLOCK, 0x3FF | CLOCK_ON, (system_clock() / 64 + rate / 2) / rate - 1);
    reg_change(RECEIVER(CONTROL), 0, EMPTY);
    reg_change(RECEIVER(CONTROL), EMPTY, 0);
    reg_change(RECEIVER(CONTROL), 0, ON);
    reg_change(RECEIVER_CLOCK, 0, CLOCK_ON);                /* the last step: words come from now on, even without ON */
    if (reg_wait(RECEIVER(CONTROL), ON, 0, 100)) return 0;
    microphone_stop();
    return E_HARDWARE;
}

void microphone_stop(void)
{
    u32 i;
    if (!microphone.take) return;
    reg_change(RECEIVER_CLOCK, CLOCK_ON, 0);
    sleep_ms(1);                                            /* the last word may still be on its way */
    reg_change(RECEIVER(CONTROL), 0, EMPTY);
    reg_change(RECEIVER(CONTROL), EMPTY, 0);
    dma_stop(DMA_FOR_MICROPHONE);
    for (i = 0; i < PATIENCE && microphone.full; i++) sleep_ms(1);                  /* take is still at work */
    microphone.take = 0;
}

void microphone_gain(u32 v)
{
    gain = MIN(v, 31);
    reg_change(AMPLIFIER(GAIN), 31, gain);
}

/* ---------------------------------------------------------------- start */

static void run(void *none)
{
    (void)none;
    for (;;) {
        sem_wait(&work, FOREVER);
        speak();
        hear();
    }
}

static void speaker_on(void)
{
    u32 a = REG(SPEAKER(A_CONTROL));
    if ((a & (CHANNEL | ANALOG | RISING | OUTPUT_OFF)) == (CHANNEL | ANALOG)) {      /* another program has left it on: switching it off would pop */
        REG(SPEAKER(A_CONTROL)) = CHANNEL | ANALOG | ALWAYS | MUTE | (a & LEVEL);
        return;
    }
    REG(SPEAKER(A_CONTROL)) = RISING | OUTPUT_OFF;
    REG(SPEAKER(B_CONTROL)) = 0;
    reg_change(SPEAKER(A_CONTROL), 0, FLAG);                /* writing 1 clears it */
    reg_change(SPEAKER(B_CONTROL), 0, FLAG);
    reg_change(SPEAKER(A_CONTROL), FLAG, ANALOG);
    REG(SPEAKER(VOLUME)) = 0;
    reg_change(SPEAKER(A_CONTROL), 0, CHANNEL | ALWAYS);
    reg_change(SPEAKER(A_CONTROL), OUTPUT_OFF, 0);
    reg_change(SPEAKER(B_CONTROL), FLAG, CHANNEL | ANALOG);
}

static void rise(void *none)                                /* the slow part, in a thread that ends with it */
{
    u32 level = REG(SPEAKER(A_CONTROL)) & LEVEL;
    (void)none;
    reg_wait(SPEAKER(VOLUME), NOT_READY, NOT_READY, 100);   /* nobody knows how long it takes; go on in any case */
    REG(SPEAKER(VOLUME)) = 0x10;
    reg_change(SPEAKER(A_FIFO), 0, 1 << 8);
    reg_change(SPEAKER(B_FIFO), 0, 1 << 8);
    reg_change(SPEAKER(A_FIFO), 15 << 4, 8 << 4);
    reg_change(SPEAKER(B_FIFO), 15 << 4, 8 << 4);
    while (level < LEVEL) {                                 /* 1, 3 ... 15: in small steps, else it pops */
        level = (level + 1) | 1;
        reg_change(SPEAKER(A_CONTROL), LEVEL, level);
        sleep_ms(20);
    }
    reg_change(SPEAKER(A_CONTROL), RISING | OUTPUT_OFF, 0);
    reg_change(SPEAKER(A_CONTROL), 0, MUTE);
    REG(SPEAKER(B_CONTROL)) = CHANNEL | ANALOG | MONO;
    load(silence, 48000);                                   /* samples of another program may still be in the FIFO: zeros push them out while it is muted */
    TIMER(0) = RUNS;
    sleep_ms(2);
    TIMER(0) = STANDS;
    dma_stop(DMA_FOR_SOUND);
    ready = true;
    speaker_volume(volume);
    sem_post(&work);
}

static void switch_on(void)
{
    power_analog_on();
    dma_handler(DMA_FOR_SOUND, speaker_interrupt);
    dma_handler(DMA_FOR_MICROPHONE, microphone_interrupt);
    dma_stop(DMA_FOR_SOUND);                                /* another program may have left everything running */
    TIMER(0) = STANDS;
    reg_change(RECEIVER_CLOCK, CLOCK_ON, 0);
    speaker_on();
    reg_change(AMPLIFIER(INPUT), 31, 0);
    reg_change(AMPLIFIER(INPUT), 0, 0x17);
    reg_change(AMPLIFIER(GAIN), 31, 1 << 8 | gain);
    if (!thread_start("sound", run, 0, PRIO_SOUND, 2048) || !thread_start("speaker on", rise, 0, PRIO_SOUND, 512)) panic("no memory for the sound");
}

void sound_init(void)                                       /* the functions that start something call it, too: whoever comes first */
{
    static struct mutex lock;
    static bool done;
    mutex_lock(&lock);
    if (!done) switch_on();
    done = true;
    mutex_unlock(&lock);
}
