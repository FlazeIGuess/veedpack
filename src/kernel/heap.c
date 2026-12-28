/* VeedPack: one heap for everybody
 *
 * In front of every piece of memory is a head of 32 bytes, so all pieces start at a multiple of 32 and never share a cache line.
 * The free pieces form a list in the order of their addresses; the first one that is large enough gets used. Free neighbours are
 * joined at once, so when everything has been given back there is only one piece again. */
#include "internal.h"

#define UNIT 32
enum { USED = 0x55534544, FREE = 0x46524545 };

struct head {
    u32 bytes;                                              /* of the piece behind this head */
    u32 seal;                                               /* USED or FREE, mixed with address and size: shows when somebody writes over it */
    struct head *next;                                      /* the next free one */
    u32 unused[5];
};

extern struct head heap_start[], heap_end[];                /* system.ld */
static struct head *free_list, *last;                       /* last: an empty piece at the end that is always in use */
static struct mutex lock;

static struct head *behind(const struct head *h) { return (struct head *)((u8 *)(h + 1) + h->bytes); }
static u32 seal(const struct head *h, u32 kind) { return kind ^ (u32)h ^ h->bytes; }
static void set(struct head *h, u32 bytes, u32 kind) { h->bytes = bytes; h->seal = seal(h, kind); }

static bool is(const struct head *h, u32 kind)
{
    return h >= heap_start && h <= last && (u32)h % UNIT == 0 && h->seal == seal(h, kind);
}

static struct head *checked(struct head *h)                 /* for everything that comes out of the list of free pieces; 0 = its end */
{
    if (h && !is(h, FREE)) panic("free memory at %x has been written to", h);
    return h;
}

void mem_start(void)
{
    last = heap_end - 1;
    set(last, 0, USED);
    free_list = heap_start;
    free_list->next = 0;
    set(free_list, (u32)last - (u32)(heap_start + 1), FREE);
}

void *mem_alloc(u32 bytes)
{
    struct head *h, **p, *rest;
    if (bytes > (u32)heap_end) return 0;                    /* would become small by rounding up */
    bytes = (MAX(bytes, 1) + UNIT - 1) & ~(UNIT - 1);
    mutex_lock(&lock);
    for (p = &free_list; (h = checked(*p)); p = &h->next) if (h->bytes >= bytes) break;
    if (h) {
        rest = h->next;
        if (h->bytes > bytes + sizeof *h) {
            rest = (struct head *)((u8 *)(h + 1) + bytes);
            rest->next = h->next;
            set(rest, h->bytes - bytes - sizeof *h, FREE);
        } else bytes = h->bytes;
        *p = rest;
        set(h, bytes, USED);
    }
    mutex_unlock(&lock);
    return h ? h + 1 : 0;
}

static void join(struct head *h)                            /* with the next free one if there is nothing in between */
{
    struct head *n = h->next;
    if (behind(h) != n) return;
    h->next = n->next;
    set(h, h->bytes + sizeof *n + n->bytes, FREE);
    n->seal = 0;                                            /* so that freeing it once more gets noticed */
}

void mem_free(void *p)
{
    struct head *h, *before = 0, *after;
    void *caller = __builtin_return_address(0);
    if (!p) return;
    h = (struct head *)p - 1;
    mutex_lock(&lock);
    if (!is(h, USED) || h == last) panic("mem_free(%x) from %x: not in use", p, caller);
    if (!is(behind(h), USED) && !is(behind(h), FREE)) panic("mem_free(%x) from %x: somebody has written behind its end", p, caller);
    for (after = checked(free_list); after && after < h; after = checked(after->next)) before = after;
    set(h, h->bytes, FREE);
    h->next = after;
    join(h);
    if (before) {
        before->next = h;
        join(before);
    } else free_list = h;
    mutex_unlock(&lock);
}

u32 mem_available(void)
{
    const struct head *h;
    u32 sum = 0;
    mutex_lock(&lock);
    for (h = free_list; h; h = h->next) sum += h->bytes;
    mutex_unlock(&lock);
    return sum;
}

u32 mem_largest(void)
{
    const struct head *h;
    u32 most = 0;
    mutex_lock(&lock);
    for (h = free_list; h; h = h->next) most = MAX(most, h->bytes);
    mutex_unlock(&lock);
    return most;
}
