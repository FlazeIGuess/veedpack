/* VeedPack: pictures, keys and lists
 *
 * Idea of the look: in a video feedback loop every copy is darker and redder than the one before. The chosen line is
 * the newest generation (white), its neighbours fade to amber and orange. */
#include "ui.h"
#include "../services/settings.h"

#define MINUTE 60000

/* ---------------------------------------------------------------- pictures */

u16 *last;
static u16 *pictures[2];
static u32 next, key_time, busy_time, fed_time, drawn;

u16 *picture(void)
{
    u32 i;
    if (!pictures[0])
        for (i = 0; i < 2; i++)
            if (!(pictures[i] = mem_alloc(W * H * 2))) panic("no memory for the screen");
    clear(pictures[next]);
    return pictures[next];
}

void show(u16 *p)
{
    lcd_show(p);                                            /* waits until the other one has been sent, so that one is free now */
    last = p;
    next ^= 1;
    drawn = now_ms();
}

u16 *page(u32 pause)
{
    if (!light_get()) return 0;
    if (now_ms() - key_time > 3000 && now_ms() - drawn < pause) return 0;
    return picture();
}

/* ---------------------------------------------------------------- keys */

enum leave leave;
bool needs_cable;
void (*besides)(u32 event);

void wake(void)
{
    key_time = now_ms();
    if (!light_get()) { lcd_sleep(false); light_set(true); }
}

void busy(void) { busy_time = now_ms(); }
bool is_busy(void) { return busy_time && now_ms() - busy_time < 1000; }

static void rest(void)                                      /* nobody touches the camera */
{
    u32 now = now_ms(), off = settings.off_after * MINUTE;
    if (lamp_get() || power_charger()) fed_time = now;
    if (lamp_get()) return;                                 /* a projector is watched, not touched */
    if (settings.dark_after && now - key_time > settings.dark_after * MINUTE && light_get()) { light_set(false); lcd_sleep(true); }
    if (off && now - key_time > off && now - busy_time > off && now - fed_time > off) leave = LEAVE_OFF;
}

u32 key(u32 wait)
{
    static bool swallow;                                    /* the key that switched the screen on does nothing else */
    u32 k;
    if (battery_empty()) leave = LEAVE_OFF;                 /* now a film can still be closed properly */
    if (needs_cable && !power_charger() && !leave) leave = LEAVE_HOME;
    if (leave) return GONE;
    if (!queue_get(&key_queue, &k, wait)) k = 0;
    if (besides) besides(k);
    if (!k) { rest(); return leave ? GONE : 0; }
    if (!light_get()) swallow = true;
    else if (k & KEY_PRESS) swallow = false;
    wake();
    if (k == (KEY_HOLD | KEY_POWER)) { leave = LEAVE_OFF; return GONE; }
    if (swallow) return 0;
    if (k == (KEY_HOLD | KEY_PROJECTOR)) { lamp_set(!lamp_get()); return 0; }
    return k;
}

u32 page_key(u32 wait)
{
    u32 k = key(wait);
    if (k != (KEY_CLICK | KEY_SHUTTER)) return k;
    leave = LEAVE_CAMERA;
    return GONE;
}

/* ---------------------------------------------------------------- lists */

s32 approach(s32 now, s32 goal)
{
    s32 d = goal - now;
    return ABS(d) < 6 ? goal : now + d / 2;
}

static u16 aged(s32 distance)                               /* colour of a line, 256 = one line away from the chosen one */
{
    static const u16 c[] = { WHITE, AMBER, ORANGE, EMBER, BLACK, BLACK };
    u32 d = ABS(distance);
    if (d >= 1024) return BLACK;
    return mix(c[d >> 8], c[(d >> 8) + 1], (d & 255) >> 3);
}

void head(u16 *p, const char *title, u32 i, u32 n)
{
    char s[24];
    text(p, 14, 8, title, MEDIUM, WHITE);
    if (!n) return;
    fmt(s, sizeof s, "%u / %u", i + 1, n);
    text_right(p, 306, 8, s, MEDIUM, AMBER);
}

void foot(u16 *p, const char *s)
{
    bool wide = text_width(s, MEDIUM) > 292;
    text(p, 14, wide ? 216 : 213, s, wide ? SMALL : MEDIUM, WHITE);
}

