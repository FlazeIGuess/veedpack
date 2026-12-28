/* VeedPack: the effects of the live picture. They change the 320 x 240 RGB565 picture that is about to be shown.
 *
 * The processor is an ARM7TDMI at 144 MHz without any graphics help, and one picture has 76800 dots: 10 clock cycles per dot
 * already cost 5 ms. Hence two dots per word wherever possible. */
#include "effects.h"

#define HW (W / 2)
#define HH (H / 2)
#define PIC_BYTES (W * H * 2)

const char *const effect_names[] = { "Off", "Aura", "Tunnel", "Corridor", "Ghost", "Rainbow", "Thermal", "Neon", "Kaleidoscope", "Waves", "Pixels", "Glitch" };
const char *const strength_names[] = { "low", "medium", "high" };
const char *const motion_names[] = { "off", "sway", "swing", "breathe", "spin" };
const char *const delay_names[] = { "off", "0.5 s", "1 s", "2 s", "4 s" };
const char *const sound_names[] = { "off", "for loud music", "normal", "for quiet sounds" };
const char *const picture_names[] = { "normal", "brighter", "more contrast", "black and white", "negative" };

/* ---------------------------------------------------------------- memory: each effect takes what it needs and gives it back when it ends */

#define RESERVE (1024 * 1024)                               /* stays free for everything else */
enum { B_WORK, B_PREV, B_NEXT, B_HALF, B_COUNT };
static void *mem[B_COUNT];
static u32 mem_age[B_COUNT];                                /* pictures since the buffer was made */
static u32 used;                                            /* bit mask: buffers this picture needed */

static void *need(u32 i)
{
    u32 bytes = i == B_HALF ? HW * HH * 4 : PIC_BYTES;
    if (!mem[i] && mem_available() > RESERVE + bytes && (mem[i] = mem_alloc(bytes))) fill_words(mem[i], 0, bytes);
    used |= 1 << i;
    return mem[i];
}

static void drop(u32 i) { mem_free(mem[i]); mem[i] = 0; mem_age[i] = 0; }

/* ---------------------------------------------------------------- brightness and palettes */

static u8 luma_hi[256], luma_lo[256];           /* brightness = luma_hi[high byte] + luma_lo[low byte] */
static u16 pal[256];

static void init_luma(void)
{
    u32 i;
    for (i = 0; i < 256; i++) {
        luma_hi[i] = ((i >> 3) * 8 * 77 + (i & 7) * 32 * 150) / 251;
        luma_lo[i] = ((i >> 5) * 4 * 150 + (i & 31) * 8 * 29) / 251;
    }
}
#define LUMA(p) (luma_hi[(p) >> 8 & 255] + luma_lo[(p) & 255])

/* replaces every dot by the palette colour of its brightness; mix: 0 half original, 1 a quarter, 2 none */
static void map_luma(u16 *pic, u32 mix)
{
    u32 *p = (u32 *)pic, *end = p + W * H / 2;
    const u8 *hi = luma_hi, *lo = luma_lo;
    const u16 *c = pal;
    if (mix >= 2) {
        while (p < end) {
            u32 v = *p;
            *p++ = c[hi[v >> 8 & 255] + lo[v & 255]] | c[hi[v >> 24] + lo[v >> 16 & 255]] << 16;
        }
        return;
    }
    while (p < end) {
        u32 v = *p, n = c[hi[v >> 8 & 255] + lo[v & 255]] | c[hi[v >> 24] + lo[v >> 16 & 255]] << 16, a = AVG(v, n);
        *p++ = mix ? AVG(a, n) : a;
    }
}

/* ---------------------------------------------------------------- turning, zooming, moving */

struct xf { s32 a, b, u, v; };                  /* 16.16: source x = u + a*x + b*y, y = v - b*x + a*y */

