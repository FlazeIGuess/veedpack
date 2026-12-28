/* VeedPack: long and short names of files. Outside UTF-8, on the disk UTF-16 (long) or 8 + 3 capital letters (short). See fat.h */
#include "fat.h"

/* one character; *s moves behind it; NOWHERE = this is not UTF-8. Single surrogates are accepted, because names on cards may contain them */
static u32 from_utf8(const char **s)
{
    static const u32 least[] = { 0, 0x80, 0x800, 0x10000 };
    const u8 *p = (const u8 *)*s;
    u32 c = *p++, i, more = c < 0x80 ? 0 : c < 0xE0 ? 1 : c < 0xF0 ? 2 : 3;
    if (more) {
        if (c < 0xC0 || c > 0xF7) return NOWHERE;
        c &= 0x3F >> more;
    }
    for (i = 0; i < more; i++, p++) {
        if ((*p & 0xC0) != 0x80) return NOWHERE;
        c = c << 6 | (*p & 0x3F);
    }
    *s = (const char *)p;
    return c < least[more] || c > 0x10FFFF ? NOWHERE : c;
}

static bool slash(char c) { return c == '/' || c == '\\'; }

int name_from_path(struct volume *v, const char **path)
{
    const char *p = *path;
    u32 n = 0;
    while (slash(*p)) p++;
    while (*p && !slash(*p)) {
        u32 c = from_utf8(&p);
        if (c == NOWHERE || n + (c > 0xFFFF) >= NAME_UNITS) return E_BAD_DATA;
        if (c > 0xFFFF) {
            v->wanted[n++] = 0xD7C0 + (c >> 10);
            c = 0xDC00 | (c & 0x3FF);
        }
        v->wanted[n++] = c;
    }
    v->wanted[n] = 0;
    while (slash(*p)) p++;
    *path = p;
    if (v->wanted[0] == '.' && (n == 1 || (n == 2 && v->wanted[1] == '.'))) return E_BAD_DATA;      /* nobody shall remove ".." */
    return n;
}

bool name_to_utf8(const u16 *name, char *out, u32 size)
{
    while (*name) {
        u32 c = *name++, more, i;
        if (c < ' ' || c == '/' || c == '\\') return false;
        if (c - 0xD800 < 0x400 && (u32)*name - 0xDC00 < 0x400) c = 0x10000 + ((c & 0x3FF) << 10) + (*name++ & 0x3FF);
        more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
        if (size < more + 2) return false;
        size -= more + 1;
        *out++ = more ? (0xFF80 >> more & 0xFF) | c >> 6 * more : c;
        for (i = more; i--; ) *out++ = 0x80 | (c >> 6 * i & 0x3F);
    }
    *out = 0;
    return true;
}

static u32 upper(u32 c)
{
    if (c - 'a' < 26 || (c - 0xE0 < 31 && c != 0xF7)) return c - 32;
    if (c - 0x3B1 < 25) return c == 0x3C2 ? 0x3A3 : c - 32; /* Greek */
    if (c - 0x430 < 32) return c - 32;                      /* Cyrillic */
    if (c - 0x450 < 16) return c - 80;
    return c == 0xFF ? 0x178 : c;
}

bool name_same(const u16 *a, const u16 *b)
{
    while (*a && upper(*a) == upper(*b)) a++, b++;
    return !*a && !*b;
}

static bool one_of(u32 c, const char *s)
{
    while (*s && c != (u8)*s) s++;
    return *s;
}

bool name_allowed(const u16 *name)
{
    u32 last = '.';
    for (; *name; name++) {
        last = *name;
        if (last < ' ' || last >= 0xFFFE || one_of(last, "\"*/:<>?\\|")) return false;
    }
    return last != '.' && last != ' ';                      /* a PC cannot open such a file */
}

/* ---- short names: 11 bytes, filled up with spaces, without the dot ---- */

u8 name_sum(const u8 *s)
{
    u32 i, sum = 0;
    for (i = 0; i < 11; i++) sum = ((sum << 7 | sum >> 1) + s[i]) & 0xFF;
    return sum;
}

static u32 plain_part(const u8 *s, u32 n, bool lower, u16 *out)
{
    u32 i;
    while (n && s[n - 1] == ' ') n--;
    for (i = 0; i < n; i++) {
        u32 c = s[i];
        out[i] = c < ' ' || c > '~' || slash(c) ? '?' : lower && c - 'A' < 26 ? c + 32 : c;                 /* above '~' it depends on a code page that nobody knows */
    }
    return n;
}

void name_from_short(const u8 *e, u16 *out)
{
    u32 n = plain_part(e, 8, e[12] & 8, out), more = plain_part(e + 8, 3, e[12] & 16, out + n + 1);
    if (more) {
        out[n] = '.';
        n += more + 1;
    }
    if (!n) out[n++] = '?';
    out[n] = 0;
}

int name_make_short(const u16 *name, u8 *out)
{
    u32 i, n = 0, room = 8, dot = 0;
    int kind = SHORT_EXACT;
    memset(out, ' ', 11);
    for (; *name == '.' || *name == ' '; name++) kind = SHORT_NUMBER;
    for (i = 0; name[i]; i++) if (name[i] == '.') dot = i;
    for (i = 0; name[i]; i++) {
        u32 c = upper(name[i]);
        if (i == dot && i) { n = 8; room = 11; continue; }
        if (n == room || c == ' ' || c == '.') { kind = SHORT_NUMBER; continue; }
        if (c - 'A' >= 26 && c - '0' >= 10 && !one_of(c, "$%'-_@~`!(){}^#&")) { c = '_'; kind = SHORT_NUMBER; }
        if (c != name[i] && kind == SHORT_EXACT) kind = SHORT_OTHER_CASE;
        out[n++] = c;
    }
    return kind;
}

void name_number(const u8 *plain, u32 number, u8 *out)
{
    u8 digits[10];
    u32 i = 0, n = 0;
    do digits[n++] = '0' + number % 10; while (number /= 10);
    memcpy(out, plain, 11);
    while (i < 7 - n && out[i] != ' ') i++;
    out[i++] = '~';
    while (n) out[i++] = digits[--n];
    while (i < 8) out[i++] = ' ';
}

u32 name_get_number(const u8 *s)
{
    u32 i = 8, n = 0, unit = 1;
    while (i && s[i - 1] == ' ') i--;
    for (; i && s[i - 1] - '0' < 10u; i--, unit *= 10) n += (s[i - 1] - '0') * unit;
    return i && s[i - 1] == '~' ? n : 0;
}
