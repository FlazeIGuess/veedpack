/* VeedPack: the delay effect shows what happened some seconds ago */
#include "effects.h"

#define HW (W / 2)
#define HH (H / 2)
#define PIC_BYTES (W * H * 2)
#define RING 72                                             /* pictures at most */
#define RESERVE (1536 * 1024)                               /* stays free: more than the other effects and a recording need */

static const u16 delay_time[] = { 0, 50, 100, 200, 400 };   /* 1/100 s, see delay_names */
static struct { u16 *pic[RING]; u32 time[RING]; u32 size, head, filled, setting, half, step, last; } ring;

void delay_end(void)
{
    u32 i;
    for (i = 0; i < ring.size; i++) mem_free(ring.pic[i]);
    memset(&ring, 0, sizeof ring);
}

static void prepare(u32 which)
{
    u32 want = delay_time[which], bytes = mem_available(), n;
    delay_end();
    ring.setting = which;
    bytes = bytes > RESERVE ? bytes - RESERVE : 0;
    n = want / 6 + 2;                                       /* 16 pictures per second */
    while (ring.half < 2 && (PIC_BYTES >> ring.half) * n > bytes) ring.half++;      /* fewer lines, then fewer columns for long delays */
    if (ring.half == 2) n = MIN(bytes / (PIC_BYTES / 4), want / 5 + 2);
    for (n = MIN(n, RING); ring.size < n; ring.size++) if (!(ring.pic[ring.size] = mem_alloc(PIC_BYTES >> ring.half))) break;
    if (ring.size < 3) { settings.delay = 0; delay_end(); return; }
    ring.step = want / (ring.size - 1) + 1;
}

/* half 0: full picture, 1: every second line, 2: half width and height */
static void store(u16 *to, const u16 *pic)
{
    u32 y, i;
    if (!ring.half) { copy_words(to, pic, PIC_BYTES); return; }
    if (ring.half == 1) { for (y = 0; y < HH; y++) copy_words(to + y * W, pic + y * 2 * W, W * 2); return; }
    for (y = 0; y < HH; y++) {
        const u32 *s = (const u32 *)(pic + y * 2 * W);
        u32 *d = (u32 *)(to + y * HW);
        for (i = 0; i < HW / 2; i++, s += 2) {
            u32 a = s[0], b = s[1];
            *d++ = AVG((a & 0xFFFF) | b << 16, a >> 16 | (b & 0xFFFF0000));
        }
    }
}

static void put_back(u16 *pic, const u16 *from)
{
    u32 y, i;
    if (!ring.half) { copy_words(pic, from, PIC_BYTES); return; }
    for (y = 0; y < HH; y++) {
        u32 *d = (u32 *)(pic + y * 2 * W);
        if (ring.half == 1) copy_words(d, from + y * W, W * 2);
        else {
            const u16 *s = from + y * HW;
            u32 a = s[0];
            for (i = 0; i < HW; i++) {
                u32 b = s[i < HW - 1 ? i + 1 : i];
                d[i] = a | AVG(a, b) << 16;
                a = b;
            }
        }
    }
    for (y = 1; y < H; y += 2) {                /* the lines in between */
        u32 *d = (u32 *)(pic + y * W), *a = d - W / 2, *b = y < H - 1 ? d + W / 2 : a;
        for (i = 0; i < W / 2; i++) { u32 k = a[i], l = b[i]; d[i] = AVG(k, l); }
    }
}

void delay(u16 *pic, u32 t, u32 which)
{
    u32 i, k, want;
    if (!which) { if (ring.size) delay_end(); return; }
    if (ring.setting != which) prepare(which);
    if (!ring.size) return;                                 /* not enough memory */
    want = delay_time[which];
    if (!ring.filled || t - ring.last >= ring.step) {
        store(ring.pic[ring.head], pic);
        ring.time[ring.head] = ring.last = t;
        ring.head = ring.head + 1 == ring.size ? 0 : ring.head + 1;
        if (ring.filled < ring.size) ring.filled++;
    }
    for (i = 1, k = ring.head; i <= ring.filled; i++) {     /* the newest picture that is old enough */
        k = k ? k - 1 : ring.size - 1;
        if (t - ring.time[k] >= want || (i == ring.size && ring.filled == ring.size)) { put_back(pic, ring.pic[k]); return; }
    }                                                       /* none yet: the live picture stays until the memory is full */
}