/* scale: source dots per screen dot (65536 = unchanged); dx, dy: offset in source dots * 65536 */
static void make_xf(struct xf *m, u32 angle, s32 scale, s32 dx, s32 dy)
{
    m->a = (scale >> 4) * icos(angle) >> 10;
    m->b = (scale >> 4) * isin(angle) >> 10;
    m->u = (W / 2 << 16) + dx - m->a * (W / 2) - m->b * (H / 2);
    m->v = (H / 2 << 16) + dy + m->b * (W / 2) - m->a * (H / 2);
}

static void clip(s32 p, s32 d, s32 lim, s32 *x0, s32 *x1)       /* 0 <= p + d*x < lim */
{
    s32 lo, hi;
    if (!d) { if (p < 0 || p >= lim) *x1 = 0; return; }
    if (d > 0) {
        lo = p >= 0 ? 0 : (-p + d - 1) / d;
        hi = p >= lim ? 0 : (lim - 1 - p) / d + 1;
    } else {
        lo = p < lim ? 0 : (p - lim) / -d + 1;
        hi = p < 0 ? 0 : p / -d + 1;
    }
    if (lo > *x0) *x0 = lo;
    if (hi < *x1) *x1 = hi;
}

/* one line of the transformed picture; returns the filled range, even numbers */
static void sample_row(u16 *out, const u16 *src, const struct xf *m, s32 y, s32 *from, s32 *to)
{
    s32 u = m->u + m->b * y, v = m->v + m->a * y, a = m->a, b = m->b, x0 = 0, x1 = W, n;
    u32 *o;
    clip(u, a, W << 16, &x0, &x1);
    clip(v, -b, H << 16, &x0, &x1);
    x0 = (x0 + 1) & ~1;
    x1 &= ~1;
    if (x1 <= x0) { *from = *to = 0; return; }
    *from = x0;
    *to = x1;
    u += a * x0;
    v -= b * x0;
    o = (u32 *)(out + x0);
    n = (x1 - x0) >> 1;
    if (!b) {
        const u16 *s = src + (v >> 16) * W;
        do {
            u32 p = s[u >> 16];
            u += a;
            p |= s[u >> 16] << 16;
            u += a;
            *o++ = p;
        } while (--n);
        return;
    }
    do {
        u32 p = src[(v >> 16) * W + (u >> 16)];
        u += a; v -= b;
        p |= src[(v >> 16) * W + (u >> 16)] << 16;
        u += a; v -= b;
        *o++ = p;
    } while (--n);
}

static void motion(u16 *pic, u32 t, u32 beat)
{
    u16 *work = need(B_WORK);
    struct xf m;
    s32 scale = 65536, dx = 0, dy = 0, y, x0, x1;
    u32 angle = 0;
    if (!work) return;
    switch (settings.motion) {
    case MO_SWAY:                               /* slowly to and fro */
        scale = 54000;
        dx = isin(t * 130) * 26 << 2;
        dy = isin(t * 87) * 8 << 2;
        break;
    case MO_SWING:                              /* tilts like a pendulum */
        scale = 53500;
        angle = isin(t * 160) * 1700 >> 14;
        break;
    case MO_BREATHE:                            /* slowly closer and away */
        scale = 52000 + (isin(t * 110) * 13000 >> 14);
        break;
    case MO_SPIN:
        angle = t * 55;
        break;
    }
    scale -= (scale >> 10) * (s32)beat;         /* a beat jumps up to a quarter closer */
    make_xf(&m, angle, scale, dx, dy);
    copy_words(work, pic, PIC_BYTES);
    for (y = 0; y < H; y++, pic += W) {
        sample_row(pic, work, &m, y, &x0, &x1);
        if (x0 > 0) memset(pic, 0, x0 * 2);
        if (x1 < W) memset(pic + x1, 0, (W - x1) * 2);
    }
}

/* ---------------------------------------------------------------- feedback: tunnel, corridor, ghost */

