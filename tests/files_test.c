/* Test of src/files/: simple stand-ins for what the file system needs from the kernel. The disks are in tests/test_files.py; every call of a disk
   and everything unusual goes there with an SVC instruction. */
#include "../src/files/files.h"

enum { READ, WRITE, FLUSH, WAIT = 16, WRONG };              /* numbers for test_files.py; disk functions: + 4 * number of the drive */

void test_begin(void) { }                                   /* everything from here on is not interrupted by other threads */

static int python(u32 what, u32 a, u32 b, u32 c)
{
    register u32 r0 __asm__("r0") = a;
    register u32 r1 __asm__("r1") = b;
    register u32 r2 __asm__("r2") = c;
    register u32 r3 __asm__("r3") = what;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3) : "memory");
    return r0;
}

static void wrong(const char *text) { python(WRONG, (u32)text, 0, 0); }

/* ---- disks ---- */

static u32 locked;                                          /* number of locks that are held at the moment */

static int disk_call(u32 what, u32 sector, const void *data, u32 count)
{
    if (!locked) wrong("disk used without a lock");
    if ((u32)data & 3) wrong("buffer is not aligned");
    if (what % 4 != FLUSH && (!count || count > 256)) wrong("number of sectors");
    return python(what, sector, (u32)data, count);
}

static int read0(u32 sector, void *to, u32 count) { return disk_call(READ, sector, to, count); }
static int write0(u32 sector, const void *from, u32 count) { return disk_call(WRITE, sector, from, count); }
static int flush0(void) { return disk_call(FLUSH, 0, 0, 0); }
static int read1(u32 sector, void *to, u32 count) { return disk_call(READ + 4, sector, to, count); }
static int write1(u32 sector, const void *from, u32 count) { return disk_call(WRITE + 4, sector, from, count); }
static int flush1(void) { return disk_call(FLUSH + 4, 0, 0, 0); }
struct disk test_disks[2] = { { 0, read0, write0, flush0 }, { 0, read1, write1, flush1 } };

/* ---- locks: with one thread nobody ever waits; with several test_files.py goes on with another one ---- */

void mutex_init(struct mutex *m) { m->owner = 0; m->depth = 0; m->w.first = 0; }

void mutex_lock(struct mutex *m)
{
    while (m->depth) python(WAIT, 0, 0, 0);
    m->depth = 1;
    locked++;
}

void mutex_unlock(struct mutex *m)
{
    if (m->depth != 1 || !locked) wrong("unlock without lock");
    m->depth = 0;
    locked--;
}

/* ---- memory: a list of blocks, filled with rubbish, with a guard at the end of each ---- */

struct block { u32 bytes, used, magic, unused[5]; };
u32 test_heap_from, test_heap_to, test_mem_used, test_mem_most, test_mem_left;     /* left: so many calls succeed, the next one fails; 0 = no limit */
enum { MAGIC = 0x4D454D21 };

static void fill(void *p, u32 value, u32 bytes) { u32 *w = p, *end = w + bytes / 4; while (w < end) *w++ = value; }

void *mem_alloc(u32 bytes)
{
    struct block *b = (struct block *)test_heap_from;
    u32 size = (bytes + 4 + 31) & ~31u;
    if (test_mem_left && !--test_mem_left) { test_mem_left = 1; return 0; }
    if (b->magic != MAGIC) { b->bytes = test_heap_to - test_heap_from - sizeof *b; b->used = 0; b->magic = MAGIC; }
    for (; (u32)b < test_heap_to; b = (struct block *)((u32)(b + 1) + b->bytes)) {
        struct block *next = (struct block *)((u32)(b + 1) + b->bytes);
        if (b->magic != MAGIC) wrong("the heap is damaged");
        while (!b->used && (u32)next < test_heap_to && !next->used) { b->bytes += next->bytes + sizeof *next; next = (struct block *)((u32)(b + 1) + b->bytes); }
        if (b->used || b->bytes < size) continue;
        if (b->bytes > size + sizeof *b) {
            next = (struct block *)((u32)(b + 1) + size);
            next->bytes = b->bytes - size - sizeof *b; next->used = 0; next->magic = MAGIC;
            b->bytes = size;
        }
        fill(b + 1, 0xA5A5A5A5, b->bytes);
        b->used = bytes ? bytes : 1;
        test_mem_used += bytes;
        test_mem_most = MAX(test_mem_most, test_mem_used);
        return b + 1;
    }
    return 0;
}

void mem_free(void *p)
{
    struct block *b = (struct block *)p - 1;
    const u8 *q;
    if (!p) return;
    if (b->magic != MAGIC || !b->used) { wrong("mem_free of something else"); return; }
    for (q = (u8 *)p + b->used; q < (u8 *)p + b->bytes; q++) if (*q != 0xA5) { wrong("written behind the end of a block"); return; }
    test_mem_used -= b->used;
    b->used = 0;
    fill(p, 0x5A5A5A5A, b->bytes);
}

/* ---- the rest ---- */

struct date test_date = { 2026, 12, 28, 0, 12, 34, 56 };
void rtc_get(struct date *d) { *d = test_date; }

void *memcpy(void *to, const void *from, size_t n)
{
    u8 *t = to;
    const u8 *f = from;
    if (!(((u32)t | (u32)f) & 3)) for (; n >= 4; n -= 4, t += 4, f += 4) *(u32 *)t = *(const u32 *)f;
    while (n--) *t++ = *f++;
    return to;
}

void *memmove(void *to, const void *from, size_t n)
{
    u8 *t = to;
    const u8 *f = from;
    if (t < f) while (n--) *t++ = *f++;
    else while (n--) t[n] = f[n];
    return to;
}

void *memset(void *to, int value, size_t n)
{
    u8 *t = to;
    if (!((u32)t & 3)) for (; n >= 4; n -= 4, t += 4) *(u32 *)t = (u8)value * 0x01010101u;
    while (n--) *t++ = value;
    return to;
}

int memcmp(const void *a, const void *b, size_t n)
{
    const u8 *x = a, *y = b;
    for (; n; n--, x++, y++) if (*x != *y) return *x - *y;
    return 0;
}

u64 __aeabi_uidivmod(u32 a, u32 b)                          /* r0 = result, r1 = rest */
{
    u32 q = 0, r = 0, i;
    if (!b) wrong("division by 0");
    for (i = 32; i--; ) {
        r = r << 1 | (a >> i & 1);
        if (r >= b) { r -= b; q |= 1u << i; }
    }
    return (u64)r << 32 | q;
}
u32 __aeabi_uidiv(u32 a, u32 b) { return __aeabi_uidivmod(a, b); }

void test_end(void) { }
