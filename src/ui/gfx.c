/* VeedPack: text and boxes */
#include "gfx.h"

static inline u16 blend(u32 under, u32 over, u32 a)         /* a: 0..32, both colours spread to 0x07E0F81F */
{
    under = (under | under << 16) & 0x07E0F81F;
    under += (over - under) * a >> 5;
    under &= 0x07E0F81F;
    return under | under >> 16;
}

u16 mix(u16 a, u16 b, u32 t) { return blend(a, (b | b << 16) & 0x07E0F81F, t); }

static void put(u16 *pic, s32 x, s32 y, const struct font *f, u32 which, u16 color)
{
    const struct glyph *g = f->g + which;
    const u8 *d = f->dots + g->at;
    u32 stride = (g->w + 1) >> 1, wide = (color | color << 16) & 0x07E0F81F;
    s32 i, j, from = 0, to = g->w;
    x += g->x;
    y += g->y;
    if (x < 0) from = -x;
    if (x + to > W) to = W - x;
    for (j = 0; j < g->h; j++, d += stride) {
        u16 *p = pic + (y + j) * W + x;
        if (y + j < 0 || y + j >= H) continue;
        for (i = from; i < to; i++) {
            u32 a = d[i >> 1];
            a = i & 1 ? a & 15 : a >> 4;
            if (a == 15) p[i] = color;
            else if (a) p[i] = blend(p[i], wide, a * 2 + 1);
        }
    }
}

/* The next character of a UTF-8 text. Letters with accents become plain ones, whatever else is not in our fonts a question mark */
static u32 letter(const char **s)
{
    static const char plain[] = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYTsaaaaaaaceeeeiiiidnooooo/ouuuuyty";                  /* U+00C0 ... U+00FF */
    u32 c = (u8)*(*s)++, v;
    if (c < 0xC0) return c;
    v = c < 0xE0 ? (c & 31) << 6 | (**s & 63) : 0;
    while ((**s & 0xC0) == 0x80) (*s)++;
    return v >= 0xC0 && v < 0x100 ? (u8)plain[v - 0xC0] : '?';
}

s32 text(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color)
{
    while (*s) {
        u32 c = letter(&s) - f->first;
        if (c >= f->count) c = '?' - f->first;
        if (pic) put(pic, x, y, f, c, color);
        x += f->g[c].adv;
    }
    return x;
}

s32 text_width(const char *s, const struct font *f) { return text(0, 0, 0, s, f, 0); }
void text_right(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color) { text(pic, x - text_width(s, f), y, s, f, color); }
void text_center(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color) { text(pic, x - text_width(s, f) / 2, y, s, f, color); }
void symbol(u16 *pic, s32 x, s32 y, u32 which, u16 color) { put(pic, x, y, SYMBOLS, which, color); }

static u32 clip_box(s32 *x, s32 *y, s32 *w, s32 *h)
{
    if (*x < 0) { *w += *x; *x = 0; }
    if (*y < 0) { *h += *y; *y = 0; }
    if (*x + *w > W) *w = W - *x;
    if (*y + *h > H) *h = H - *y;
    return *w > 0 && *h > 0;
}

void box(u16 *pic, s32 x, s32 y, s32 w, s32 h, u16 color)
{
    u32 c2 = color | color << 16;
    if (!clip_box(&x, &y, &w, &h)) return;
    for (pic += y * W + x; h; h--, pic += W) {
        u16 *p = pic, *end = pic + w;
        if ((u32)p & 2) *p++ = color;
        for (; p + 1 < end; p += 2) *(u32 *)p = c2;
        if (p < end) *p = color;
    }
}

void shade(u16 *pic, s32 x, s32 y, s32 w, s32 h, u32 n)
{
    if (!clip_box(&x, &y, &w, &h)) return;
    x &= ~1;
    w = (w + 1) >> 1;
    for (pic += y * W + x; h; h--, pic += W) {
        u32 *p = (u32 *)pic, *end = p + w;
        if (n == 1) for (; p < end; p++) *p = *p >> 1 & 0x7BEF7BEF;
        else for (; p < end; p++) *p = *p >> 2 & 0x39E739E7;
    }
}

void frame(u16 *pic, s32 x, s32 y, s32 w, s32 h, s32 t, u16 c)
{
    box(pic, x, y, w, t, c);
    box(pic, x, y + h - t, w, t, c);
    box(pic, x, y + t, t, h - 2 * t, c);
    box(pic, x + w - t, y + t, t, h - 2 * t, c);
}

void battery(u16 *pic, s32 x, s32 y, u32 level, u16 c)
{
    u32 i;
    frame(pic, x, y, 23, 12, 1, c);
    box(pic, x + 23, y + 4, 2, 4, c);
    for (i = 0; i < level && i < 4; i++) box(pic, x + 3 + i * 5 - (i > 2), y + 3, 4, 6, level == 1 ? RED : c);
}

void clear(u16 *pic) { fill_words(pic, 0, W * H * 2); }
