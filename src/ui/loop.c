/* VeedPack: one idea, a camera that films its own screen. Every picture is the one before - farther away,
 * turned, darker and redder - with something new on top. */
#include "gfx.h"

#define AGE(c) ((c) - (((c) >> 4 & 0x08000800) + ((c) >> 2 & 0x01E001E0) + ((c) >> 1 & 0x000F000F) + ((c) >> 3 & 0x00030003)))

/* src seen from farther away (scale > 65536) and turned around the point x, y */
void feed(u16 *pic, const u16 *src, u32 angle, s32 scale, s32 x, s32 y)
{
    s32 a = (scale >> 4) * icos(angle) >> 10, b = (scale >> 4) * isin(angle) >> 10, j;
    s32 u0 = (x << 16) - a * x - b * y, v0 = (y << 16) + b * x - a * y;
    for (j = 0; j < H; j++) {
        u32 *p = (u32 *)(pic + j * W), *end = p + W / 2;
        s32 u = u0 + b * j, v = v0 + a * j;
        for (; p < end; p++) {
            u32 c = 0;
            if ((u32)u < W << 16 && (u32)v < H << 16) c = src[(v >> 16) * W + (u >> 16)];
            u += a; v -= b;
            if ((u32)u < W << 16 && (u32)v < H << 16) c |= src[(v >> 16) * W + (u >> 16)] << 16;
            u += a; v -= b;
            *p = AGE(c);
        }
    }
}

/* The picture src in a small window, turned and scaled. The mean of four dots keeps the letters readable. */
void aged_window(u16 *pic, s32 x, s32 y, s32 w, s32 h, const u16 *src, u32 angle, s32 scale, s32 dx, s32 dy)
{
    s32 a = (scale >> 4) * icos(angle) >> 10, b = (scale >> 4) * isin(angle) >> 10, i, j;
    s32 u0 = (W / 2 << 16) + dx - a * (w / 2) - b * (h / 2), v0 = (H / 2 << 16) + dy + b * (w / 2) - a * (h / 2);
    for (j = 0; j < h; j++) {
        u16 *p = pic + (y + j) * W + x;
        s32 u = u0 + b * j, v = v0 + a * j;
        for (i = 0; i < w; i++, u += a, v -= b) {
            u32 s = 0, c;
            if ((u32)u < (W - 1) << 16 && (u32)v < (H - 1) << 16) {
                const u16 *q = src + (v >> 16) * W + (u >> 16);
                c = q[0]; s = (c | c << 16) & 0x07E0F81F;
                c = q[1]; s += (c | c << 16) & 0x07E0F81F;
                c = q[W]; s += (c | c << 16) & 0x07E0F81F;
                c = q[W + 1]; s += (c | c << 16) & 0x07E0F81F;
                s = s >> 2 & 0x07E0F81F;
                s |= s >> 16;
            }
            c = s & 0xFFFF;
            p[i] = AGE(c);
        }
    }
}

/* a symbol or letter in any size around the point x, y; size 256 = as drawn */
void glyph_scaled(u16 *pic, s32 x, s32 y, const struct font *f, u32 which, u32 size, u16 color)
{
    const struct glyph *g = f->g + which;
    const u8 *dots = f->dots + g->at;
    u32 stride = (g->w + 1) >> 1, step = 0x1000000 / size;
    s32 w = g->w * size >> 8, h = g->h * size >> 8, i, j;
    x -= w / 2;
    y -= h / 2;
    for (j = y < 0 ? -y : 0; j < h && y + j < H; j++) {
        const u8 *line = dots + (j * step >> 16) * stride;
        u16 *p = pic + (y + j) * W + x;
        for (i = x < 0 ? -x : 0; i < w && x + i < W; i++) {
            u32 k = i * step >> 16, c = line[k >> 1];
            c = k & 1 ? c & 15 : c >> 4;
            if (c == 15) p[i] = color; else if (c) p[i] = mix(p[i], color, c * 2 + 1);
        }
    }
}