static void feedback(u16 *pic, u32 t, u32 level, u32 beat)
{
    u16 *prev = need(B_PREV), *next = need(B_NEXT);
    static u32 line[W / 2];
    struct xf m;
    s32 scale = 65536, dx = 0, dy = 0, y, x0, x1, power = settings.strength + 1;
    u32 angle = 0, i;
    static u32 up;
    if (!prev || !next) return;
    if (!mem_age[B_PREV]) copy_words(prev, pic, PIC_BYTES);
    up ^= 1;
    if (settings.effect == FX_TUNNEL) scale -= 1400 * power + level * 24 + beat * 20;
    if (settings.effect == FX_CORRIDOR) scale += 5200 + 3000 * power - (s32)beat * 24;
    switch (settings.motion) {                         /* bends the tunnel instead of the picture */
    case MO_SWAY: dx = isin(t * 130) * 9 << 2; dy = isin(t * 87) * 5 << 2; break;
    case MO_SWING: angle = isin(t * 160) * 500 >> 14; break;
    case MO_BREATHE: scale += isin(t * 110) * 2600 >> 14; break;
    case MO_SPIN: angle = 320; break;
    }
    make_xf(&m, angle, scale, dx, dy);
    for (y = 0; y < H; y++) {
        const u32 *cam = (const u32 *)(pic + y * W);
        u32 *out = (u32 *)(next + y * W);
        sample_row((u16 *)line, prev, &m, y, &x0, &x1);
        x0 >>= 1; x1 >>= 1;
        for (i = 0; i < (u32)x0; i++) out[i] = cam[i];
        if (settings.strength == 0 && settings.effect != FX_GHOST)
            for (; i < (u32)x1; i++) { u32 c = cam[i], p = line[i]; out[i] = up ? AVG_UP(c, p) : AVG(c, p); }
        else if (up)                            /* rounding up and down in turn keeps the colours */
            for (; i < (u32)x1; i++) { u32 c = cam[i], p = line[i], v = AVG_UP(c, p); out[i] = AVG_UP(v, p); }
        else
            for (; i < (u32)x1; i++) { u32 c = cam[i], p = line[i], v = AVG(c, p); out[i] = AVG(v, p); }
        for (; i < W / 2; i++) out[i] = cam[i];
    }
    copy_words(pic, next, PIC_BYTES);
    mem[B_PREV] = next;
    mem[B_NEXT] = prev;
}

/* ---------------------------------------------------------------- several small numbers in one word */

#define LOW6 0x3F3F3F3F
#define TOP 0x40404040                          /* free bit above every 6 bit number */
/* |a - b| of four 6 bit numbers in the bytes of a word (may be one too small) */
static inline u32 diff4(u32 a, u32 b)
{
    u32 t = (a | TOP) - b, n = ~t & TOP;
    return (t ^ (n - (n >> 6))) & LOW6;
}
/* max(a, b) of four 7 bit numbers */
static inline u32 max4(u32 a, u32 b)
{
    u32 t = (a | 0x80808080) - b, m = t & 0x80808080;
    return b + (t & (m - (m >> 7)));
}
/* a - b of four 7 bit numbers, not below 0 */
static inline u32 sub4(u32 a, u32 b)
{
    u32 t = (a | 0x80808080) - b, m = t & 0x80808080;
    return t & (m - (m >> 7));
}
/* a + b of four 7 bit numbers, not above 127 */
static inline u32 add4(u32 a, u32 b)
{
    u32 t = a + b, m = t & 0x80808080;
    return (t | (m - (m >> 7))) & 0x7F7F7F7F;
}
#define AVG4(a, b) (((a) & (b)) + ((((a) ^ (b)) & 0xFEFEFEFE) >> 1))

/* ---------------------------------------------------------------- aura: coloured glow around outlines */

#define PLANE (HW * HH)
#define HUES 16
static u32 half_turn;                           /* which of the two planes is the new one */