/* slide: line in the middle * 256, runs after the chosen line; value may be 0 */
void draw_lines(u16 *p, const struct line *l, u32 n, u32 chosen, s32 slide, void (*value)(u32 i, char *out), bool edit)
{
    char s[24];
    u32 i;
    for (i = 0; i < n; i++) {
        s32 d = (s32)i * 256 - slide, a = ABS(d), y = a < 256 ? a * 31 >> 8 : 31 + ((a - 256) * 26 >> 8);
        if (i == chosen || y > 72) continue;
        y = 116 + (d < 0 ? -y : y) - 10;
        text(p, 14, y, l[i].name, MEDIUM, aged(d));
        if (value) { value(i, s); text_right(p, 306, y, s, MEDIUM, aged(d)); }
    }
    box(p, 0, 98, W, 36, WHITE);
    text(p, 14, 100, l[chosen].name, LARGE, BLACK);
    if (value) {
        s32 x = 306, w;
        value(chosen, s);
        w = text_width(s, LARGE);
        if (edit) { symbol(p, x - 7, 110, SY_RIGHT, BLACK); x -= 15; symbol(p, x - w - 15, 110, SY_LEFT, BLACK); }
        text_right(p, x, 100, s, LARGE, BLACK);
    }
}

u32 moved(u32 k, u32 i, u32 n)
{
    if (k == (KEY_PRESS | KEY_LEFT) || k == (KEY_REPEAT | KEY_LEFT)) return i ? i - 1 : n - 1;
    if (k == (KEY_PRESS | KEY_RIGHT) || k == (KEY_REPEAT | KEY_RIGHT)) return i + 1 < n ? i + 1 : 0;
    return i;
}

u32 list(const char *title, const struct line *l, u32 n, u32 *place)
{
    s32 slide = *place * 256;
    for (;;) {
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE) return GONE;
        if (k == (KEY_CLICK | KEY_POWER)) return n;
        if (k == (KEY_CLICK | KEY_OK)) return *place;
        *place = moved(k, *place, n);
        if (!(p = page(500))) continue;
        slide = approach(slide, *place * 256);
        draw_lines(p, l, n, *place, slide, 0, false);
        head(p, title, *place, n);
        if (l[*place].hint) foot(p, l[*place].hint);
        show(p);
    }
}

static void said(u16 *p, const char *title, const char *a, const char *b)
{
    text(p, 14, 14, title, LARGE, WHITE);
    text(p, 14, 58, a, MEDIUM, AMBER);
    text(p, 14, 80, b, MEDIUM, AMBER);
}

/* Two answers, the harmless one is chosen first */
u32 ask(const char *title, const char *a, const char *b, const char *yes)
{
    const char *answer[2] = { "Cancel", yes };
    u32 i = 0;
    for (;;) {
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE) return GONE;
        if (k == (KEY_CLICK | KEY_OK)) return i;
        if (k == (KEY_CLICK | KEY_POWER)) return 0;
        i = moved(k, i, 2);
        if (!(p = page(500))) continue;
        said(p, title, a, b);
        box(p, 0, 122 + i * 36, W, 36, WHITE);
        text(p, 14, 124, answer[0], LARGE, i ? AMBER : BLACK);
        text(p, 14, 160, answer[1], LARGE, i ? BLACK : AMBER);
        foot(p, "Left/right to choose, then OK.");
        show(p);
    }
}

void note(const char *title, const char *a, const char *b)
{
    for (;;) {
        u32 k = page_key(20);
        u16 *p;
        if (k == GONE || k & KEY_CLICK) return;
        if (!(p = page(500))) continue;
        said(p, title, a, b);
        foot(p, "OK");
        show(p);
    }
}

bool fields(const char *title, struct field *a, u32 n, void (*extra)(u16 *p, struct field *a))
{
    u32 at = 0, i;
    for (;;) {
        u32 k = page_key(20);
        char s[24];
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return false;
        if (k == (KEY_CLICK | KEY_OK) && ++at == n) return true;
        a[at].value = a[at].min + moved(k, a[at].value - a[at].min, a[at].max - a[at].min + 1);
        extra(0, a);
        if (!(p = page(500))) continue;
        head(p, title, at, n);
        for (i = 0; i < n; i++) {
            fmt(s, sizeof s, a[i].names ? "%s" : a[i].f, a[i].names ? (u32)a[i].names[a[i].value] : a[i].value);
            if (i == at) box(p, a[i].x - 6, a[i].y - 2, text_width(s, LARGE) + 12, 36, WHITE);
            text(p, a[i].x, a[i].y, s, LARGE, i == at ? BLACK : AMBER);
        }
        extra(p, a);
        foot(p, at + 1 < n ? "LEFT/RIGHT: change    OK: next" : "LEFT/RIGHT: change    OK: save");
        show(p);
    }
}
