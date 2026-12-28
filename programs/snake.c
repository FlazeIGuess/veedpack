/* A small game as an example for the SDK: a snake that leaves its trail in a video feedback loop.
 * LEFT and RIGHT turn it, OK begins again, POWER ends it.      python tools/program.py programs/snake.c -n Snake */
#include "veedpack.h"

enum { SIZE = 10, COLS = W / SIZE, ROWS = (H - 20) / SIZE, LONGEST = COLS * ROWS };

static struct { u8 x, y; } body[LONGEST];                   /* a ring: head is the newest piece */
static u32 head, length, way, points, best, food_x, food_y;
static bool dead;

static bool on_snake(u32 x, u32 y)
{
    u32 i;
    for (i = 0; i < length; i++) { u32 k = (head + LONGEST - i) % LONGEST; if (body[k].x == x && body[k].y == y) return true; }
    return false;
}

static void new_food(void) { do { food_x = rnd() % COLS; food_y = rnd() % ROWS; } while (on_snake(food_x, food_y)); }

static void begin(void)
{
    u32 i;
    length = 5; head = length - 1; way = 1; points = 0; dead = false;
    for (i = 0; i < length; i++) { body[i].x = 4 + i; body[i].y = ROWS / 2; }
    new_food();
}

static void step(void)
{
    static const s8 dx[] = { 0, 1, 0, -1 }, dy[] = { -1, 0, 1, 0 };
    u32 x = (body[head].x + dx[way] + COLS) % COLS, y = (body[head].y + dy[way] + ROWS) % ROWS;
    if (on_snake(x, y)) { dead = true; best = MAX(best, points); play_signal(SIGNAL_STOP); return; }
    head = (head + 1) % LONGEST;
    body[head].x = x;
    body[head].y = y;
    if (x == food_x && y == food_y) { points++; length = MIN(length + 3, LONGEST - 1); new_food(); play_signal(SIGNAL_KEY); }
}

static void draw(u16 *before)
{
    u16 *p = picture();
    char s[32];
    u32 i;
    if (before) feed(p, before, 300, 0x10C00, W / 2, H / 2);    /* the picture before: smaller, turned a little, darker */
    for (i = 0; i < length; i++) { u32 k = (head + LONGEST - i) % LONGEST; box(p, body[k].x * SIZE, 20 + body[k].y * SIZE, SIZE - 1, SIZE - 1, i ? AMBER : WHITE); }
    box(p, food_x * SIZE + 1, 21 + food_y * SIZE, SIZE - 3, SIZE - 3, RGB(90, 230, 120));
    box(p, 0, 0, W, 18, BLACK);
    fmt(s, sizeof s, "Points %u    Best %u", points, best);
    text(p, 6, 1, s, SMALL, WHITE);
    if (dead) { text(p, 92, 90, "Game over", LARGE, WHITE); text(p, 82, 130, "OK: once more", MEDIUM, AMBER); }
    if (before) memcpy(before, p, W * H * 2);
    show(p);
}

void program(void)
{
    u32 next = now_ms(), k;
    u16 *before = mem_alloc(W * H * 2);
    if (before) memset(before, 0, W * H * 2);
    begin();
    for (;;) {
        while ((k = key(5))) {
            if (k == GONE || k == (KEY_CLICK | KEY_POWER)) { mem_free(before); return; }
            if (k == (KEY_PRESS | KEY_LEFT)) way = (way + 3) % 4;
            if (k == (KEY_PRESS | KEY_RIGHT)) way = (way + 1) % 4;
            if (k == (KEY_CLICK | KEY_OK) && dead) begin();
        }
        busy();
        if (now_ms() - next < 110) continue;
        next = now_ms();
        if (!dead) step();
        draw(before);
    }
}