static void aura(u16 *pic, u32 t, u32 level, u32 beat)
{
    static u16 tint[HUES][128];                             /* [hue][brightness] */
    u32 *h = need(B_HALF), *lum, *old, *glow, *before, x, y, i;
    s32 spread = 10 + settings.strength * 3 + (level >> 4) + (beat >> 4);
    u32 keep = 228 + settings.strength * 8 + (level >> 6), dark = settings.strength == 2 ? ~0u : 0;
    u32 threshold = (12 - settings.strength * 3 - (level >> 6)) * 0x01010101;
    if (!h) return;
    if (!tint[0][127])
        for (y = 0; y < HUES; y++) for (x = 14; x < 128; x++)       /* white core, pure colour outside */
            tint[y][x] = rgb565(hsv(y * 256 / HUES + x / 3, x > 96 ? 255 - (x - 96) * 7 : 255, x * 2));
    half_turn ^= 1;
    lum = h + half_turn * PLANE / 4;
    old = h + (half_turn ^ 1) * PLANE / 4;
    glow = lum + PLANE / 2;
    before = old + PLANE / 2;

    for (y = 0; y < HH; y++) {                  /* brightness (green, 6 bit) at half size */
        const u32 *p = (const u32 *)(pic + y * 2 * W);
        u32 *l = lum + y * HW / 4;
        for (x = 0; x < HW / 4; x++, p += 4)
            *l++ = (p[0] >> 5 & 63) | (p[1] >> 5 & 63) << 8 | (p[2] >> 5 & 63) << 16 | (p[3] >> 5 & 63) << 24;
    }
    if (!mem_age[B_HALF]) copy_words(old, lum, PLANE);

    for (y = 1; y < HH - 1; y++) {              /* old glow moves outwards and up, new light comes from outlines and movement */
        s32 ys = y + (((s32)HH / 2 - (s32)y) * spread >> 8) + 1;
        const u32 *l = lum + y * HW / 4, *o = old + y * HW / 4, *b;
        u32 *g = glow + y * HW / 4, left = l[0] << 24, now = l[0];
        if (ys > HH - 2) ys = HH - 2;
        b = before + ys * HW / 4;
        for (x = 0; x < HW / 4; x++) {
            u32 next = x < HW / 4 - 1 ? l[x + 1] : now >> 24, e, v, k, a0, a1, c0, c1, r0, r1;
            s32 sx = x * 4 + (((s32)HW / 2 - 2 - (s32)x * 4) * spread >> 8);
            const u32 *q;
            if (sx < 0) sx = 0;
            if (sx > HW - 5) sx = HW - 5;
            q = b + (sx >> 2);
            k = (sx & 3) * 8;
            a0 = q[0]; a1 = q[1]; c0 = q[HW / 4]; c1 = q[HW / 4 + 1];
            r0 = AVG4(a0, c0);                  /* mean of 2 x 2 old values */
            r1 = AVG4(a1, c1);
            v = k ? r0 >> k | r1 << (32 - k) : r0;
            e = k == 24 ? r1 : r0 >> (k + 8) | r1 << (24 - k);
            v = AVG4(v, e);
            v = ((v & 0x00FF00FF) * keep >> 8 & 0x00FF00FF) | ((v >> 8 & 0x00FF00FF) * keep & 0xFF00FF00);
            e = diff4(now << 8 | left, now >> 8 | next << 24) + diff4(l[(s32)x - HW / 4], l[x + HW / 4]);     /* at most 126 */
            e = add4(e, diff4(now, o[x]));
            e = sub4(e, threshold);
            e = add4(e, e);
            g[x] = max4(e, v);
            left = now >> 24;
            now = next;
        }
    }
    for (y = 0; y < HH; y++) {
        const u32 *g = glow + y * HW / 4;
        const u16 *c = tint[((y >> 3) + (t >> 4)) & (HUES - 1)];
        u32 *p = (u32 *)(pic + y * 2 * W), last = 0;
        for (x = 0; x < HW / 4; x++, p += 4) {
            u32 v = *g++;
            if (!((v | last) & 0x70707070)) {
                if (dark) for (i = 0; i < 4; i++) { p[i] = (p[i] & EVEN) >> 1; p[i + W / 2] = (p[i + W / 2] & EVEN) >> 1; }
                last = v >> 24;
                continue;
            }
            for (i = 0; i < 4; i++, v >>= 8) {
                u32 n = v & 127, add = c[(n + last) >> 1] | c[n] << 16, a = p[i], over, sum;
                last = n;
                if (dark) a = (a & EVEN) >> 1;
                over = AVG(a, add) & 0x84108410;            /* add with limit, two dots at once */
                sum = ((a & 0x7BEF7BEF) + (add & 0x7BEF7BEF)) ^ ((a ^ add) & 0x84108410);
                p[i] = sum | over | (over - ((over & 0x80108010) >> 4) - ((over & 0x04000400) >> 5));
                a = p[i + W / 2];
                if (dark) a = (a & EVEN) >> 1;
                over = AVG(a, add) & 0x84108410;
                sum = ((a & 0x7BEF7BEF) + (add & 0x7BEF7BEF)) ^ ((a ^ add) & 0x84108410);
                p[i + W / 2] = sum | over | (over - ((over & 0x80108010) >> 4) - ((over & 0x04000400) >> 5));
            }
        }
    }
}

