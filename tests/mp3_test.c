/* The MP3 decoder without kernel and files; test_mp3.py gives the data and looks at the samples */
#include "../src/services/mp3.h"

struct order {
    volatile u32 go;
    u32 what, in, bytes, out, offer, piece, calls;          /* offer: the most bytes for one call; piece: so many more whenever the decoder wants more, 0 = at once */
    u32 at, frames, length, skip, state, stack;             /* results */
};
struct line { u32 used, given; struct mp3_info info; };
#define ORDER ((struct order *)0xF0000)
#define LINE ((struct line *)0x180000)                      /* what every call has returned */
#define HEAP 0x140000                                       /* the state of the decoder, the test looks at the 4 KB around it */
#define STACK 0xE0000
#define RAM_END 0x800000                                    /* behind it the model has no memory: reading too far ends the test */
#define PATTERN 0x5A5A5A5A
enum { DECODE = 1, FRESH = 2, RESET = 4, CAREFUL = 8, LENGTH = 16, NO_MEMORY = 32 };       /* CAREFUL: also looks for accesses outside of the buffers */

static u32 heap_bytes, refuse;

void *mem_alloc(u32 bytes)                                  /* there is only one piece, and it is full of rubbish */
{
    u32 *p = (u32 *)HEAP;
    if (heap_bytes || refuse) return 0;
    heap_bytes = (bytes + 31) & ~31;
    while (p < (u32 *)(HEAP + heap_bytes)) *p++ = 0xDEADBEEF;
    return (void *)HEAP;
}

void mem_free(void *p)
{
    if (!p) return;
    if ((u32)p != HEAP || !heap_bytes) REG(0xE0000000) = 0; /* not ours: the model stops here */
    heap_bytes = 0;
}

static struct mp3 *decoder;

static void decode(struct order *o)
{
    bool careful = o->what & CAREFUL;
    s16 *out = (s16 *)o->out;
    u32 have = o->piece ? MIN(o->piece, o->bytes) : MIN(o->offer, o->bytes), i;
    o->at = o->frames = 0;
    for (i = 0; i < o->calls; i++) {
        struct line *l = LINE + i;
        const u8 *from = (const u8 *)o->in + o->at;
        u32 *w = (u32 *)out, k;
        if (careful) {                                      /* what is offered ends where the memory ends */
            memcpy((u8 *)RAM_END - have, from, have);
            from = (u8 *)RAM_END - have;
            for (k = 0; k < MP3_SAMPLES + 16; k++) w[k] = PATTERN;
        }
        l->given = have;
        l->used = mp3_decode(decoder, from, have, out, &l->info);
        if (careful) for (k = l->info.samples * l->info.channels / 2; k < MP3_SAMPLES + 16; k++) if (w[k] != PATTERN) l->used = 0xFFFFFFFF;
        if (l->used > have) { i++; break; }                 /* wrong, the test sees it */
        out += l->info.samples * l->info.channels;
        o->at += l->used;
        have -= l->used;
        if (!o->piece) have = MIN(o->offer, o->bytes - o->at);
        else if (!l->used || !have) have = MIN(MIN(have + o->piece, o->offer), o->bytes - o->at);
        if (!l->used && have == l->given) { i++; break; }   /* everything has been offered */
    }
    o->frames = i;
}

__attribute__((noreturn, used)) void run(void)
{
    struct order *o = ORDER;
    for (;;) {
        u32 *low = (u32 *)(STACK - 8192);
        while (!o->go) REG(0xD000002C) = 0xA005;            /* nothing to do */
        while ((u32)low < (u32)__builtin_frame_address(0) - 256) *low++ = PATTERN;
        refuse = o->what & NO_MEMORY;
        if (o->what & FRESH) { mp3_free(decoder); decoder = mp3_new(); }
        if (o->what & RESET) mp3_reset(decoder);
        o->state = decoder ? heap_bytes : 0;
        if (o->what & DECODE) decode(o);
        if (o->what & LENGTH) o->length = mp3_length((u8 *)o->in, o->bytes, o->offer, &o->skip);
        for (low = (u32 *)(STACK - 8192); *low == PATTERN; ) low++;
        o->stack = STACK - (u32)low;
        o->go = 0;
    }
}

__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0xE0000\n b run\n .ltorg"); }
