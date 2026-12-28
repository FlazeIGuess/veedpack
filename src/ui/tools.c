/* VeedPack: stopwatch, countdown, calculator, calendar */
#include "ui.h"
#include "../services/audio.h"

/* ---------------------------------------------------------------- stopwatch */

#define LAPS 5

static struct { bool on; u32 start, kept, lap[LAPS], laps; } watch;                 /* goes on while other programs run */

static u32 watch_ms(void) { return watch.kept + (watch.on ? now_ms() - watch.start : 0); }

static void watch_text(char *s, u32 size, u32 ms) { fmt(s, size, "%u:%02u.%u", ms / 60000, ms / 1000 % 60, ms / 100 % 10); }

static void watch_draw(u16 *p)
{
    static const u16 colour[LAPS] = { WHITE, AMBER, ORANGE, RED, EMBER };             /* like the copies in the loop: the older, the redder */
    char s[24];
    u32 i, n = MIN(watch.laps, LAPS);
    head(p, "Stopwatch", 0, 0);
    watch_text(s, sizeof s, watch_ms());
    text_center(p, 160, n ? 24 : 62, s, NUMBERS, WHITE);
    for (i = 0; i < n; i++) {
        s32 y = 108 + i * 20;
        fmt(s, sizeof s, "Lap %u", watch.laps - i);
        text(p, 82, y, s, MEDIUM, colour[i]);
        watch_text(s, sizeof s, watch.lap[i]);
        text_right(p, 238, y, s, MEDIUM, colour[i]);
    }
    foot(p, watch.on ? "OK: stop    RIGHT: lap" : watch.kept ? "OK: go on    LEFT: back to zero" : "OK: start");
}

void stopwatch(void)
{
    for (;;) {
        u32 k = page_key(10), i;
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
        if (watch.on) busy();
        if (k == (KEY_PRESS | KEY_OK)) {                                            /* the press counts, not the release */
            if (watch.on) watch.kept = watch_ms(); else watch.start = now_ms();
            watch.on = !watch.on;
        }
        if (k == (KEY_PRESS | KEY_RIGHT) && watch.on) {
            for (i = LAPS - 1; i; i--) watch.lap[i] = watch.lap[i - 1];
            watch.lap[0] = watch_ms();
            watch.laps++;
        }
        if (k == (KEY_PRESS | KEY_LEFT) && !watch.on) watch.kept = watch.laps = 0;
        if (!(p = page(watch.on ? 90 : 500))) continue;
        watch_draw(p);
        show(p);
    }
}

/* ---------------------------------------------------------------- countdown */

static u32 minutes = 5, left_ms = 5 * 60000;

static void time_is_up(void)                                /* flashes until somebody presses a key */
{
    u32 start = now_ms(), sound = start - 1800, k = 0;
    while (!(k & KEY_CLICK) && k != GONE && now_ms() - start < 60000) {
        u32 t = (now_ms() - start) / 10;
        bool bright = t / 25 % 2 == 0;
        u16 *p;
        wake();
        if (now_ms() - sound >= 1800) { audio_signal(SIGNAL_DONE); sound = now_ms(); }
        p = picture();
        if (last) feed(p, last, isin(t * 90) >> 5, 0x11400, 160, 120);
        if (bright) box(p, 0, 84, W, 72, WHITE);
        text_center(p, 160, 104, "Time is up", LARGE, bright ? BLACK : WHITE);
        show(p);
        k = key(5);
    }
}

void countdown(void)
{
    static const u8 steps[] = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30, 40, 45, 50, 60, 75, 90 };
    u32 end = 0, i;                                         /* end: 0 = stands still */
    for (;;) {
        u32 k = page_key(10), s;
        char t[16];
        u16 *p;
        if (end) {
            s32 rest = end - now_ms();
            busy();
            if (rest <= 0) { time_is_up(); end = 0; left_ms = minutes * 60000; if (leave) return; continue; }
            left_ms = rest;
        }
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
        if (k == (KEY_PRESS | KEY_OK)) end = end ? 0 : (now_ms() + left_ms) | 1;
        for (i = 0; i < COUNT(steps) - 1 && steps[i] < minutes; i++) ;
        if (!end && moved(k, i, COUNT(steps)) != i) { minutes = steps[moved(k, i, COUNT(steps))]; left_ms = minutes * 60000; }
        if (!(p = page(end ? 240 : 500))) continue;
        head(p, "Countdown", 0, 0);
        s = (left_ms + 999) / 1000;
        fmt(t, sizeof t, "%u:%02u", s / 60, s % 60);
        text_center(p, 160, 62, t, NUMBERS, WHITE);
        box(p, 14, 170, 292, 10, EMBER);
        box(p, 14, 170, (left_ms / 60) * 292 / (minutes * 1000), 10, end ? AMBER : ORANGE);
        foot(p, end ? "OK: pause" : left_ms < minutes * 60000 ? "OK: go on    LEFT/RIGHT: new" : "LEFT/RIGHT: minutes    OK: start");
        show(p);
    }
}

