/* VeedPack: the program that test_rescue.py starts in the model or in a real camera. JOB tells it what to do. It only reads the memory card
 * and does not touch the flash chip */
#include "../src/drivers/drv.h"

#define JOB (*(volatile u32 *)0x7E8000)                     /* between the loader and its mailbox: no program touches this place */
enum { NOISE = 1, RESCUE = 2, RESTART = 4, CRASH = 8 };

/* ---------------------------------------------------------------- everything that goes on by itself, writes into the RAM or can be heard and seen */

static void fill(s16 *to) { u32 i; for (i = 0; i < SOUND_PIECE; i++) to[i] = (i & 31) * 500 - 7750; }
static volatile u32 taken;
static void take(const s16 *samples) { (void)samples; taken++; }

static void copy(void *none)
{
    u8 *a = mem_alloc(0x80000);
    (void)none;
    for (;;) dma_copy(a, a + 0x40000, 0x40000);
}

static void show(void *none)
{
    u16 *p = mem_alloc(LCD_W * LCD_H * 2);
    (void)none;
    for (;;) lcd_show(p);
}

static void film(void *none)
{
    u8 *p = mem_alloc(960 * CAMERA_LINES * 3 / 2);
    (void)none;
    for (;;) { camera_large(p); camera_large_ready(1000); }
}

static void look(void *none) { for (;;) camera_picture(1000); (void)none; }

static void load(void *none)
{
    u8 *p = mem_alloc(128 * 512);
    (void)none;
    while (!card_read(0, p, 128)) ;
    log_line("the card does not answer any more");
    sleep_ms(FOREVER);
}

enum { W = 640, H = 480, ROOM = 0x20000 };

static void squeeze(void *none)                             /* JPEG unit 0 */
{
    struct jpeg_order o = { .picture = mem_alloc(W * H * 3 / 2), .w = W, .h = H, .quality = 50, .to = mem_alloc(ROOM), .room = ROOM };
    (void)none;
    memset((void *)o.picture, 100, W * H * 3 / 2);
    for (;;) if (jpeg_encode(&o) < 0) panic("encoder");
}

static void draw(void *none)                                /* unit 1 and scaler 0 */
{
    struct jpeg_order o = { .picture = mem_alloc(W * H * 3 / 2), .w = W, .h = H, .quality = 50, .to = mem_alloc(ROOM), .room = ROOM };
    struct jpeg_source s = { .data = o.to };
    struct jpeg_view v = { .to = mem_alloc(LCD_W * LCD_H * 2), .line = LCD_W, .w = LCD_W, .h = LCD_H, .zoom = 100, .x = 500, .y = 500 };
    int n;
    (void)none;
    memset((void *)o.picture, 200, W * H * 3 / 2);
    if ((n = jpeg_encode(&o)) < 0) panic("encoder: %d", n);
    s.bytes = n;
    for (;;) if ((n = jpeg_draw(&s, &v))) panic("decoder: %d", n);
}

static void noise(void)
{
    lcd_init();
    light_set(true);
    lamp_set(true);
    sound_init();
    input_init();
    log_line("camera %d", camera_start(960));
    log_line("card %d", card_start());
    thread_start("look", look, 0, PRIO_CAMERA, 2048);
    sleep_ms(300);                                          /* the speaker is ready */
    log_line("speaker %d", speaker_start(16000, fill));
    log_line("microphone %d", microphone_start(16000, take));
    sleep_ms(150);
    /* Not if the program before has broken off a copy: then the DMA of all units stands still. Our own first copy would heal it, so look before */
    log_line("sound %s", taken ? "comes" : "does not come");
    thread_start("film", film, 0, PRIO_FILES, 2048);
    thread_start("load", load, 0, PRIO_FILES, 2048);
    thread_start("squeeze", squeeze, 0, PRIO_FILES, 4096);
    thread_start("draw", draw, 0, PRIO_FILES, 4096);
    thread_start("show", show, 0, PRIO_MAIN, 2048);
    thread_start("copy", copy, 0, PRIO_BACKGROUND, 2048);
    sleep_ms(50);
}

/* ---------------------------------------------------------------- functions for the mailbox */

u32 sum(u32 a, u32 b, u32 c, u32 d) { return a + 2 * b + 3 * c + 4 * d; }
__attribute__((target("thumb"))) u32 thumb_sum(u32 a, u32 b, u32 c, u32 d) { return a + 2 * b + 3 * c + 5 * d; }

u32 much_stack(u32 seed)                                    /* more than the ROM has */
{
    volatile u8 room[20000];
    u32 i, n = 0;
    for (i = 0; i < sizeof room; i += 16) room[i] = i * seed;                       /* not all of it: without the cache everything takes long */
    for (i = 0; i < sizeof room; i += 16) n += room[i];
    return n;
}

_Noreturn void no_return(void) { system_restart(); }

static void *const functions[] = { sum, thumb_sum, much_stack, no_return };       /* so that they are part of the program */

/* ---------------------------------------------------------------- start */

void main_thread(void *none)
{
    u32 job = JOB;
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    power_init();
    log_line("job %u", job);
    if (job & NOISE) noise();
    log_line("job %u ends", job);
    if (job & RESCUE) rescue_mode();
    if (job & RESTART) system_restart();
    if (job & CRASH) panic("as planned");
    for (;;) sleep_ms(1000);
}