/* ---------------------------------------------------------------- neon: glowing outlines on black */

static void neon(u16 *pic, u32 t, u32 level)
{
    static u16 glow[32][128];                   /* [hue][difference] */
    static u8 made;
    u32 x, y, i, *p = (u32 *)pic;
    if (made != settings.strength + 1) {
        for (y = 0; y < 32; y++) for (x = 0; x < 128; x++) {
            s32 v = ((s32)x - 3 + settings.strength) * (10 + settings.strength * 6);
            v = v < 0 ? 0 : v > 330 ? 330 : v;
            glow[y][x] = rgb565(hsv(y * 8, v > 230 ? 255 - (v - 230) * 2 : 255, v > 255 ? 255 : v));
        }
        made = settings.strength + 1;
    }
#define GREENS(w) ((w) >> 5 & 0x003F003F)
    for (y = 0; y < H; y++) {
        const u32 *below = y < H - 1 ? p + W / 2 : p - W / 2;
        u32 now = GREENS(p[0]);
        for (i = 0; i < W / 2; i += 8) {
            const u16 *c = glow[((i >> 3) + (y >> 4) + (t >> 3) + (level >> 4)) & 31];
            for (x = i; x < i + 8; x++) {
                u32 next = x < W / 2 - 1 ? GREENS(p[1]) : now >> 16, down = GREENS(*below), a, b, n;
                below++;
                a = (now | 0x00400040) - (now >> 16 | next << 16);
                n = ~a & 0x00400040;
                a = (a ^ (n - (n >> 6))) & 0x003F003F;
                b = (now | 0x00400040) - down;
                n = ~b & 0x00400040;
                a += (b ^ (n - (n >> 6))) & 0x003F003F;
                *p++ = c[a & 127] | c[a >> 16] << 16;
                now = next;
            }
        }
    }
}

/* ---------------------------------------------------------------- the others */

static void kaleidoscope(u16 *pic, u32 t, u32 beat)
{
    u16 *work = need(B_WORK);
    static u32 line[W / 2];
    u16 *l = (u16 *)line;
    s32 x, y, cx, cy;
    if (!work) return;
    copy_words(work, pic, PIC_BYTES);
    cx = 80 + (isin(t * (40 + 30 * settings.strength)) * 79 >> 14);
    cy = 60 + (isin(t * (55 + 40 * settings.strength)) * 59 >> 14);
    if (beat > 128) cx = 159 - cx;
    for (y = 0; y < HH; y++) {
        const u16 *a = work + (cy + y) * W + cx, *b = work + cy * W + cx + y;
        for (x = 0; x < y; x++, b += W) l[HW + x] = l[HW - 1 - x] = *b;
        for (; x < HW; x++) l[HW + x] = l[HW - 1 - x] = a[x];
        copy_words(pic + (HH + y) * W, line, W * 2);
        copy_words(pic + (HH - 1 - y) * W, line, W * 2);
    }
}

