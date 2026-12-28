/* VeedPack: the drivers do here what test_drivers.py asks for. It writes function calls into a box, a thread carries them out one after
 * the other. There are three boxes and threads, so calls of different urgency can run at the same time. */
#include "../src/drivers/drv.h"

struct call { u32 function, a, b, c, d; s32 result; u32 us; };
struct box { volatile u32 count; struct call call[200]; } boxes[3];

static void serve(void *arg)
{
    struct box *b = arg;
    for (;;) {
        u32 i, t;
        while (!b->count) sleep_ms(1);
        for (i = 0; i < b->count; i++) {
            struct call *c = &b->call[i];
            t = now_us();
            c->result = ((s32 (*)(u32, u32, u32, u32))c->function)(c->a, c->b, c->c, c->d);
            c->us = now_us() - t;
        }
        b->count = 0;
    }
}

/* ---------------------------------------------------------------- screen */

u32 play(u16 *first, u16 *second, u32 pictures, u32 pause)  /* shows pictures of one colour, 0x0101 x number, in turn from two buffers. Returns ms */
{
    u32 i, start = now_ms();
    for (i = 1; i <= pictures; i++) {
        u16 *p = i & 1 ? first : second;
        memset(p, i, LCD_W * LCD_H * 2);
        if (pause) sleep_ms(pause);
        lcd_show(p);
    }
    lcd_wait();
    return now_ms() - start;
}

volatile u32 dead_ready;

void show_dead(const u16 *picture)                          /* like panic: nobody else is there any more */
{
    irq_off();
    lcd_show_raw(picture);
    dead_ready = 1;
    for (;;) { watchdog_feed(); delay_us(1000); }
}

/* ---------------------------------------------------------------- flash */

volatile struct { u32 stop, reads, wrong, errors, peeks, busy, peeks_wrong; } watch;

void read_again_and_again(u32 at, const void *right, u32 bytes, u32 pause)          /* until watch.stop */
{
    void *p = mem_alloc(bytes);
    while (!watch.stop) {
        if (flash_read(at, p, bytes)) watch.errors++;
        else if (memcmp(p, right, bytes)) watch.wrong++;
        else watch.reads++;
        if (pause) sleep_ms(pause);
    }
    mem_free(p);
}

#define TIMER(o) REG(0xC0020020 + (o))                      /* timer 1, see docs/hardware/system.md */
static u32 peek_at;
static const void *peek_right;

static void peek(void)
{
    u32 words[8];
    int r;
    TIMER(0) = 0xE061;
    r = flash_peek(peek_at, words, sizeof words);
    if (r == E_BUSY) watch.busy++;
    else if (r || memcmp(words, peek_right, sizeof words)) watch.peeks_wrong++;
    else watch.peeks++;
}

void peek_start(u32 at, const void *right)                  /* an interrupt every 250 us looks into the window */
{
    peek_at = at;
    peek_right = right;
    irq_set(0x31, peek);
    TIMER(8) = 0x10000 - 141;
    irq_enable(0x31);
    TIMER(0) = 0x6061;
}

void peek_stop(void) { irq_disable(0x31); TIMER(0) = 0; }

/* ---------------------------------------------------------------- pins */

static u32 other_value, other_wrong, other_count;

static u32 output(u32 pin) { return REG(0xC0000004 + (pin >> 4) * 0x20) >> (pin & 15) & 1; }

static void other_change(void)
{
    TIMER(0) = 0xE061;
    if (output(0x2D) != other_value) other_wrong++;
    pin_write(0x2D, other_value = !other_value);
    other_count++;
}

u32 pins_together(u32 changes)                              /* a thread and an interrupt change neighbours in the same register. Returns how often a value got lost */
{
    u32 i, wrong = 0;
    pin_write(0x2D, other_value = 0);
    irq_set(0x31, other_change);
    TIMER(8) = 0x10000 - 57;                                /* every 100 us */
    irq_enable(0x31);
    TIMER(0) = 0x6061;
    for (i = 0; i < changes; i++) {
        pin_write(0x2E, i & 1);
        if (output(0x2E) != (i & 1)) wrong++;
    }
    irq_disable(0x31);
    TIMER(0) = 0;
    return wrong + other_wrong + (other_count < 100 ? 1000000 : 0);
}

/* ---------------------------------------------------------------- DMA */

void dma_order(const u32 *o) { dma_start(o[0], o[1], o[2], o[3], o[4], o[5]); }      /* a call has only four numbers */

struct stream { u32 to, from, count, pieces, kind, request, ahead, written, ended, sum; } stream;                   /* the pieces lie one behind the other in RAM */

static void stream_piece(void)
{
    struct stream *s = &stream;
    u32 i = s->written, bytes = s->count << (s->kind >> 12 & 3), to = s->to + i * bytes, from = s->from + (s->kind & 0x80 ? 0 : i * bytes);
    if (i == s->pieces) return;
    if (i) dma_next(DMA_FOR_SOUND, to, from, s->count);
    else dma_start(DMA_FOR_SOUND, s->kind, to, from, s->count, s->request);
    s->written++;
}

static void stream_ended(void)
{
    struct stream *s = &stream;
    u32 i, bytes = s->count << (s->kind >> 12 & 3);
    for (i = 0; i < bytes; i++) s->sum += ((u8 *)s->to)[s->ended * bytes + i];                                      /* the cache must not show old data */
    if (++s->ended == s->pieces) dma_stop(DMA_FOR_SOUND);
    else stream_piece();
}

void stream_start(const struct stream *order)               /* ahead: one more piece is waiting all the time */
{
    u32 state = irq_off();
    stream = *order;
    dma_handler(DMA_FOR_SOUND, stream_ended);
    stream_piece();
    if (stream.ahead) stream_piece();
    irq_restore(state);
}

void nothing(void) { }                                      /* a handler that has no further piece at the moment */

/* ---------------------------------------------------------------- start */

static void *const functions[] = {                          /* so that all of them are part of the program */
    lcd_init, lcd_show, lcd_wait, lcd_sleep, lcd_show_raw, light_set, light_get, lamp_set, lamp_get, play, show_dead,
    flash_init, flash_read, flash_peek, flash_erase, flash_write, read_again_and_again, peek_start, peek_stop,
    card_present, card_start, card_sectors, card_read, card_write, card_flush,
    dma_copy, dma_order, dma_wait, dma_stop, dma_next, dma_handler, stream_start, nothing, reg_change, reg_wait, pin_setup, pin_write, pin_read, pins_together,
    mem_alloc, mem_free, memset, memcmp, crc32, sleep_ms, now_ms,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    thread_start("urgent", serve, &boxes[1], PRIO_FILES, 4096);
    thread_start("patient", serve, &boxes[2], PRIO_BACKGROUND, 4096);
    serve(&boxes[0]);
}
