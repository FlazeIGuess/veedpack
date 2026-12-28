/* VeedPack: small library, and the functions the compiler expects to exist */
#include "internal.h"

/* ---------------------------------------------------------------- memory: pictures and files are large and aligned, that has to be fast */

void *memcpy(void *to, const void *from, size_t n)
{
    u8 *d = to;
    const u8 *s = from;
    u32 big;
    if (n >= 16 && !(((u32)d ^ (u32)s) & 3)) {
        for (; (u32)d & 3; n--) *d++ = *s++;
        if ((big = n & ~31)) { copy_words(d, s, big); d += big; s += big; n -= big; }
        for (; n >= 4; n -= 4, d += 4, s += 4) *(u32 *)d = *(const u32 *)s;
    }
    while (n--) *d++ = *s++;
    return to;
}

void *memmove(void *to, const void *from, size_t n)
{
    size_t gap = (u32)to - (u32)from;                       /* very large if the target is below: then memcpy is right, it works upwards */
    u8 *d = to;
    const u8 *s = from;
    if (gap >= n) return memcpy(to, from, n);
    if (gap >= 32) {                                        /* from the end in pieces that do not overlap themselves */
        while (n > gap) { n -= gap; memcpy(d + n, s + n, gap); }
        return memcpy(to, from, n);
    }
    while (n && (u32)(d + n) & 3) { n--; d[n] = s[n]; }
    if (!(gap & 3)) while (n >= 4) { n -= 4; *(u32 *)(d + n) = *(const u32 *)(s + n); }
    while (n--) d[n] = s[n];
    return to;
}

void *memset(void *to, int value, size_t n)
{
    u8 *d = to;
    u32 v = (u8)value * 0x01010101u, big;
    if (n >= 16) {
        for (; (u32)d & 3; n--) *d++ = v;
        if ((big = n & ~31)) { fill_words(d, v, big); d += big; n -= big; }
        for (; n >= 4; n -= 4, d += 4) *(u32 *)d = v;
    }
    while (n--) *d++ = v;
    return to;
}

int memcmp(const void *a, const void *b, size_t n)
{
    const u8 *x = a, *y = b;
    if (!(((u32)x | (u32)y) & 3)) for (; n >= 4 && *(const u32 *)x == *(const u32 *)y; n -= 4) x += 4, y += 4;
    for (; n; n--, x++, y++) if (*x != *y) return *x - *y;
    return 0;
}

/* the compiler uses these names; the 4 and 8 stand for alignment */
#define SAME_AS(f) __attribute__((alias(f)))
void *__aeabi_memcpy(void *, const void *, size_t) SAME_AS("memcpy");
void *__aeabi_memcpy4(void *, const void *, size_t) SAME_AS("memcpy");
void *__aeabi_memcpy8(void *, const void *, size_t) SAME_AS("memcpy");
void *__aeabi_memmove(void *, const void *, size_t) SAME_AS("memmove");
void *__aeabi_memmove4(void *, const void *, size_t) SAME_AS("memmove");
void *__aeabi_memmove8(void *, const void *, size_t) SAME_AS("memmove");
void __aeabi_memset(void *to, size_t n, int value) { memset(to, value, n); }
void __aeabi_memset4(void *, size_t, int) SAME_AS("__aeabi_memset");
void __aeabi_memset8(void *, size_t, int) SAME_AS("__aeabi_memset");
void __aeabi_memclr(void *to, size_t n) { memset(to, 0, n); }
void __aeabi_memclr4(void *, size_t) SAME_AS("__aeabi_memclr");
void __aeabi_memclr8(void *, size_t) SAME_AS("__aeabi_memclr");

/* ---------------------------------------------------------------- 64 bit division */

__attribute__((used)) static u64 divide(u64 n, u64 d, u64 *rest)
{
    u64 q = 0, bit = 1;
    if (!d) { *rest = n; return ~0ull; }                    /* like the 32 bit division in fast.S */
    if (!((n | d) >> 32)) {
        q = (u32)n / (u32)d;
        *rest = (u32)n - (u32)q * (u32)d;
        return q;
    }
    for (; d < n && !(d >> 63); d <<= 1) bit <<= 1;         /* the divisor moves up until it is larger than the rest */
    for (; bit; bit >>= 1, d >>= 1) if (n >= d) { n -= d; q |= bit; }
    *rest = n;
    return q;
}

