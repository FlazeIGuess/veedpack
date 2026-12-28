/* VeedPack: drawing into a 320 x 240 RGB565 picture */
#ifndef VEEDPACK_GFX_H
#define VEEDPACK_GFX_H
#include "../drivers/drv.h"

#define W LCD_W
#define H LCD_H
#define ABS(x) ((x) < 0 ? -(x) : (x))
#define RGB(r, g, b) ((u16)(((r) & 0xF8) << 8 | ((g) & 0xFC) << 3 | (b) >> 3))

struct glyph { u16 at; u8 adv; s8 x, y; u8 w, h; };         /* at: offset in the dots of its font, 4 bits per dot */
struct font { const struct glyph *g; const u8 *dots; u8 first, count, line; };      /* only those that a program uses become part of it */
extern const struct font font_small, font_medium, font_large, font_numbers, font_symbols, font_wordmark;
#define SMALL (&font_small)
#define MEDIUM (&font_medium)
#define LARGE (&font_large)
#define NUMBERS (&font_numbers)                             /* only digits, point and colon */
#define SYMBOLS (&font_symbols)
#define WORDMARK (&font_wordmark)                           /* one single glyph */
enum { SY_CAMERA, SY_VIDEO, SY_CARD, SY_LAMP, SY_MIC, SY_LEFT, SY_RIGHT, SY_DOT, SY_LOCK };
#define MIDDOT "\x7F"
#define DEGREE "\x80"
#define TIMES "\x81"
#define DIVIDE "\x82"

/* Colours: every copy in a video feedback loop is darker and redder than the one before. */
#define BLACK 0
#define WHITE 0xFFFF
#define AMBER 0xFE08
#define ORANGE 0xFBC5
#define RED 0xDA05
#define EMBER 0x7A04                                        /* hints and frames */

s32 text(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color);                   /* returns the x behind the text */
s32 text_width(const char *s, const struct font *f);
void text_right(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color);            /* x: right edge */
void text_center(u16 *pic, s32 x, s32 y, const char *s, const struct font *f, u16 color);
void symbol(u16 *pic, s32 x, s32 y, u32 which, u16 color);
void box(u16 *pic, s32 x, s32 y, s32 w, s32 h, u16 color);
void shade(u16 *pic, s32 x, s32 y, s32 w, s32 h, u32 halvings);                 /* 1: half as bright, 2: a quarter */
void frame(u16 *pic, s32 x, s32 y, s32 w, s32 h, s32 thick, u16 color);
void battery(u16 *pic, s32 x, s32 y, u32 level, u16 color);                     /* 26 x 12 */
void clear(u16 *pic);
u16 mix(u16 a, u16 b, u32 t);                               /* t = 0: a ... 32: b */
/* loop.c: shows the picture src in a rectangle, turned and scaled, every dot aged by one generation */
void aged_window(u16 *pic, s32 x, s32 y, s32 w, s32 h, const u16 *src, u32 angle, s32 scale, s32 dx, s32 dy);
/* loop.c: the next generation of the picture src: seen from farther away (scale > 65536), turned around x, y */
void feed(u16 *pic, const u16 *src, u32 angle, s32 scale, s32 x, s32 y);
void glyph_scaled(u16 *pic, s32 x, s32 y, const struct font *f, u32 which, u32 size, u16 color);    /* centre x, y; size 256 = as drawn */
/* maths.c */
s32 isin(u32 angle);                                        /* angle 0..65535 = full circle, result -16384..16384 */
#define icos(a) isin((a) + 16384)
u32 hsv(u32 hue, u32 sat, u32 val);                         /* all 0..255, result 0xRRGGBB */
u16 rgb565(u32 rgb);
u32 rnd(void);
/* fast.S */
void copy_words(void *to, const void *from, u32 bytes);     /* both word aligned, multiple of 32 bytes */
void fill_words(void *to, u32 value, u32 bytes);
#endif
