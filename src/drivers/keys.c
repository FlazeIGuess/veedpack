/* VeedPack: keys and battery. Five keys and the battery share one line of the converter, POWER has an input of its own. See docs/hardware/power.md */
#include "drv.h"

#define LOOK_MS 10
#define LOOKS 4                                             /* so many equal looks are believed; a contact bounces for some ms */
enum { HOLD_MS = 700, FIRST_REPEAT_MS = 400, REPEAT_MS = 100, OFF_MS = 8000 };
enum { ALL = 63, REPEATS = KEY_LEFT | KEY_RIGHT };

struct queue key_queue;

/* ---------------------------------------------------------------- battery: the same line while no key is down */

enum { FULL = 4, EMPTY = 415, USUAL = 490 };                /* EMPTY: raw value; below it the chip may fail at any time. USUAL: until it has been measured */
enum { SMOOTH = 20, SLOW = 25 };                            /* values for an average, averages (5 s) until the level changes: lamp and light pull the voltage down */

static u32 average, level = FULL;                           /* average 0 = none yet; then nobody shall switch off because of the level */

static u32 level_of(s32 raw)
{
    static const u16 limits[FULL] = { 435, 455, 465, 485 };
    u32 n = 0;
    while (n < FULL && raw >= limits[n]) n++;
    return n;
}

static void battery(u32 raw)
{
    static u32 sum, count, changed;
    bool less, more;
    sum += raw;
    if (++count < (average ? SMOOTH : 5)) return;           /* the first one is needed soon */
    if (!average) level = level_of(sum / count);
    average = sum / count;
    sum = count = 0;
    less = level_of(average) < level;
    more = level_of(average - 6) > level;                   /* a battery recovers a little as soon as it has less to do */
    changed = less || more ? changed + 1 : 0;
    if (changed < SLOW) return;
    level += more ? 1 : -1;
    changed = 0;
}

u32 battery_raw(void) { return average; }
u32 battery_level(void) { return level; }
bool battery_empty(void) { return average && average < EMPTY && !power_charger(); }

/* ---------------------------------------------------------------- which keys?
 *
 * Every key connects the line to the supply through its own resistor. So the value for one key or two keys can be calculated from the value
 * without a key, and the nearest one wins. SHUTTER has by far the smallest resistor: together with it the others make a difference of only
 * 10 to 30 steps, and the noise is 6. That is why every change against the keys that are known to be down costs something. */

enum { FIRST_KEY = 1400, HIGHEST = 4095 };                  /* raw values: a key is down from here on; supply */
enum { CHANGE = 10, NEAR = 100, CLEAR = 6 };                /* cost of a change, largest distance, how much better than the second one the best has to be */

static const struct { u16 key, conductance; } line[] = {    /* the resistor of the line itself is 1000 */
    { KEY_PROJECTOR, 543 }, { KEY_RIGHT, 816 }, { KEY_LEFT, 1206 }, { KEY_OK, 2095 }, { KEY_SHUTTER, 8131 },
};

static u32 distance(u32 raw, u32 conductance)
{
    s32 d = raw - ((average ? average : USUAL) * 1000 + HIGHEST * conductance) / (1000 + conductance);
    return d < 0 ? -d : d;
}

static u32 count_bits(u32 n)
{
    u32 count = 0;
    for (; n; n &= n - 1) count++;
    return count;
}

static u32 find(u32 raw, u32 before)
{
    u32 best = before, cost = ~0u, second = ~0u, i, j;
    if (raw < FIRST_KEY) return 0;
    for (i = 0; i < COUNT(line); i++) for (j = i; j < COUNT(line); j++) {           /* i = j: a single key */
        u32 keys = line[i].key | line[j].key, c = distance(raw, line[i].conductance + (i == j ? 0 : line[j].conductance));
        if (c > NEAR || (i != j && !average)) continue;     /* with an unknown battery the values are not exact enough for pairs */
        if (keys == (KEY_SHUTTER | KEY_PROJECTOR) && !(before & KEY_PROJECTOR)) continue;       /* cannot be told from SHUTTER + RIGHT, which is more useful */
        c += CHANGE * count_bits(keys ^ before);
        if (!before && i != j) c += CHANGE;                 /* nobody presses two keys in the same moment; and a resistor may be not that exact */
        if (c < cost) { second = cost; cost = c; best = keys; }
        else if (c < second) second = c;
    }
    return second - cost < CLEAR ? before : best;
}

/* ---------------------------------------------------------------- events */

static u32 down;                                            /* the keys that are believed to be down */
static u32 muted = ALL;                                     /* down since the camera was switched on: no events until they have been released */

u32 keys_down(void) { return down; }

static void events(u32 now)
{
    static struct { u32 due; bool on, late; } state[6];     /* on: PRESS was sent; late: HOLD or REPEAT, too, at the time "due" */
    u32 i;
    for (i = 0; i < COUNT(state); i++) {
        u32 key = 1 << i, event = 0;
        bool on = down & ~muted & key, repeats = REPEATS & key;
        if (on != state[i].on) {
            event = on ? KEY_PRESS : state[i].late ? KEY_UP : KEY_CLICK;
            state[i].on = on;
            state[i].late = false;
            state[i].due = now + (repeats ? FIRST_REPEAT_MS : HOLD_MS);
        } else if (on && (repeats || !state[i].late) && (s32)(now - state[i].due) >= 0) {
            event = repeats ? KEY_REPEAT : KEY_HOLD;
            state[i].late = true;
            state[i].due += REPEAT_MS;
        }
        if (event) queue_put(&key_queue, event | key);      /* nobody waits here: if the queue is full, the event is lost */
    }
}

static void keys_thread(void *none)
{
    u32 raw = 0, last, found = ~0u, before = 0, same = 0, now, power_since = now_ms();
    (void)none;
    for (;;) {
        sleep_ms(LOOK_MS);
        now = now_ms();
        last = raw;
        raw = adc_look();
        if (raw && raw < FIRST_KEY) before = 0;             /* nothing is down for a moment: whatever comes next is new */
        u32 keys = (raw ? find(raw, before) : before) | (power_key() ? KEY_POWER : 0);          /* without a value at least POWER works */
        same = keys == found ? same + 1 : 1;
        found = keys;
        if (same >= LOOKS) {
            down = down & ~found ? down & found : found;    /* first only what was released, the rest with the next look: the order of the events matters */
            muted &= down;
            before = down & ~KEY_POWER;
        }
        if (same > LOOKS && last && MAX(last, raw) < FIRST_KEY) battery(last);     /* not the newest value: a key may be closing right now */
        events(now);
        if (!(down & KEY_POWER)) power_since = now;
        if (now - power_since >= OFF_MS) power_off();       /* the last resort when a program does not listen any more */
    }
}

void input_init(void)
{
    static u32 storage[32];
    queue_init(&key_queue, storage, COUNT(storage));
    adc_init();
    if (!thread_start("keys", keys_thread, 0, PRIO_INPUT, 1024)) panic("no memory for the keys");
}