__attribute__((used)) static s64 divide_signed(s64 n, s64 d, s64 *rest)
{
    u64 r, q = divide(n < 0 ? -(u64)n : (u64)n, d < 0 ? -(u64)d : (u64)d, &r);
    *rest = n < 0 ? -r : r;                                 /* the rest has the sign of the dividend */
    return (n < 0) != (d < 0) ? -q : q;
}

/* These return two numbers, quotient in r0, r1 and rest in r2, r3. C has no way to say that */
#define RETURNS_BOTH(f) __asm__("push {r4, lr}\n\tsub sp, sp, #16\n\tadd r4, sp, #8\n\tstr r4, [sp]\n\tbl " f "\n\tldmia r4, {r2, r3}\n\tadd sp, sp, #16\n\tpop {r4, lr}\n\tbx lr")
__attribute__((naked)) void __aeabi_uldivmod(void) { RETURNS_BOTH("divide"); }
__attribute__((naked)) void __aeabi_ldivmod(void) { RETURNS_BOTH("divide_signed"); }

/* ---------------------------------------------------------------- text */

size_t strlen(const char *s)
{
    const char *p = s;
    while (*p) p++;
    return p - s;
}

int strcmp(const char *a, const char *b)
{
    while (*a && *a == *b) a++, b++;
    return (u8)*a - (u8)*b;
}

struct output { char *to; u32 size, n; };
static void put(struct output *o, char c) { if (o->n + 1 < o->size) o->to[o->n++] = c; }

static const char *digits(char *end, u32 v, u32 base)       /* writes backwards */
{
    *--end = 0;
    do *--end = "0123456789abcdef"[v % base]; while (v /= base);
    return end;
}

int fmt_list(char *out, u32 size, const char *f, va_list a)
{
    struct output o = { out, size, 0 };
    char number[12], sign, fill;
    const char *s;
    for (; *f; f++) {
        s32 width = 0, v;
        bool left = false;
        if (*f != '%') { put(&o, *f); continue; }
        if (*++f == '-') { left = true; f++; }
        fill = *f == '0' && !left ? '0' : ' ';
        while (*f >= '0' && *f <= '9') width = width * 10 + *f++ - '0';
        sign = 0;
        switch (*f) {
        case 'd':
            v = va_arg(a, s32);
            if (v < 0) sign = '-';
            s = digits(number + sizeof number, v < 0 ? -(u32)v : (u32)v, 10);
            break;
        case 'u': s = digits(number + sizeof number, va_arg(a, u32), 10); break;
        case 'x': s = digits(number + sizeof number, va_arg(a, u32), 16); break;
        case 'c': number[0] = va_arg(a, int); number[1] = 0; s = number; break;
        case 's': s = va_arg(a, const char *); if (!s) s = "(null)"; break;
        case 0: f--; __attribute__((fallthrough));          /* the text ends behind the % */
        default: s = "%"; break;
        }
        width -= strlen(s) + !!sign;
        if (sign && fill == '0') put(&o, sign);
        if (!left) for (; width > 0; width--) put(&o, fill);
        if (sign && fill == ' ') put(&o, sign);
        while (*s) put(&o, *s++);
        for (; width > 0; width--) put(&o, ' ');
    }
    if (size) out[o.n] = 0;
    return o.n;
}

int fmt(char *out, u32 size, const char *f, ...)
{
    va_list a;
    int n;
    va_start(a, f);
    n = fmt_list(out, size, f, a);
    va_end(a);
    return n;
}

/* ---------------------------------------------------------------- checksum */

u32 crc32(u32 crc, const void *data, u32 bytes)
{
    static u32 table[256];
    const u8 *p = data;
    u32 i, k, c;
    if (!table[255]) for (i = 0; i < 256; i++) {            /* two threads at the same time do no harm, they write the same */
        for (c = i, k = 0; k < 8; k++) c = c & 1 ? c >> 1 ^ 0xEDB88320 : c >> 1;
        table[i] = c;
    }
    for (crc = ~crc; bytes; bytes--) crc = table[(crc ^ *p++) & 255] ^ crc >> 8;
    return ~crc;
}
