/* The calculator and the calendar without screen and kernel; test_tools.py types and compares */
#include "../src/ui/tools.c"

#define MAIL REG(0xC0290000)                                /* reads the next order, takes the answer */
enum { END, KEY, SHOW, WEEKDAY, DAYS };

u16 *last;
enum leave leave;
u32 now_ms(void) { return 0; }
u32 key(u32 wait) { (void)wait; return GONE; }
u32 page_key(u32 wait) { (void)wait; return GONE; }
u16 *page(u32 pause) { (void)pause; return 0; }
u16 *picture(void) { return 0; }
void show(u16 *p) { (void)p; }
void wake(void) {}
void busy(void) {}
u32 moved(u32 k, u32 i, u32 n) { (void)k; (void)n; return i; }
void head(u16 *p, const char *t, u32 i, u32 n) { (void)p; (void)t; (void)i; (void)n; }
void foot(u16 *p, const char *s) { (void)p; (void)s; }
s32 text(u16 *p, s32 x, s32 y, const char *s, const struct font *f, u16 c) { (void)p; (void)y; (void)s; (void)f; (void)c; return x; }
void text_right(u16 *p, s32 x, s32 y, const char *s, const struct font *f, u16 c) { text(p, x, y, s, f, c); }
void text_center(u16 *p, s32 x, s32 y, const char *s, const struct font *f, u16 c) { text(p, x, y, s, f, c); }
void box(u16 *p, s32 x, s32 y, s32 w, s32 h, u16 c) { (void)p; (void)x; (void)y; (void)w; (void)h; (void)c; }
void feed(u16 *p, const u16 *s, u32 a, s32 z, s32 x, s32 y) { (void)p; (void)s; (void)a; (void)z; (void)x; (void)y; }
s32 isin(u32 a) { return a; }
const struct font font_small, font_medium, font_large, font_numbers;
void rtc_get(struct date *d) { (void)d; }
size_t strlen(const char *s) { u32 n = 0; while (s[n]) n++; return n; }
int fmt(char *out, u32 size, const char *f, ...)            /* only "%s%u" is used here */
{
    char d[12], *o = out;
    const char *s;
    u32 v, n = 0;
    va_list a;
    (void)size;
    va_start(a, f);
    for (s = va_arg(a, const char *); *s; ) *o++ = *s++;
    v = va_arg(a, u32);
    va_end(a);
    do d[n++] = '0' + v % 10; while (v /= 10);
    while (n) *o++ = d[--n];
    *o = 0;
    return o - out;
}

void test(void)
{
    char s[24];
    for (;;) {
        u32 order = MAIL, i;
        if (order >> 24 == KEY) calc_key(order & 255);
        if (order >> 24 == SHOW) {
            if (calc.error) MAIL = '!';
            else for (number_text(s, sizeof s, &calc.shown), i = 0; s[i]; i++) MAIL = s[i];
            MAIL = 0;
        }
        if (order >> 24 == WEEKDAY) MAIL = weekday(2000 + (order >> 16 & 255), order >> 8 & 255, order & 255);
        if (order >> 24 == DAYS) MAIL = month_days(2000 + (order >> 16 & 255), order >> 8 & 255);
        if (order == END) for (;;) ;
    }
}
__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0x100000\n b test\n .ltorg"); }
