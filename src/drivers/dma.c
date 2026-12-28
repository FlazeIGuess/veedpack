/* VeedPack: DMA, moves data without the processor. Registers: docs/hardware/system.md, chapter "DMA"
 *
 * There are four channels and few users, so each of them has its own channel (drv.h) and never has to wait for a free one.
 *
 * Endless streams: a channel has one place for a next piece (docs/hardware/sound.md, "Several buffers without a gap"). It goes on with
 * it by itself, or stops, and then a piece that comes later starts it again. */
#include "drv.h"

#define CHANNELS 4
#define CHANNEL(n, o) REG(0xD0300000 + (n) * 0x40 + (o))
enum { CONTROL = 0x00, FROM = 0x04, TO = 0x08, LEFT = 0x0C, WIDTH = 0x10, COLOUR = 0x14, LIMIT = 0x18 };
enum { SAME_TARGET = 1 << 6, SAME_SOURCE = 1 << 7, RESET = 1 << 9, BY_4 = 1 << 16, BY_8 = 2 << 16 };        /* CONTROL; the rest is in drv.h */
#define LINE REG(0xD03001F0)
#define REQUEST REG(0xD03001F4)                             /* 4 bits for each channel */
#define REQUEST_HIGH REG(0xD03001F8)                        /* bit 4 of them, from bit 8 on. Bit 0 is always 1 */
#define FLAGS REG(0xD03001FC)                               /* bit n: channel n is ready, bit 4 + n: broken off; writing 1 clears */
#define FLAGS_OF(n) (0x11u << (n))
#define IRQ_DMA 0x38                                        /* one for all channels */

struct range { u32 at, bytes; };

static struct channel {
    struct sem ready;
    void (*handler)(void);
    u32 kind;
    struct range written[2];                                /* the RAM of the last two pieces, the older one first */
    bool failed;
} channels[CHANNELS];

/* The cache may contain what was in this RAM before. The piece that has ended is one of the last two, because only one can wait. If the
 * other one is still running, forgetting it does no harm: it has its turn again when it ends. */
static void forget(const struct channel *c)
{
    u32 i;
    for (i = 0; i < 2; i++) if (c->written[i].bytes) cache_forget((void *)c->written[i].at, c->written[i].bytes);
}

static void interrupt(void)
{
    u32 n, flags = FLAGS;
    for (n = 0; n < CHANNELS; n++) {
        struct channel *c = &channels[n];
        u32 own = flags & FLAGS_OF(n);
        if (!own) continue;
        c->failed = own >> 4;
        FLAGS = own;                                        /* before the handler: its next piece may end at once */
        if (c->handler) {
            forget(c);
            c->handler();
        } else {
            CHANNEL(n, CONTROL) = RESET;
            sem_post(&c->ready);
        }
    }
}

static void prepare(void)                                   /* the program before this one may have left anything here */
{
    static bool done;
    u32 n;
    if (done) return;
    done = true;
    for (n = 0; n < CHANNELS; n++) {
        CHANNEL(n, CONTROL) = RESET;
        CHANNEL(n, LEFT) = 0;
        CHANNEL(n, WIDTH) = 0;
        CHANNEL(n, COLOUR) = 0;
        CHANNEL(n, LIMIT) = 0;                              /* nobody knows its unit; dma_wait has a limit of its own */
    }
    LINE = 0;
    REQUEST = 0x76543210;
    REQUEST_HIGH = 1;
    FLAGS = 0xFFFFFFFF;
    irq_set(IRQ_DMA, interrupt);
    irq_enable(IRQ_DMA);
}

void dma_stop(u32 n)                                        /* breaks off a copy only for dma_wait, when nothing has moved for a long time. More about it in drv.h */
{
    u32 state = irq_off();
    prepare();
    CHANNEL(n, CONTROL) = RESET;
    FLAGS = FLAGS_OF(n);
    while (sem_wait(&channels[n].ready, 0)) ;
    irq_restore(state);
}

void dma_next(u32 n, u32 to, u32 from, u32 count)
{
    struct channel *c = &channels[n];
    u32 state = irq_off();
    c->written[0] = c->written[1];
    c->written[1].at = to;
    c->written[1].bytes = c->kind & SAME_TARGET ? 0 : count << (c->kind >> 12 & 3);
    cache_flush();
    CHANNEL(n, FROM) = from;
    CHANNEL(n, TO) = to;
    CHANNEL(n, LEFT) = count;                               /* the last one: with it the piece is valid */
    irq_restore(state);
}

static u32 burst(const struct channel *c, u32 to, u32 from, u32 count)         /* several units at once: only where everything is aligned to it */
{
    u32 size = c->kind >> 12 & 3, all = count;
    if (c->handler) return 0;
    if (!(c->kind & SAME_TARGET)) all |= to >> size;
    if (!(c->kind & SAME_SOURCE)) all |= from >> size;
    return all & 3 ? 0 : all & 7 ? BY_4 : BY_8;
}

void dma_start(u32 n, u32 kind, u32 to, u32 from, u32 count, u32 request)
{
    struct channel *c = &channels[n];
    u32 state = irq_off();
    dma_stop(n);
    c->kind = kind;
    c->written[1].bytes = 0;
    dma_next(n, to, from, count);
    REQUEST = (REQUEST & ~(15u << 4 * n)) | (request & 15) << 4 * n;
    REQUEST_HIGH = (REQUEST_HIGH & ~(1u << (8 + n))) | (request >> 4 & 1) << (8 + n);
    CHANNEL(n, CONTROL) = kind | burst(c, to, from, count);
    irq_restore(state);
}

void dma_handler(u32 n, void (*handler)(void)) { channels[n].handler = handler; }

int dma_wait(u32 n, u32 limit_ms)
{
    struct channel *c = &channels[n];
    u32 left = CHANNEL(n, LEFT), before;
    int r = 0;
    while (!r && !sem_wait(&c->ready, limit_ms)) {
        before = left;
        left = CHANNEL(n, LEFT);
        if (left == before) { dma_stop(n); r = E_TIMEOUT; }
    }
    forget(c);
    return r ? r : c->failed ? E_HARDWARE : 0;
}

int dma_copy(void *to, const void *from, u32 bytes)
{
    static struct mutex lock;
    int r;
    mutex_lock(&lock);
    dma_start(DMA_FOR_COPY, DMA_COPY | DMA_WORDS, (u32)to, (u32)from, bytes / 4, 0);
    r = dma_wait(DMA_FOR_COPY, 100);
    mutex_unlock(&lock);
    return r;
}
