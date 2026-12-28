/* VeedPack example: finding something out. How fast are processor and memory? And is the RAM visible a second time at 0x80000000, without the cache?
 *
 *     python examples/run.py speed                     only shows that the program works: the model takes 2 cycles for every instruction
 *     python tools/ram.py run build/examples/speed.bin                                 the real answer         docs/programming/finding-out.md */
#include "../src/drivers/drv.h"

enum { SMALL = 4096, LARGE = 0x40000 };                     /* bytes: fits into the cache of 16 KB; does not fit */
#define NO_CACHE 0x80000000

static u32 *from, *to;

/* The loops are written in assembler, so that everybody knows what is being measured. body: four times the same instruction */
#define TURNS(n, body) do { \
    u32 left = (n), a = (u32)from; \
    __asm__ volatile("    mov r4, #3\n    mov r5, #200\n1:\n" body "    subs %0, %0, #1\n    bne 1b\n" : "+r"(left), "+r"(a) : : "r3", "r4", "r5", "cc", "memory"); \
} while (0)
#define FOUR(line) line "\n" line "\n" line "\n" line "\n"

static void empty(void) { TURNS(100000, ""); }
static void add(void) { TURNS(100000, FOUR("add r3, r4, r5")); }
static void multiply(void) { TURNS(100000, FOUR("mul r3, r4, r5")); }
static void read_cache(void) { u32 i; for (i = 0; i < 16; i++) TURNS(SMALL / 16, FOUR("ldr r3, [%1], #4")); }
static void read_ram(void) { TURNS(LARGE / 64, FOUR("ldr r3, [%1], #16")); }        /* a line of the cache has 16 bytes, so every read has to wait for the RAM */

static void read_at(u32 address)
{
    u32 *keep = from;
    from = (u32 *)address;
    TURNS(4096, FOUR("ldr r3, [%1]"));                      /* always the same place */
    from = keep;
}
static void read_no_cache(void) { read_at((u32)from + NO_CACHE); }
static void read_timer(void) { read_at(0xC0020070); }
static void read_controller(void) { read_at(0xD0100028); }  /* only tells which interrupt waits */
static void read_inside(void) { read_at(0xF8000000); }      /* the RAM inside of the chip */

static void clear(void) { memset(to, 0, LARGE); }
static void copy(void) { memcpy(to, from, LARGE); }
static void copy_dma(void) { dma_copy(to, from, LARGE); }

static void measure(const char *name, void (*run)(void), u32 count)                 /* count: so many of these things happen in one run */
{
    u32 state = 0, us, cycles;
    run();                                                  /* once for nothing: now the instructions are in the cache */
    if (run != copy_dma) state = irq_off();                 /* nobody disturbs. dma_copy sleeps, that is only possible with interrupts */
    us = now_us();
    run();
    us = now_us() - us;
    if (run != copy_dma) irq_restore(state);
    cycles = us * 1440 / (count / 10);                      /* 144 cycles are 1 us; two digits behind the point */
    log_line("%-28s %6u us, %u.%02u cycles each", name, us, cycles / 100, cycles % 100);
}

static void other_view(void)                                /* a value is in the cache. What does the processor see after somebody has written past the cache? */
{
    volatile u32 *cached = from, *direct = (volatile u32 *)((u32)from + NO_CACHE);
    u32 a, b, c;
    *cached = 1;
    a = *cached;                                            /* now it is in the cache */
    cache_flush();                                          /* nothing is on its way to the RAM any more */
    *direct = 2;
    cache_flush();
    a = *cached;
    b = *direct;
    cache_forget(from, 32);
    c = *cached;
    log_line("the other view: %u %u %u", a, b, c);          /* 1 2 2: the RAM without the cache. 2 2 2: the RAM, but not without the cache. 1 ? 1: something else */
}

void main_thread(void *none)
{
    (void)none;
    power_init();
    if (!(from = mem_alloc(LARGE)) || !(to = mem_alloc(LARGE))) panic("no memory");
    memset(from, 0, LARGE);
    measure("a turn of the empty loop", empty, 100000);
    measure("... with 4 additions", add, 100000);
    measure("... with 4 multiplications", multiply, 100000);
    measure("a word out of the cache", read_cache, 16 * SMALL / 4);
    measure("a new line out of the RAM", read_ram, LARGE / 16);
    measure("register of a timer", read_timer, 16384);
    measure("number of the interrupt", read_controller, 16384);
    measure("RAM inside of the chip", read_inside, 16384);
    measure("memset, a word", clear, LARGE / 4);
    measure("memcpy, a word", copy, LARGE / 4);
    measure("dma_copy, a word", copy_dma, LARGE / 4);
    other_view();                                           /* these two at the end: if the address does not exist, the program stops here, and all others are in the log */
    measure("a word without the cache", read_no_cache, 16384);
    system_restart();
}