/* ---------------------------------------------------------------- calculator */

/* Numbers have up to 9 digits and a decimal point: digits / 10^places. So 0.1 + 0.2 is really 0.3. */
#define DIGITS 1000000000
struct number { s64 digits; s32 places; };

static u64 divide(u64 a, u64 b, u64 *rest)                  /* the processor cannot do it, and nobody waits for it here */
{
    u64 q = 0, r = 0;
    s32 i;
    for (i = 63; i >= 0; i--) {
        r = r << 1 | (a >> i & 1);
        if (r >= b) { r -= b; q |= 1ull << i; }
    }
    *rest = r;
    return q;
}

static bool fit(struct number *n, s64 digits, s32 places)   /* rounds to 9 digits; false = too large */
{
    bool minus = digits < 0;
    u64 d = minus ? -digits : digits, cut = 1, rest;
    for (; places < 0; places++) if ((d *= 10) >= DIGITS) return false;
    for (; places && (places > 8 || divide(d, cut, &rest) >= DIGITS); places--) cut *= 10;
    d = divide(d + cut / 2, cut, &rest);                    /* rounded once, not digit by digit */
    if (d >= DIGITS) {
        if (!places) return false;
        d = DIGITS / 10;
        places--;
    }
    while (places) {
        u64 shorter = divide(d, 10, &rest);
        if (rest) break;
        d = shorter;
        places--;
    }
    *n = (struct number){ minus ? -(s64)d : (s64)d, places };
    return true;
}

static s64 power10(s32 n) { s64 r = 1; while (n--) r *= 10; return r; }

static bool calculate(struct number *a, char op, const struct number *b)            /* a = a op b; false = no result */
{
    s32 places = MAX(a->places, b->places);
    u64 q, rest;
    switch (op) {
    case '+': case '-': {
        s64 x = a->digits * power10(places - a->places), y = b->digits * power10(places - b->places);
        return fit(a, op == '+' ? x + y : x - y, places);
    }
    case '*': return fit(a, a->digits * b->digits, a->places + b->places);
    case '/':
        if (!b->digits) return false;
        q = ABS(a->digits);
        for (places = a->places + 9 - b->places; q && q < DIGITS / 10; places++) q *= 10;        /* all digits of the result count */
        q = divide(q * DIGITS, ABS(b->digits), &rest);
        if (q < DIGITS && places <= 8 && rest * 2 >= (u64)ABS(b->digits)) q++;       /* otherwise fit rounds */
        return fit(a, (a->digits < 0) != (b->digits < 0) ? -(s64)q : (s64)q, places);
    }
    *a = *b;
    return true;
}

static void number_text(char *s, u32 size, const struct number *n)           /* at most 12 characters */
{
    u32 scale = power10(n->places), d = ABS(n->digits), i;
    fmt(s, size, "%s%u", n->digits < 0 ? "-" : "", d / scale);
    if (!n->places) return;
    i = strlen(s);
    s[i++] = '.';
    for (d %= scale; scale > 1; d %= scale) { scale /= 10; s[i++] = '0' + d / scale; }
    s[i] = 0;
}

static struct {
    struct number shown, first;                             /* what is in the display, what was there before the sign */
    char op;                                                /* + - * / or 0 */
    s32 typed_places;                                       /* -1 = no point typed yet */
    bool typing, error;
} calc = { .typed_places = -1 };

static void calc_key(char c)
{
    if (calc.error && c != 'C') return;
    if ((c >= '0' && c <= '9') || c == '.') {
        if (!calc.typing) { calc.shown = (struct number){ 0, 0 }; calc.typed_places = -1; calc.typing = true; }
        if (c == '.') { if (calc.typed_places < 0) calc.typed_places = 0; return; }
        if (ABS(calc.shown.digits) >= DIGITS / 10 || calc.typed_places >= 8) return;
        calc.shown.digits = calc.shown.digits * 10 + (calc.shown.digits < 0 ? '0' - c : c - '0');
        if (calc.typed_places >= 0) calc.shown.places = ++calc.typed_places;
        return;
    }
    switch (c) {
    case 'C': calc.shown = calc.first = (struct number){ 0, 0 }; calc.op = 0; calc.error = calc.typing = false; calc.typed_places = -1; return;
    case '<':                                               /* takes back the last digit */
        if (!calc.typing) return;
        if (calc.typed_places == 0) { calc.typed_places = -1; return; }
        calc.shown.digits = (s32)calc.shown.digits / 10;
        if (calc.typed_places > 0) calc.shown.places = --calc.typed_places;
        return;
    case 'n': calc.shown.digits = -calc.shown.digits; return;
    case '%': {                                             /* 50 + 10 % = 55, but 50 * 10 % = 5 */
        const struct number hundred = { 100, 0 };
        if (calc.op == '+' || calc.op == '-') calc.error = !calculate(&calc.shown, '*', &calc.first);
        calc.error |= !calculate(&calc.shown, '/', &hundred);
        calc.typing = false;
        return;
    }
    }
    if (calc.op && (calc.typing || c == '=')) {             /* + - * / = first finish what is still open */
        struct number r = calc.first;
        calc.error = !calculate(&r, calc.op, &calc.shown);
        calc.shown = r;
    }
    calc.first = calc.shown;
    calc.op = c == '=' ? 0 : c;
    calc.typing = false;
}