static void waves(u16 *pic, u32 t, u32 level, u32 beat)
{
    u16 *work = need(B_WORK);
    s32 y, x, size = 4 + settings.strength * 5 + (level >> 5) + (beat >> 4);
    if (!work) return;
    copy_words(work, pic, PIC_BYTES);
    for (y = 0; y < H; y++, pic += W) {
        s32 d = isin(y * 900 + t * 700) * size >> 14, r = y + (isin(y * 600 + t * 450) * size >> 15);
        const u16 *s = work + (r < 0 ? 0 : r > H - 1 ? H - 1 : r) * W;
        s32 from = d < 0 ? -d : 0, to = d > 0 ? W - d : W;
        for (x = 0; x < from; x++) pic[x] = s[0];
        for (; x < to; x++) pic[x] = s[x + d];
        for (; x < W; x++) pic[x] = s[W - 1];
    }
}

static void pixels(u16 *pic, u32 beat)
{
    static const u8 sizes[6] = { 8, 10, 16, 20, 40, 40 };
    u32 n = sizes[settings.strength + (beat >> 6)], x, y, i, j;
    static u32 line[W / 2];
    u16 *l = (u16 *)line;
    for (y = 0; y < H; y += n) {
        const u16 *a = pic + (y + n / 4) * W + n / 4, *b = a + n / 2 * W;
        for (x = 0; x < W; x += n) {
            u32 c = AVG(a[x] | a[x + n / 2] << 16, b[x] | b[x + n / 2] << 16);
            c = AVG(c, c >> 16) & 0xFFFF;
            for (i = 0; i < n - 1; i++) l[x + i] = c;
            l[x + i] = 0;                       /* dark grid like a wall of lamps */
        }
        for (j = 0; j < n - 1; j++) copy_words(pic + (y + j) * W, line, W * 2);
        fill_words(pic + (y + j) * W, 0, W * 2);
    }
}

static void glitch(u16 *pic, u32 t, u32 level, u32 beat)
{
    static u32 line[W / 2 + 32];
    static u32 seed, next;
    u16 *l = (u16 *)line + 32;                  /* 32 dots of space on both sides */
    s32 y, x, d = 2 + settings.strength * 2 + (level >> 5) + (beat >> 5), jump = 0, left = 0;
    u32 r, amount = 1 + settings.strength + (level >> 6) + (beat >> 5);
    if (t >= next) { seed = rnd(); next = t + 6 + (seed & 15); }        /* a new pattern several times per second */
    r = seed;
    for (y = 0; y < H; y++, pic += W) {
        if (left-- <= 0) {
            r = r * 1103515245 + 12345;
            left = 4 + (r >> 16 & 31);
            jump = (r >> 24) < amount * 20 ? (s32)(r >> 8 & 31) - 16 : 0;
        }
        copy_words(l, pic, W * 2);
        for (x = 1; x <= 32; x++) { l[-x] = l[0]; l[W - 1 + x] = l[W - 1]; }
        {
            const u16 *s = l + jump;
            s32 e = d;
            if (e > 15) e = 15;
            for (x = 0; x < W; x++, s++) pic[x] = (s[-e] & 0xF800) | (s[0] & 0x07E0) | (s[e] & 0x001F);
        }
    }
}

static void rainbow(u16 *pic, u32 t, u32 level)
{
    u32 i;
    for (i = 0; i < 256; i++) pal[i] = rgb565(hsv(i * 2 + t * 2 + level, 230, 60 + i * 3 / 4));
    map_luma(pic, settings.strength);
}

