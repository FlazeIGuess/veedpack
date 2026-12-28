/* VeedPack example: DMA moves data while the processor does something else. And what the cache has to do with it.
 *
 *     python examples/run.py copy                                                      docs/programming/own-driver.md
 *     python examples/run.py copy -k 100:LEFT:300       the same with a mistake: the model finds it */
#include "../src/drivers/drv.h"

enum { BYTES = 0x40000, FEW = 1024 };

/* ---------------------------------------------------------------- DMA channel 3 by hand. Registers: docs/hardware/system.md, "DMA" */

#define DMA(o) REG(0xD0300000 + DMA_FOR_MICROPHONE * 0x40 + (o))                    /* it belongs to the microphone, which is not used here */
enum { CONTROL = 0x00, FROM = 0x04, TO = 0x08, LEFT = 0x0C };
#define FLAGS 0xD03001FC
#define READY (1u << DMA_FOR_MICROPHONE)

static int copy_by_hand(u32 *to, const u32 *from, u32 bytes, bool mistake)
{
    int r = 0;
    dma_stop(DMA_FOR_MICROPHONE);                           /* channel empty, old flag cleared */
    DMA(FROM) = (u32)from;
    DMA(TO) = (u32)to;
    DMA(LEFT) = bytes / 4;
    cache_flush();                                          /* before: what the processor has written has to be in the RAM and not only on the way there */
    DMA(CONTROL) = 0x22101;                                 /* on; words, 8 at once, no interrupt */
    if (!reg_wait(FLAGS, READY, 0, 100)) r = E_TIMEOUT;     /* never wait without a limit */
    dma_stop(DMA_FOR_MICROPHONE);
    if (!mistake) cache_forget(to, bytes);                  /* after: the cache may still know what was there before */
    return r;
}

/* ---------------------------------------------------------------- the program */

static volatile u32 rounds;

static void something_else(void *none) { (void)none; for (;;) rounds++; }

void main_thread(void *none)
{
    static u32 ALIGN(32) few[FEW / 4];                      /* the cache works with lines of 16 bytes: nobody else may use the ones at the edges */
    u32 *a = mem_alloc(BYTES), *b = mem_alloc(BYTES), i, t, before;
    int r;
    (void)none;
    power_init();
    input_init();
    thread_start("else", something_else, 0, PRIO_BACKGROUND, 1024);                 /* works whenever nobody more urgent wants to */
    for (i = 0; i < BYTES / 4; i++) a[i] = i * 0x01000193;
    sleep_ms(200);                                          /* time to press LEFT */

    before = rounds;
    t = now_us();
    memcpy(b, a, BYTES);
    t = now_us() - t;
    log_line("memcpy: %u us, meanwhile %u rounds of the other thread. %s", t, rounds - before, memcmp(a, b, BYTES) ? "WRONG" : "All right");

    memset(b, 0, BYTES);
    before = rounds;
    t = now_us();
    r = dma_copy(b, a, BYTES);
    t = now_us() - t;
    log_line("dma_copy: %d, %u us, meanwhile %u rounds of the other thread. %s", r, t, rounds - before, memcmp(a, b, BYTES) ? "WRONG" : "All right");

    memset(few, 0, FEW);
    r = few[0];                                             /* now it is in the cache */
    r = copy_by_hand(few, a, FEW, keys_down() & KEY_LEFT);
    log_line("copy_by_hand: %d. %s", r, memcmp(a, few, FEW) ? "WRONG" : "All right");
    system_restart();
}