void calculator(void)
{
    static const char keys[] = "789/C456*<123-%0.n+=";
    static u32 at;
    for (;;) {
        u32 k = page_key(20), i;
        char s[24];
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
        if (k == (KEY_PRESS | KEY_OK)) calc_key(keys[at]);
        if (k == (KEY_CLICK | KEY_PROJECTOR)) at = (at + 5) % 20;
        at = moved(k, at, 20);
        if (!(p = page(500))) continue;
        if (calc.error) fmt(s, sizeof s, "not possible");
        else number_text(s, sizeof s, &calc.shown);
        if (!calc.error && calc.typing && calc.typed_places == 0) { i = strlen(s); s[i] = '.'; s[i + 1] = 0; }
        text_right(p, 300, 22, s, LARGE, WHITE);
        if (calc.op) { s[0] = calc.op == '*' ? TIMES[0] : calc.op == '/' ? DIVIDE[0] : calc.op; s[1] = 0; text(p, 20, 22, s, LARGE, AMBER); }
        text(p, 20, 4, "PROJECTOR: next row", SMALL, ORANGE);
        for (i = 0; i < 20; i++) {
            s32 x = 10 + i % 5 * 60, y = 64 + i / 5 * 42;
            char c = keys[i];
            const char *name = c == '*' ? TIMES : c == '/' ? DIVIDE : c == 'n' ? "+/-" : c == '<' ? "del" : 0;
            const struct font *font = c == 'n' || c == '<' ? MEDIUM : LARGE;
            s[0] = c; s[1] = 0;
            if (i == at) box(p, x, y, 60, 40, WHITE);
            text_center(p, x + 30, y + (font == LARGE ? 3 : 10), name ? name : s, font, i == at ? BLACK : c >= '0' && c <= '9' ? WHITE : AMBER);
        }
        show(p);
    }
}

/* ---------------------------------------------------------------- calendar */

u32 month_days(u32 year, u32 month)
{
    static const u8 days[12] = { 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31 };
    return days[month - 1] + (month == 2 && year % 4 == 0);                         /* right from 1901 to 2099 */
}

u32 weekday(u32 year, u32 month, u32 day)                   /* 0 = Monday */
{
    u32 d = (year - 2000) * 365 + (year - 2000 + 3) / 4 + day - 1, m;
    for (m = 1; m < month; m++) d += month_days(year, m);
    return (d + 5) % 7;                                     /* the first day of 2000 was a Saturday */
}

const char *const month_names[12] = { "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December" };

void calendar(void)
{
    static const char *const names[7] = { "Mo", "Tu", "We", "Th", "Fr", "Sa", "Su" };
    struct date now;
    u32 month;                                              /* since January 2000 */
    rtc_get(&now);
    month = (now.year - 2000) * 12 + now.month - 1;
    for (;;) {
        u32 k = page_key(20), year, m, i, first;
        char s[24];
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
        month = moved(k, month, 100 * 12);
        rtc_get(&now);
        if (k == (KEY_CLICK | KEY_OK)) month = (now.year - 2000) * 12 + now.month - 1;
        if (!(p = page(1000))) continue;
        year = 2000 + month / 12;
        m = month % 12 + 1;
        fmt(s, sizeof s, "%s %u", month_names[m - 1], year);
        text(p, 14, 6, s, LARGE, WHITE);
        for (i = 0; i < 7; i++) text_center(p, 34 + i * 42, 44, names[i], SMALL, ORANGE);
        first = weekday(year, m, 1);
        for (i = 0; i < month_days(year, m); i++) {
            u32 at = first + i;
            s32 x = 34 + at % 7 * 42, y = 62 + at / 7 * 29;
            bool today = year == now.year && m == now.month && i + 1 == now.day;
            fmt(s, sizeof s, "%u", i + 1);
            if (today) box(p, x - 20, y, 40, 27, WHITE);
            text_center(p, x, y + 4, s, MEDIUM, today ? BLACK : at % 7 == 6 ? ORANGE : AMBER);
        }
        show(p);
    }
}
