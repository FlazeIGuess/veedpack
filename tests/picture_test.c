/* VeedPack: picture.c does here what test_picture.py asks for. It writes function calls into a box, a thread carries them out one after
 * the other. There are two boxes and threads, so a film can be encoded while files are shown. */
#include "../src/drivers/drv.h"

struct call { u32 function, a, b, c, d; s32 result; u32 us; };
struct box { volatile u32 count; struct call call[200]; } boxes[2];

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

/* A file in the RAM that comes in pieces, like from the memory card. fail_at: from this byte on there is only this error */
struct file { const u8 *data; u32 bytes, at, fail_at; s32 error; u32 calls; };

static int more(void *who, void *to, u32 bytes)
{
    struct file *f = who;
    u32 n = MIN(bytes, f->bytes - f->at);
    f->calls++;
    if (f->error && f->at + n >= f->fail_at) return f->error;
    memcpy(to, f->data + f->at, n);
    f->at += n;
    sleep_ms(1);
    return n;
}

int draw_pieces(struct file *f, u8 *buffer, u32 piece, const struct jpeg_view *v)
{
    struct jpeg_source s = { .data = buffer, .more = more, .who = f };
    f->at = f->calls = 0;
    s.bytes = MIN(piece, f->bytes);
    memcpy(buffer, f->data, s.bytes);
    f->at = s.bytes;
    return jpeg_draw(&s, v);
}

struct film { struct jpeg_order order; const u8 *pictures[2]; u32 count, ms, bytes[50]; } film;                    /* order.to: room for all pictures, one after the other */

int make_film(void)                                         /* two pictures in turn, as fast as it goes */
{
    struct jpeg_order o = film.order;
    u32 i, start = now_ms();
    for (i = 0; i < film.count; i++, o.to += o.room) {
        int r;
        o.picture = film.pictures[i & 1];
        if ((r = jpeg_encode(&o)) < 0) return r;
        film.bytes[i] = r;
    }
    film.ms = now_ms() - start;
    return 0;
}

static void *const functions[] = {                          /* so that all of them are part of the program */
    jpeg_encode, jpeg_size, jpeg_draw, picture_scale, picture_from_rgb, draw_pieces, make_film, mem_alloc, mem_free, mem_available, mem_largest, memset, crc32, sleep_ms, now_ms,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    thread_start("second", serve, &boxes[1], PRIO_FILES, 4096);
    serve(&boxes[0]);
}