static void thermal(u16 *pic)
{
    static s32 lo = 0, hi = 255;                /* follow the darkest and brightest spot slowly */
    s32 i, a = 255, b = 0;
    for (i = W * 7; i < W * H; i += 397) { s32 v = LUMA(pic[i]); if (v < a) a = v; if (v > b) b = v; }
    if (b < a + 40) b = a + 40;
    lo += (a - lo) / 8;
    hi += (b - hi) / 8;
    for (i = 0; i < 256; i++) {
        s32 v = (i - lo) * 256 / (hi - lo + 1), r, g, c;
        v = v < 0 ? 0 : v > 255 ? 255 : v;
        r = v < 64 ? v : v < 160 ? 64 + (v - 64) * 2 : 255;
        g = v < 112 ? 0 : v < 224 ? (v - 112) * 9 / 4 : 255;
        c = v < 64 ? 40 + v * 2 : v < 144 ? 168 - (v - 64) * 2 : v < 208 ? 0 : (v - 208) * 5;
        pal[i] = RGB(r > 255 ? 255 : r, g > 255 ? 255 : g, (c < 0 ? 0 : c > 255 ? 255 : c));
    }
    map_luma(pic, settings.strength);
}

/* ---------------------------------------------------------------- picture: brighter, more contrast ... */

static void picture_mode(u16 *pic)
{
    static u16 lr[32], lg[64], lb[32];
    static u8 made;
    u32 *p = (u32 *)pic, *end = p + W * H / 2, i;
    if (settings.picture == PIC_NEGATIVE) { while (p < end) { p[0] = ~p[0]; p[1] = ~p[1]; p += 2; } return; }
    if (settings.picture == PIC_MONO) {
        for (i = 0; i < 256; i++) pal[i] = RGB(i, i, i);
        map_luma(pic, 2);
        return;
    }
    if (made != settings.picture) {
        for (i = 0; i < 64; i++) {
            s32 v = i * 4 + (i >> 4), o;
            if (settings.picture == PIC_BRIGHT) o = v * 2 - v * v / 340;       /* lifts the dark parts, keeps white */
            else o = (v - 128) * 7 / 4 + 140;
            o = o < 0 ? 0 : o > 255 ? 255 : o;
            lg[i] = (o >> 2) << 5;
            if (!(i & 1)) { lr[i >> 1] = (o >> 3) << 11; lb[i >> 1] = o >> 3; }
        }
        made = settings.picture;
    }
    while (p < end) {
        u32 v = *p, a = lr[v >> 11 & 31] | lg[v >> 5 & 63] | lb[v & 31];
        *p++ = a | (lr[v >> 27] | lg[v >> 21 & 63] | lb[v >> 16 & 31]) << 16;
    }
}

/* ---------------------------------------------------------------- */

void effects_end(void)
{
    u32 i;
    delay_end();
    for (i = 0; i < B_COUNT; i++) drop(i);
}

void effects(u16 *pic, u32 t, u32 level, u32 beat)
{
    static u8 before = 0xFF;
    u32 i;
    if (!luma_hi[255]) init_luma();
    used = 0;
    if (settings.effect != before) {                        /* start with clean buffers */
        before = settings.effect;
        for (i = B_PREV; i < B_COUNT; i++) drop(i);
    }
    delay(pic, t, settings.delay);
    switch (settings.effect) {
    case FX_AURA: aura(pic, t, level, beat); break;
    case FX_TUNNEL: case FX_CORRIDOR: case FX_GHOST: feedback(pic, t, level, beat); break;
    case FX_RAINBOW: rainbow(pic, t, level); break;
    case FX_THERMAL: thermal(pic); break;
    case FX_NEON: neon(pic, t, level); break;
    case FX_KALEIDO: kaleidoscope(pic, t, beat); break;
    case FX_WAVES: waves(pic, t, level, beat); break;
    case FX_PIXEL: pixels(pic, beat); break;
    case FX_GLITCH: glitch(pic, t, level, beat); break;
    }
    if (settings.effect < FX_TUNNEL || settings.effect > FX_GHOST) if (settings.motion || beat > 8) motion(pic, t, beat);
    if (settings.picture) picture_mode(pic);
    for (i = 0; i < B_COUNT; i++) if (mem[i] && used >> i & 1) mem_age[i]++; else drop(i);
}
