/* VeedPack: the camera does here what test_camera.py asks for. It writes function calls into a box, a thread carries them out one after the
 * other. There are two boxes and threads, so somebody can make a film while somebody else looks at the live picture. */
#include "../src/drivers/drv.h"

__attribute__((weak)) void power_analog_on(void)            /* only if there is no power.c */
{
    pin_write(PIN_SENSOR, 1);
    pin_setup(PIN_SENSOR, PIN_OUT);
    reg_change(0xD0000050, 15, 10);
}

struct call { u32 function, a, b, c, d; s32 result; u32 us; };
struct box { volatile u32 count; struct call call[40]; } boxes[2];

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

/* ---------------------------------------------------------------- moments at which test_camera.py looks into the RAM */

#define MOMENT(name) __attribute__((noinline)) void name(const void *p) { __asm__ volatile("@ " #name : : "r"(p)); }
MOMENT(got)                                                 /* a live picture, 0 = none came */
MOMENT(drawn)                                               /* the program has finished drawing in it */
MOMENT(filmed)                                              /* a large picture, 0 = none came */

/* ---------------------------------------------------------------- programs with a camera */

volatile u32 asking;                                        /* somebody is in camera_picture */

static void read(const volatile u32 *p, u32 bytes)          /* the model complains if a unit has written there and the cache does not know it */
{
    u32 i;
    for (i = 0; i < bytes / 4; i += 1021) (void)p[i];
}

static u16 *ask(void)
{
    u16 *p;
    asking = 1;
    p = camera_picture(1000);
    got(p);
    asking = 0;
    if (p) read((u32 *)p, LCD_W * LCD_H * 2);
    return p;
}

void look(u32 count, u32 work_ms, u32 draw)                 /* live picture; draw: writes this number into every fifth dot */
{
    u32 i, k;
    for (k = 0; k < count; k++) {
        u16 *p = ask();
        if (!p) continue;
        if (draw) for (i = k % 5; i < LCD_W * LCD_H; i += 5) p[i] = draw;
        drawn(p);
        if (work_ms) sleep_ms(work_ms);
    }
}

void look_closer(u32 from, u32 to, u32 step)                /* a new zoom for every picture */
{
    for (; from <= to; from += step) {
        camera_zoom(from);
        ask();
    }
}

void film(u8 *first, u8 *second, u32 count, u32 work_ms)    /* two buffers in turn, each picture needs some work */
{
    camera_large(first);
    camera_large(second);
    while (count--) {
        u8 *p = camera_large_ready(1000);
        filmed(p);
        if (!p) return;
        read((u32 *)p, 960 * 1080);
        if (work_ms) sleep_ms(work_ms);
        if (count) camera_large(p);
    }
}

/* ---------------------------------------------------------------- others in the same camera */

static u32 random(void)
{
    static u32 x = 1;
    x = x * 1103515245 + 12345;
    return x >> 16;
}

static void deaf(void *us)                                  /* now and then no interrupts for up to so many us */
{
    for (;;) {
        u32 s = irq_off();
        delay_us(random() % (u32)us);
        irq_restore(s);
        sleep_ms(1 + random() % 30);
    }
}

void others_block(u32 us) { thread_start("deaf", deaf, (void *)us, PRIO_USB, 512); }

void no_interrupts(u32 us)
{
    u32 s = irq_off();
    delay_us(us);
    irq_restore(s);
}

/* ---------------------------------------------------------------- start */

static void *const functions[] = {                          /* so that all of them are part of the program */
    camera_start, camera_stop, camera_picture, camera_zoom, camera_mains, camera_large, camera_large_ready, camera_get_info, look, look_closer, film,
    others_block, no_interrupts, mem_alloc, mem_free, mem_available, mem_largest, sleep_ms, now_ms,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    thread_start("other", serve, &boxes[1], PRIO_FILES, 2048);
    serve(&boxes[0]);
}
