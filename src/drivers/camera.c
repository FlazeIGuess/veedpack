/* VeedPack: the image sensor. Registers, order of the steps and values: docs/hardware/camera.md, camera-isp.md and scaler.md
 *
 * A picture goes through sensor, MIPI receiver, colour processor and scaler 1, all of them work while its dots arrive. The scaler writes
 * it into the RAM twice: small for the screen, and in full size if somebody has ordered that. Each of these two outputs has two places
 * for the address of a buffer, A and B, and takes them in turn. It asks nobody: at the start of a picture it takes what is there.
 *
 * So a place must never contain a buffer that belongs to somebody else. When a picture is complete, the interrupt takes its buffer out of
 * the place at once and puts in a free one or NOWHERE. If that comes too late (bit 0 of the place), the unit is already filling the same
 * buffer again, and it stays there for one more turn.
 *
 * There are four small buffers: two for the unit and two for the caller of camera_picture, who may still show the last picture while he
 * draws in the new one. The newest complete picture lies in one of the first two: if nobody has fetched it when the next one is complete,
 * the unit gets it back.
 *
 * Exposure and white balance are calculated in the interrupt of the colour processor from its statistics; that is short enough and needs
 * no thread. A new exposure goes to the sensor as a list of the serial bus, and the next picture looks whether it has arrived.
 *
 * The statistics are sums that the colour processor keeps in its registers. It could also write the brightness of 64 cells into the RAM, but if
 * the sensor sends no regular pictures, it goes on and on behind the end of their buffer (camera-isp.md). So that unit stays off: the colour
 * processor gets no address in the RAM at all and cannot destroy anything there, whatever the sensor does. */
#include "drv.h"

/* ================================================================ what somebody will want to tune on the real camera */

#define TARGET 70                                           /* brightness the exposure aims at: average of the raw dots, 0 ... 255, */
#define METER_W 960                                         /* over a window of this size in the middle of the 1280 x 720 dots */
#define METER_H 540
#define LINES_MIN 7                                         /* shortest and longest exposure, a line takes 53.33 us. A picture has 750 lines; */
#define LINES_MAX 746                                       /* 746 are so close to four half periods of 50 Hz that the stripes have only 0.5 %. */
                                                            /* With 60 Hz four of them are 625 lines, and no step has more than 0.2 % */
#define GAIN_LONG 48                                        /* 16 = 1.0: more than two half periods only if the gain would be higher than this, */
                                                            /* because it blurs what moves. 16 = always as long as possible, that is less noise */
#define GAIN_MAX 160                                        /* known to work up to 174; the gain also multiplies the noise */
#define RED 1184                                            /* gains of the white balance before anything white has been seen, 1024 = 1.0; green */
#define BLUE 2080                                           /* always has 1.0. White things under a warm lamp need 1020 ... 1280, 1980 ... 2400 */
#define WHITE_LOW 2000                                      /* what can be white: the two gains that would make it grey, multiplied, lie between */
#define WHITE_HIGH 3125                                     /* these two (1.95 and 3.05. White under the lamp: 2.15 ... 2.42, a red wall: 1.44), */
#define WHITE_COLD 512                                      /* and blue / red between these two (0.5 and 2.5. Under the lamp: 1.5 ... 2.2). This */
#define WHITE_WARM 2560                                     /* was measured under one lamp; daylight is still missing, it is probably near 1.0 */
#define WHITE_FEW 2                                         /* % of the picture: so much white counts as much as RED and BLUE do */
static const s8 matrix[3][3] = {                            /* new red, green, blue (rows) out of red, green, blue, 64 = 1.0. Each row has to */
    {  96, -16, -16 },                                      /* add up to 64, otherwise grey gets a colour. The mild start values of the page; */
    { -16,  96, -16 },                                      /* how to get better ones: camera-isp.md, "A good picture" */
    { -16, -16,  96 },
};
#define SATURATION 40                                       /* 32 = 1.0. Chosen by eye from six values on the real camera: more also colours the noise */
#define CONTRAST 0                                          /* 0 ... 20: S-curve, makes 54 so much darker and 201 so much brighter */
#define NOISE 0x20                                          /* filter of the raw dots. With bits 7:5 = 0 the unit stands still after one picture */
#define NOISE_A 0x04023014                                  /* its limits, like after a reset */
#define NOISE_B 0x08060402
#define TURN 0x04                                           /* register 0x12 of the sensor. 0x14: upside down, 0x24: left is right, 0x34: both */
#define BUS_SPEED 719                                       /* 100 kHz = SYSCLK / 2 / (719 + 1). 179 = 400 kHz would make the start 25 ms shorter */

/* ================================================================ registers */

#define SYSTEM(o) (0xD0000000 + (o))                        /* shared with others, so only with reg_change */
enum { DOT_CLOCK = 0x08, SENSOR_CLOCK = 0x0C, GATES = 0x10, BUS_RESET = 0x18, GENERATOR = 0x1C, FIXED_CLOCK = 0x58, GATES_TOO = 0xE0 };
enum { INPUT_CONTROL = 0xD0500240, INPUT_CLOCK = 0xD0500244 };
enum { PIN_USE = 0xC0000108, CLOCK_PINS = 0xC000010C, STRONG_B = 0xC0000030, STRONG_D = 0xC0000070 };
enum { PIN_CLOCK = 0x14, PIN_DATA = 0x15 };                 /* of the serial bus */

#define BUS_AT(o) (0xC00B0000 + (o))
#define BUS(o) REG(BUS_AT(o))
enum {
    B_CONTROL = 0x00, B_STATE = 0x04, B_DATA = 0x0C, B_FILTER = 0x10, B_SPEED = 0x14, B_MODE = 0x18, B_ADDRESS = 0x20, B_PAIRS = 0x24, B_LIST = 0x28
};
enum { SPEED = BUS_SPEED >> 8, BYTE_OVER = 1 << 4, ALARM = 1 << 6, KEEP = 1 << 7 };       /* B_CONTROL. Writing 1 clears BYTE_OVER and ALARM */
enum { REFUSED = 1, BUSY = 1 << 5, RECEIVE = 0x90, SEND = 0xD0 };                   /* B_STATE */
#define SENSOR 0x80                                         /* its address; + 1 for reading */

#define RECEIVER(o) REG(0xD0F00000 + (o))

#define ISP(o) REG(0xD0800000 + (o))                        /* colour processor; from 0x600 on its front end */
enum {                                                      /* only what the code needs, the rest is in setup[] */
    TABLE = 0x000, GAIN_RED = 0x0C0, GAIN_GREEN = 0x0C4, GAIN_BLUE = 0x0C8, GAIN_GREEN2 = 0x0CC, UNITS = 0x0D0, MATRIX = 0x11C, EVENTS = 0x158,
    FLAGS = 0x164, RESET = 0x17C, WINDOW_X = 0x19C, WINDOW_Y = 0x1A0, WHITE = 0x1A4, RUN = 0x228,
    CELLS = 0x408, TABLES = 0x800,
    FRONT = 0x600, FRONT_WINDOW = 0x620, FRONT_RESET = 0x664, FRONT_FLAGS = 0x67C, FRONT_EVENTS = 0x680,
    SUM_RED = 0x348, SUM_GREEN = 0x34C, SUM_BLUE = 0x350, SUM_DOTS = 0x354            /* raw dots in the window. The other results are of no use */
};
enum { PICTURE = 1 << 4 };                                  /* EVENTS, FLAGS: a picture is over, its statistics are complete */
enum { STOPPED = 0x90, RUNS = 0xA0 };                       /* RUN; both send the pictures to scaler 1 */

#define SCALER(o) REG(0xD1400000 + (o))
enum {
    CONTROL = 0x00, WIDTH = 0x08, HEIGHT = 0x0C, STEP_X = 0x10, STEP_Y = 0x14, FIRST_X = 0x18, FIRST_Y = 0x1C, SOURCE_W = 0x20, SOURCE_H = 0x24,
    BLOCK = 0x30, UNKNOWN = 0x38, AVERAGE = 0x3C, SECOND = 0x4C, S_EVENTS = 0x80, S_FLAGS = 0x84, FILTER = 0xC8,
    SMALL = 0x28, LARGE = 0x78                              /* place A of the two outputs; place B is 4 behind it */
};
enum { GO = 0x08001401, HALT = 4, TAKE_OVER = 1 << 28 };    /* CONTROL. GO: from the colour processor, follow the camera, RGB565 */
enum { SMALL_OVER = 1 << 5, LARGE_OVER = 1 << 18, ALL_OVER = 3 << 5 | 3 << 18 };    /* S_FLAGS; place B is one bit further */
#define NOWHERE 0xF8500000                                  /* what goes there disappears */
enum { IRQ_SCALER = 0x1F, IRQ_PROCESSOR = 0x2C };

/* The sensor: every value that has to be different from the one after a reset. Each line: first register, count, values */
static const u8 table[] = {
    0x0C, 2, 0x00, 0xA0,
    0x0F, 2, 0x84, 0x24,
    0x1B, 1, 0x4F,
    0x1E, 6, 0x04, 0x10, 0x80, 0x04, 0xEE, 0x02,
    0x27, 1, 0x36,
    0x2A, 1, 0x2B,
    0x2F, 1, 0x60,
    0x31, 5, 0x07, 0x14, 0x12, 0x1C, 0x1C,
    0x3A, 5, 0xAC, 0x18, 0x5D, 0x80, 0x6E,
    0x45, 3, 0x01, 0x08, 0x46,
    0x49, 2, 0x04, 0x01,
    0x56, 4, 0x12, 0x60, 0x18, 0x20,
    0x5B, 4, 0xA0, 0x6C, 0x44, 0x81,
    0x64, 9, 0xD2, 0x12, 0x43, 0x79, 0x00, 0x78, 0x28, 0x20, 0x50,
    0x6E, 1, 0x2C,
    0x70, 5, 0x8C, 0x6D, 0x6A, 0x46, 0x02,
    0x78, 1, 0x8E,
    0x7A, 1, 0x66,
    0x7F, 1, 0x56,
    0x85, 2, 0x14, 0x40,
    0x89, 2, 0x01, 0x00,
    0x8D, 1, 0x41,
    0x8F, 1, 0x90,
    0x93, 2, 0x00, 0xC0,
    0x9C, 1, 0xE1,
    0xA3, 5, 0x40, 0x87, 0x03, 0x00, 0x80,
    0xA9, 1, 0x48,
    0xB1, 1, 0x00,
    0xB5, 1, 0x0C,
    0xB7, 1, 0x4A,
    0xBC, 1, 0x11,
};

static const u32 setup[][2] = {                             /* colour processor: register, value. What depends on the width comes later */
    /* front end: 1280 x 720 raw dots from the MIPI receiver */
    { 0x600, 0x10 }, { 0x610, 4 }, { 0x61C, 0 }, { 0x624, 0x202D0 }, { 0x638, 0 }, { 0x63C, 0x1FF }, { 0x650, 0x1002 }, { 0x654, 0x2002 },
    { 0x658, 0x2D0500 }, { 0x664, 0x3F },
    /* off: black level, both lens shadings, noise after the raw dots, edges */
    { 0x004, 3 }, { 0x018, 0 }, { 0x080, 0 }, { 0x194, 0 }, { 0x28C, 0 }, { 0x2F0, 0 }, { 0x110, 0 }, { 0x140, 0 },
    { 0x184, NOISE_A }, { 0x188, NOISE_B }, { 0x180, NOISE },
    /* order of the colours on the sensor, a gain for all of them, colours out of raw dots, brightness and saturation */
    { 0x010, 2 }, { 0x0D4, 0x40 }, { 0x0EC, 0xF00C }, { 0x0F0, 0x3F }, { 0x0F4, 0 },
    { 0x00C, 0 }, { 0x014, SATURATION << 16 | SATURATION << 8 | 0x80 }, { 0x14C, 0x4000 }, { 0x150, 0x4000 }, { 0x154, 0x2010 },
    /* sizes: all lines, nothing is reduced */
    { 0x170, 0x280 }, { 0x198, 0x2D00500 }, { 0x0E4, 0 }, { 0x0E8, 720 }, { 0x0A8, 0 }, { 0x0AC, 0 }, { 0x0B0, 0 }, { 0x0B4, 0 }, { 0x0B8, 0x110 },
    { 0x224, 0x28 }, { 0x240, 0xC320 }, { 0x324, 0 },
};

/* ================================================================ state */

#define SMALL_W 320
#define SMALL_H 240
#define SMALL_BYTES (SMALL_W * SMALL_H * 2)
#define LARGE_BYTES (width * 720 * 3 / 2)
#define BAR 30                                              /* black lines above and below the live picture of a wide camera */
#define BUFFERS 4                                           /* see above */
#define EARLY 8                                             /* pictures: longer nobody has to wait for the right exposure */
#define LOOK 120                                            /* for the white balance: windows of 120 x 120 raw dots, */
#define WINDOWS 48                                          /* 8 x 6 of them */
enum { SOON = 4, LATER = 8 };                               /* pictures until the exposure is judged again. A new one can be seen in the third or */
                                                            /* fourth picture (measured). If it was right, the white balance gets more of them */

static u32 width;                                           /* 0 = off */
static bool asleep, stopping;                               /* the sensor sends nothing; camera_stop waits until nobody writes any more */
static volatile u32 seen;                                   /* flags of the scaler since camera_stop */
static u16 *buffers[BUFFERS];                               /* all of them, for mem_free */

static u16 *small[2], *spare[BUFFERS], *newest, *mine[2];   /* in the places of the unit; free; complete, not fetched; the caller's, newest first */
static u32 spares, turn;                                    /* turn: the place that is being filled now or next */
static struct sem fresh;                                    /* 1 = newest can be fetched */
static bool good;                                           /* the exposure is about right, so others get the pictures */

static u8 *large[2], *orders[2], *done[4];                  /* in the places of the unit; still waiting, the oldest first; complete, not fetched */
static u32 large_turn, done_first, done_count;
static struct sem large_fresh;

static u32 pictures, lost, large_pictures;
static u32 zoom, zoom_used;                                 /* percent */

static volatile u32 picture_time;                           /* ms, last picture event; 0 = none since the start */
static u32 brightness;                                      /* of the last picture that was judged, 16 = 1 */
static u32 until;                                           /* so many pictures later the exposure is judged again */
static u32 mains = 50;                                      /* Hz: exposures are multiples of half a period, so lamps make no stripes */
static struct exposure { u32 lines, gain, light, mains; }   /* gain as in the sensor; light = lines x gain, 16 = 1 */
    now = { .light = 375 * 64 }, next;
static bool list_runs;                                      /* the sensor is just getting next */

static s32 red = RED, blue = BLUE;                          /* white balance, 1024 = 1.0, green always has 1.0 */
static struct look { u16 red, blue, white; } looks[WINDOWS];                          /* gains that would make it grey; can it be white? 0 ... 256 */
static u32 windows;                                         /* so many looks since the light has changed */

/* ================================================================ serial bus to the sensor */

static bool bus_free(void) { return reg_wait(BUS_AT(B_STATE), BUSY, BUSY, 3); }
static bool accepted(void) { return reg_wait(BUS_AT(B_STATE), REFUSED, REFUSED, 3); }          /* the acknowledge may come a moment later */

static bool byte_over(void)                                 /* takes 90 us; in the last 50 of them reg_wait does not sleep yet */
{
    delay_us(50);
    return reg_wait(BUS_AT(B_CONTROL), BYTE_OVER, 0, 3);
}

static bool bus_start(u32 state, u32 address, u32 keep)     /* with the first byte of a job */
{
    BUS(B_SPEED) = BUS_SPEED & 255;
    BUS(B_CONTROL) = keep | SPEED | BYTE_OVER;
    BUS(B_STATE) = state;
    BUS(B_DATA) = address;
    BUS(B_STATE) = state | BUSY;
    return byte_over() && accepted();
}

static void bus_stop(u32 state)
{
    BUS(B_STATE) = state;
    bus_free();
}

static int bus_read(u32 number)                             /* a register of the sensor */
{
    int v = E_HARDWARE;
    bool ok = bus_free() && bus_start(SEND, SENSOR, 0);
    if (ok) {
        BUS(B_DATA) = number;
        BUS(B_CONTROL) = SPEED | BYTE_OVER;
        ok = byte_over() && accepted();
    }
    bus_stop(SEND);
    if (!ok) return v;
    if (bus_start(RECEIVE, SENSOR + 1, KEEP)) {
        BUS(B_CONTROL) = SPEED | BYTE_OVER;                 /* the last byte is not acknowledged */
        if (byte_over()) v = BUS(B_DATA) & 255;
    }
    bus_stop(RECEIVE);
    return v;
}

static void bus_reset(void)
{
    reg_change(SYSTEM(BUS_RESET), 0, 3 << 5);
    reg_change(SYSTEM(BUS_RESET), 3 << 5, 0);
    BUS(B_MODE) = 1;
    BUS(B_CONTROL) = 0;
    BUS(B_FILTER) = 0x10;
}

/* Lists of up to 8 pairs of register and value: the unit makes a transfer of 0.3 ms out of each of them. Without a reset in front of it only
 * the first list is right. The interrupt of the unit is of no use, it also comes in the middle. */
static void list_start(const u8 *pairs, u32 bytes)
{
    bus_reset();
    BUS(B_MODE) = 0x81;
    BUS(B_SPEED) = BUS_SPEED & 255;
    BUS(B_CONTROL) = KEEP | SPEED | BYTE_OVER | ALARM;      /* old flags away, with them REFUSED */
    BUS(B_CONTROL) = KEEP | SPEED;
    BUS(B_STATE) = SEND;
    BUS(B_ADDRESS) = SENSOR;
    BUS(B_LIST) = 1;
    while (bytes--) BUS(B_PAIRS) = *pairs++;
    BUS(B_STATE) = SEND | BUSY;
}

static bool list_over(void)                                 /* after every pair the bus is free for 5 us, so only the second look counts */
{
    if (BUS(B_STATE) & BUSY) return false;
    delay_us(10);
    return !(BUS(B_STATE) & BUSY);
}

static bool list_wait(void)                                 /* false = the sensor has not taken it */
{
    u32 i;
    for (i = 0; i < 10; i++) {
        if (list_over()) return !(BUS(B_STATE) & REFUSED);
        sleep_ms(1);
    }
    return false;
}

static bool send(const u8 *pairs, u32 bytes)
{
    list_start(pairs, bytes);
    return list_wait();
}

static void bus_open(bool shake)                            /* shake: nobody has answered, perhaps the sensor still waits for the end of a byte */
{
    u32 i;
    if (shake) {
        BUS(B_MODE) = 0;
        for (i = 4; i--;) {                                 /* both lines 1, 0, 1, 0 */
            pin_write(PIN_CLOCK, i & 1);
            pin_write(PIN_DATA, i & 1);
            pin_setup(PIN_CLOCK, PIN_OUT);
            pin_setup(PIN_DATA, PIN_OUT);
            delay_us(40);
        }
    }
    pin_setup(PIN_CLOCK, PIN_IN_UP);
    pin_setup(PIN_DATA, PIN_IN_UP);
    reg_change(STRONG_B, 0, 3 << 4);
    reg_change(PIN_USE, 3 << 25, 0);
    bus_reset();
}

/* ================================================================ exposure and white balance, in the interrupt of the colour processor */

static void usable(void)                                    /* the pictures look about right from now on */
{
    if (good) return;
    good = true;
    if (newest) sem_post(&fresh);
}

static struct exposure choose(u32 light)
{
    struct exposure e = { .mains = mains };
    const u32 half = 4 * 43200000 / 2304 / 2 / e.mains;     /* half a period of the mains in quarters of a line */
    u32 k = light / 4 / half, gain, shift = 0;              /* so many half periods with gain 1 */
    if (k > 2) k = MIN(MAX(light * 4 / half / GAIN_LONG, 2), 750 * 4 / half);
    e.lines = k ? MIN((k * half + 2) / 4, LINES_MAX) : MAX(light / 16, LINES_MIN);
    gain = MIN(MAX(light / e.lines, 16), GAIN_MAX);
    while (gain >> shift > 31) shift++;
    e.gain = shift << 4 | ((gain >> shift) - 16);
    e.light = e.lines * (gain >> shift << shift);
    return e;
}

static void window(u32 x, u32 y, u32 w, u32 h)              /* of the sums, in raw dots */
{
    ISP(WINDOW_X) = (x + w) << 16 | x;
    ISP(WINDOW_Y) = (y + h) << 16 | y;
}

static void look_at_middle(void) { window((1280 - METER_W) / 2, (720 - METER_H) / 2, METER_W, METER_H); }

static void measure(void) { brightness = (5 * ISP(SUM_RED) + 9 * ISP(SUM_GREEN) + 2 * ISP(SUM_BLUE)) / MAX(ISP(SUM_DOTS), 1); }

static void judge(void)                                     /* the brightness belongs to the exposure "now" */
{
    const s32 aim = TARGET * 16, b = MAX(brightness, 1), light = now.light;
    s32 want = light * aim / b, part;
    bool close = b * 3 > aim * 2 && b * 2 < aim * 3;
    until = LATER;
    if (b * 12 > aim * 11 && b * 11 < aim * 12 && now.mains == mains) { usable(); return; }
    if (close) usable();
    else {
        want = MIN(want, light * 3);
        if (b < 200 * 16) want = MAX(want, light / 3);      /* above that dots are cut off, and it is even brighter than it looks */
    }
    for (part = close ? 2 : 1; part; part /= 2) {           /* a little wrong: half of the way looks calmer. Too small for the gain: all the way */
        next = choose(light + (want - light) / part);
        if (next.lines == now.lines && next.gain == now.gain) continue;
        list_start((const u8[]){ 0xC0, 0x01, 0xC1, next.lines, 0xC2, 0x02, 0xC3, next.lines >> 8, 0xC4, 0x00, 0xC5, next.gain, 0x1F, 0x80 }, 14);
        list_runs = true;
        until = SOON;
        if (!close) windows = 0;                            /* another light, perhaps with another colour */
        return;
    }
    now.mains = mains;
    usable();                                               /* it cannot do more */
}

static bool arrived(void)                                   /* has the sensor taken the list with the next exposure? */
{
    list_runs = false;
    if (!list_over() || BUS(B_STATE) & REFUSED) return false;
    now = next;
    return true;
}

static void write_gains(void)                               /* below 1.0 the brightest spots would get a colour, then all three get more */
{
    const u32 low = MIN(MIN(red, blue), 1024);
    ISP(GAIN_RED) = red * 64 / low;
    ISP(GAIN_GREEN) = ISP(GAIN_GREEN2) = 1024 * 64 / low;
    ISP(GAIN_BLUE) = blue * 64 / low;
}

static void look_at(u32 n)                                  /* the next window. Those that follow each other are far apart */
{
    const u32 k = n * 29 % WINDOWS;
    window(160 + k % 8 * LOOK, k / 8 * LOOK, LOOK, LOOK);
}

static s32 inside(s32 far, s32 full) { return far <= 0 ? 0 : far >= full ? 16 : far * 16 / full; }           /* soft limits, so nothing jumps */

/* White things show the colour of the light. A picture looks at one window, and what can be white in the last 48 of them decides. So it does not
 * matter whether a new window works on the next picture or on the one after it. An orange dish or a meadow does not count */
static void white_balance(void)
{
    const s32 dots = MAX(ISP(SUM_DOTS), 1), r = MAX(ISP(SUM_RED), 1), g = ISP(SUM_GREEN), b = MAX(ISP(SUM_BLUE), 1);
    const s32 for_red = MIN(g * 1024 / r, 4095) + 1, for_blue = MIN(g * 1024 / b, 4095);
    const s32 both = for_red * for_blue / 1024, warm = for_blue * 1024 / for_red;
    struct look *l = &looks[windows++ % WINDOWS];
    const u32 known = MIN(windows, WINDOWS);
    u32 all = known * 256 * WHITE_FEW / 100, reds = all * RED, blues = all * BLUE;
    l->red = for_red;
    l->blue = for_blue;
    l->white = inside(MIN(both - WHITE_LOW, WHITE_HIGH - both), 200) * inside(MIN(2 * (warm - WHITE_COLD), WHITE_WARM - warm), 400)
             * inside(g / dots - 15, 30) * inside(250 - MAX(MAX(r, g), b) / dots, 15) >> 8;               /* not too dark, not cut off */
    if (windows < 12 || (windows > 36 && windows & 3)) return;                        /* quickly right in a new light, then calmly */
    for (l = looks; l < looks + known; l++) {
        all += l->white;
        reds += l->white * l->red;
        blues += l->white * l->blue;
    }
    red += ((s32)(reds / all) - red) / (windows > 36 ? 8 : 4);
    blue += ((s32)(blues / all) - blue) / (windows > 36 ? 8 : 4);
    write_gains();
}

/* A picture is over and the next one has not begun, so this is also the time to change the gains and the window. Exposure and white balance take
 * turns with the sums. Two pictures in a row get the window of the exposure and the second one is judged, because nobody has measured yet whether a
 * new window works on the next picture or on the one after it. After a broken-off picture nobody knows what is in the sums, they do not count */
static void processor_interrupt(void)
{
    const u32 flags = ISP(FLAGS), time = now_ms();
    bool whole;
    ISP(FLAGS) = flags;
    if (!(flags & PICTURE)) return;
    whole = !picture_time || time - picture_time < 60;
    picture_time = time;
    if (!whole) return;
    if (list_runs && !arrived()) judge();                   /* and send it again */
    else if (--until) { if (ISP(SUM_DOTS) < LOOK * LOOK) white_balance(); }           /* else the sums still belong to the window of the exposure */
    else {
        measure();
        judge();
    }
    if (until > 2) look_at(windows);
    else look_at_middle();
}

/* ================================================================ colour processor */

/* sRGB in integers: y is reached at x if (x / 1023) ^ (1 / 2.4) >= (y - 0.5 + 14.025) / 269.025 = t. To the power of 12: x^5 >= 1023^5 * t^12.
 * 32 bits behind the point are exact enough for a rounding */
static u64 gamma_from(u32 y)
{
    u32 t = (200 * y + 2705) * 79824, t2 = (u64)t * t >> 32, t3 = (u64)t2 * t >> 32, t6 = (u64)t3 * t3 >> 32;       /* 79824 = 2^32 / 53805 */
    u32 part = (1120413075641343ull >> 18) * t6 >> 32;      /* 1023^5 */
    return (u64)part * t6 >> 14;
}

static void load_gamma(void)                                /* 128 words, each: value for 8 inputs and the steps between them, 2 bits, the last 4 */
{
    u32 x, y = 0, now_y = 0, word = 0, step, k;
    ISP(TABLE) = 0x0202;
    for (x = 0; x < 1024; x++) {
        if (x < 4) y = (x * 3295 + 512) >> 10;              /* the straight part of sRGB: 12.92 * x */
        else while (y < 255 && (u64)(x * x) * (x * x) * x >= gamma_from(y + 1)) y++;
        k = x & 7;
        if (!k) word = now_y = y;
        else {
            step = MIN(y - now_y, k == 7 ? 15 : 3);         /* a steeper part is caught up later in the same word */
            now_y += step;
            word |= step << (k == 7 ? 20 : 6 + 2 * k);
        }
        if (k == 7) ISP(TABLES + x / 8 * 4) = word;
    }
    ISP(TABLE) = 0;
}

static u32 contrast(s32 n) { return n + CONTRAST * n * (255 - n) * (2 * n - 255) / 1595000; }            /* does not change 0, 127 and 255 */

static void load_contrast(void)
{
    u32 n;
    ISP(TABLE) = 0x0E0E;
    for (n = 0; n < 256; n += 4) ISP(TABLES + n) = contrast(n) | contrast(n + 1) << 8 | contrast(n + 2) << 16 | contrast(n + 3) << 24;
    ISP(TABLE) = 0;
}

static void processor_reset(void)                           /* stopped, without memory, without interrupts */
{
    static const u16 memory[] = { 0x278, 0x300, 0x308, 0x310, 0x418, 0x41C };
    u32 i;
    ISP(EVENTS) = 0;
    ISP(FRONT_EVENTS) = 0;
    ISP(RUN) = STOPPED;
    ISP(RESET) = 1;
    ISP(RESET) = 0;
    ISP(FRONT_RESET) |= 1 << 8;
    ISP(FRONT_RESET) &= ~(1 << 8);
    for (i = 0; i < COUNT(memory); i++) ISP(memory[i]) = NOWHERE;                     /* a reset makes them 0, and there is our program */
    ISP(CELLS) = 0x1001;                                    /* off and on hold, for ever: see the beginning of this file */
    ISP(RUN) = STOPPED;
    ISP(FLAGS) = 0xFF;
    ISP(FRONT_FLAGS) = 1;
}

static void processor_start(void)                           /* everything but RUN */
{
    const u32 first = (1280 - width) / 2;
    u32 i;
    processor_reset();
    ISP(0x610) = 4;
    ISP(FRONT) = 0x10;
    ISP(0x63C) = 0;
    ISP(FRONT_RESET) = 1;
    ISP(FRONT_RESET) = 0x11;
    processor_reset();
    for (i = 0; i < COUNT(setup); i++) ISP(setup[i][0]) = setup[i][1];
    ISP(FRONT_WINDOW) = first ? 0x20500 : 0x500;            /* known to work is dot 2 as the first one, but then the last two of 1280 do not exist */
    ISP(0x0D8) = !!first;                                   /* crop */
    ISP(0x0DC) = first;
    ISP(0x0E0) = width;
    ISP(0x178) = width;
    ISP(0x208) = 0x1000 + width;
    ISP(0x304) = ISP(0x30C) = 720 << 12 | width;
    ISP(0x230) = 0x8A0;                                     /* after the size */
    for (i = 0; i < 4; i++) ISP(MATRIX + i * 4) = (matrix[0][2 * i] & 1023) | (matrix[0][2 * i + 1] & 1023) << 12;
    ISP(MATRIX + 16) = (matrix[2][2] & 1023) | 1 << 11;     /* on */
    load_gamma();
    load_contrast();
    write_gains();
    ISP(UNITS) = 1 << 8 | 1 << 7 | 1 << 4 | 3;              /* gamma, white balance, always 1, brightness curve */
    look_at_middle();
    ISP(WHITE) = 1u << 31;
    ISP(FLAGS) = 0xFF;
    ISP(EVENTS) = PICTURE;
    ISP(FRONT) = 0x110;                                     /* bit 8 has to be 1 for a moment, nobody knows why; it goes back to 0 before RUN */
}

/* ================================================================ sensor, MIPI receiver, clocks */

static void clocks_on(void)
{
    reg_change(SYSTEM(GATES), 0, 1 << 14);
    reg_change(SYSTEM(GATES_TOO), 0, 1 << 11);
    reg_change(SYSTEM(GENERATOR), 0, 1 << 3);
    reg_change(CLOCK_PINS, 15 << 20, 4 << 20);              /* 24 MHz for the sensor at pin 0x3C */
    reg_change(STRONG_D, 0, 1 << 12);
    reg_change(SYSTEM(FIXED_CLOCK), 0, 1 << 1);
    reg_change(SYSTEM(SENSOR_CLOCK), 1 << 14, 1 << 13 | 1 << 11);
    reg_change(INPUT_CLOCK, 0, 1 << 14 | 1 << 11);
    reg_change(SYSTEM(SENSOR_CLOCK), 0, 1 << 8);
    reg_change(SYSTEM(DOT_CLOCK), 0x1F, 0x19);              /* raw dots from MIPI receiver 0 */
    reg_change(INPUT_CONTROL, 0, 1 << 24);
}

static void clocks_off(void)                                /* only what belongs to the camera alone. The colour processor cannot be used any more */
{
    reg_change(SYSTEM(DOT_CLOCK), 1 << 4, 0);
    reg_change(SYSTEM(GATES), 1 << 14, 0);
    reg_change(SYSTEM(GATES_TOO), 1 << 11, 0);
    reg_change(SYSTEM(SENSOR_CLOCK), 1 << 8, 0);
    reg_change(INPUT_CLOCK, 1 << 14, 0);
}

static void receiver_off(void)
{
    RECEIVER(0x00) = 0;
    RECEIVER(0x80) = 0x3F;
    RECEIVER(0x40) = 0;
}

static void receiver_on(void)                               /* has to wait for the sensor, not the other way round */
{
    receiver_off();
    RECEIVER(0x0C) = 0x11507;                               /* settle time: 21 clocks */
    RECEIVER(0x20) = 0x80;
    RECEIVER(0x10) = 0x10002;                               /* RAW10 */
    RECEIVER(0x14) = 0x2D20500;
    RECEIVER(0x04) |= 3;
    RECEIVER(0x00) = 1;
}

static bool send_values(void)                               /* for a sensor that sleeps */
{
    u8 pairs[12] = { 0x48, 0x85, 0x48, 0x05 };              /* bit 7 goes up and down once. Without this pulse no regular pictures come */
    const u8 *run;
    u32 n = 4, i;
    for (run = table; run < table + sizeof table; run += 2 + run[1]) for (i = 0; i < run[1]; i++) {
        pairs[n++] = run[0] + i;
        pairs[n++] = run[2 + i];
        if (n < sizeof pairs) continue;                     /* 6 pairs: over after two sleep_ms(1) */
        if (!send(pairs, n)) return false;
        n = 0;
    }
    return !n || send(pairs, n);
}

static bool sensor_start(void)
{
    const u8 last[] = { 0x01, now.lines, 0x02, now.lines >> 8, 0x00, now.gain, 0x12, TURN };
    u32 tries;
    for (tries = 0; tries < 4; tries++) {
        if (tries) bus_open(true);
        if (bus_read(0x0A) != 0x08 || bus_read(0x0B) != 0x48) continue;
        send((const u8[]){ 0x12, 0x80 }, 2);                /* reset, nothing is left over from another program. Nobody asks whether it has */
        sleep_ms(20);                                       /* arrived: perhaps the sensor does not acknowledge its own reset */
        if (!send((const u8[]){ 0x12, 0x40 }, 2)) continue;                           /* sleep */
        receiver_on();                                      /* it never sees a sensor that is already sending */
        if (send_values() && send(last, sizeof last)) return true;
    }
    return false;
}

/* ================================================================ scaler */

static bool hand_in(u32 place, u32 address)                 /* false = too late: the unit is just writing into what was there before */
{
    SCALER(place) = address;
    return !(SCALER(place) & 1);
}

static void supply(u32 k)                                   /* a free buffer for this place, if it has none */
{
    if (small[k] || !spares || stopping) return;
    if (hand_in(SMALL + 4 * k, (u32)spare[spares - 1] + (width == 1280 ? BAR * SMALL_W * 2 : 0))) small[k] = spare[--spares];
}

static void small_over(u32 k)                               /* a small picture is complete */
{
    u16 *p = small[k];
    turn = k ^ 1;
    pictures++;
    if (!hand_in(SMALL + 4 * k, NOWHERE)) { lost++; return; }                         /* it is already being filled again */
    small[k] = 0;
    if (!p) lost++;
    else {
        if (newest) { spare[spares++] = newest; lost += good; }
        else if (good) sem_post(&fresh);
        newest = p;
    }
    if (pictures > EARLY) usable();
    supply(turn);                                           /* it is needed first, in about 1.3 ms */
    supply(k);
}

static void place(u32 k)                                    /* the oldest order gets this place */
{
    if (large[k] || !orders[0] || stopping || !hand_in(LARGE + 4 * k, (u32)orders[0])) return;
    large[k] = orders[0];
    orders[0] = orders[1];
    orders[1] = 0;
}

static void large_over(u32 k)
{
    u8 *p = large[k];
    large_turn = k ^ 1;
    if (!hand_in(LARGE + 4 * k, NOWHERE)) return;
    large[k] = 0;
    if (p) {
        done[(done_first + done_count++) % COUNT(done)] = p;
        large_pictures++;
        sem_post(&large_fresh);
    }
    place(k);
}

/* The part of the source that is shown lies in its middle. Only the whole source can be averaged, a part is made of single dots */
static void set_zoom(void)
{
    const u32 ratio = width / SMALL_W, step = (ratio << 16) * 100 / zoom, h = 720 / ratio;
    zoom_used = zoom;
    SCALER(STEP_X) = SCALER(STEP_Y) = zoom == 100 ? (0x10000 + ratio - 1) / ratio : step;
    SCALER(FIRST_X) = ((width << 16) - SMALL_W * step) / 2;
    SCALER(FIRST_Y) = ((720 << 16) - h * step) / 2;
    SCALER(AVERAGE) = zoom == 100 ? 3 << 16 : 0;
}

static void scaler_interrupt(void)
{
    u32 flags = SCALER(S_FLAGS), i, first = turn;
    SCALER(S_FLAGS) = flags;
    seen |= flags;
    for (i = 0; i < 2; i++) if (flags & SMALL_OVER << (first ^ i)) small_over(first ^ i);
    first = large_turn;
    for (i = 0; i < 2; i++) if (flags & LARGE_OVER << (first ^ i)) large_over(first ^ i);
    if (zoom != zoom_used && !(SCALER(CONTROL) >> 28)) {    /* the last change has been taken over; this one is used from the next picture on */
        set_zoom();
        SCALER(CONTROL) = GO | TAKE_OVER;
    }
}

static bool scaler_reset(void)                              /* stopped, without memory. false = it still holds a buffer */
{
    u32 i, held = 0;
    SCALER(CONTROL) = HALT;
    SCALER(S_EVENTS) = 0;
    SCALER(S_FLAGS) = 0xFFFEFFFF;
    SCALER(CONTROL) = 0;
    for (i = 0; i < 2; i++) held += !hand_in(SMALL + 4 * i, NOWHERE) + !hand_in(LARGE + 4 * i, NOWHERE);        /* the reset leaves the addresses */
    return !held;
}

static void scaler_start(void)
{
    static const u8 zero[] = { 0x04, 0x08, 0x0C, 0x18, 0x1C, 0x30, 0x34, 0x3C, 0x50, 0x60, 0xB0, 0xB4, 0xC0, 0xC4, 0xD0, 0xD4 };
    const u32 h = 720 / (width / SMALL_W);
    u32 i;
    scaler_reset();
    for (i = 0; i < COUNT(zero); i++) SCALER(zero[i]) = 0;
    SCALER(FILTER) = (SCALER(FILTER) & ~0x133F3) | 0x2181;
    SCALER(SOURCE_W) = width - 1;
    SCALER(SOURCE_H) = 720 - 1;
    SCALER(WIDTH) = SMALL_W - 1;
    SCALER(HEIGHT) = h - 1;
    set_zoom();
    SCALER(BLOCK) = h;
    SCALER(UNKNOWN) = 0x8060;
    SCALER(SECOND) = 1 << 14 | 720;                         /* on, one block of all lines */
    for (i = 0; i < 2; i++) supply(i);
    SCALER(CONTROL) = GO & ~1;
    SCALER(S_EVENTS) = 0xFFFFBFFF;
    SCALER(CONTROL) = GO;
}

/* ================================================================ for everybody */

static void give_back(void *p, u32 bytes)
{
    if (p) cache_forget(p, bytes);                          /* the next owner cannot know that a unit has written there */
    mem_free(p);
}

static void release(void)
{
    u32 i;
    newest = 0;                                             /* nobody gets a picture any more that lies in free memory */
    while (sem_wait(&fresh, 0) || camera_large_ready(0)) ;  /* not sem_init: somebody may be waiting */
    done_count = 0;
    for (i = 0; i < BUFFERS; i++) { give_back(buffers[i], SMALL_BYTES); buffers[i] = 0; }
    width = 0;
}

static void off(void)                                       /* also after a start that has failed half way */
{
    u32 i;
    irq_disable(IRQ_SCALER);
    irq_disable(IRQ_PROCESSOR);
    scaler_reset();
    processor_reset();
    if (!asleep) {
        if (list_runs) list_wait();
        send((const u8[]){ 0x12, 0x44 }, 2);
    }
    for (i = 0; !scaler_reset() && i < 10; i++) sleep_ms(1);                          /* nothing arrives any more now. An unfinished picture */
    clocks_off();                                                                     /* may have kept its buffer until here */
    receiver_off();
    BUS(B_MODE) = 0;
    for (i = 0; i < 2; i++) if (large[i]) { cache_forget(large[i], LARGE_BYTES); large[i] = 0; }
}

void camera_stop(void)
{
    u32 state, i;
    if (!width) return;
    state = irq_off();
    stopping = true;
    seen = 0;
    for (i = 0; i < 2; i++) { hand_in(SMALL + 4 * i, NOWHERE); hand_in(LARGE + 4 * i, NOWHERE); }
    irq_restore(state);
    for (i = 0; i < 100 && (seen & ALL_OVER) != ALL_OVER; i++) sleep_ms(2);         /* each place once more. 200 ms if no pictures come */
    off();
    release();
}

static bool on(void)                                        /* from the very beginning. false = the sensor does not answer */
{
    u32 i, start;
    for (i = 0; i < BUFFERS; i++) spare[i] = buffers[i];
    spares = BUFFERS;
    mine[0] = mine[1] = small[0] = small[1] = newest = 0;
    orders[0] = orders[1] = 0;
    turn = large_turn = done_first = done_count = 0;
    pictures = lost = large_pictures = 0;
    good = stopping = list_runs = false;
    windows = picture_time = 0;
    until = 1;
    zoom = 100;
    now = choose(now.light);                                /* as in the last run, but perhaps with other mains */
    asleep = true;

    clocks_on();
    start = now_ms();
    processor_start();
    bus_open(false);
    i = now_ms() - start;
    if (i < 20) sleep_ms(20 - i);                           /* the sensor needs its clock for some time before it listens */
    if (!sensor_start()) return false;
    asleep = false;
    ISP(FRONT) = 0x10;
    ISP(RUN) = RUNS;
    scaler_start();
    irq_enable(IRQ_PROCESSOR);
    irq_enable(IRQ_SCALER);
    return true;
}

int camera_start(u32 w)
{
    u32 i, tries, start;
    if (w != 960 && w != 1280) return E_BAD_DATA;
    camera_stop();
    power_analog_on();
    scaler_reset();                                         /* another program may have left it running, and it writes into the RAM */
    for (i = 0; i < BUFFERS; i++) if (!(buffers[i] = mem_alloc(SMALL_BYTES))) { release(); return E_NO_MEMORY; }
    width = w;
    irq_set(IRQ_SCALER, scaler_interrupt);
    irq_set(IRQ_PROCESSOR, processor_interrupt);
    for (tries = 1; tries <= 3; tries++) {
        if (!on()) {
            off();
            log_line("camera: the sensor does not answer");
            break;
        }
        for (start = now_ms(); now_ms() - start < 400; sleep_ms(2)) if (picture_time) return 0;           /* it takes 119 ms */
        off();                                              /* the sensor sends something, but no pictures. It has happened, and nobody knows why */
        log_line("camera: no regular pictures, try %u", tries);
    }
    release();
    return E_HARDWARE;
}

u16 *camera_picture(u32 wait_ms)
{
    u32 state;
    u16 *p;
    if (!sem_wait(&fresh, wait_ms)) return 0;
    cache_flush();                                          /* what the caller has drawn has to be in the RAM before the unit writes there */
    state = irq_off();
    p = newest;
    if (p) {
        newest = 0;
        if (mine[1]) spare[spares++] = mine[1];
        mine[1] = mine[0];
        mine[0] = p;
        supply(turn ^ 1);                                   /* the other place is being filled now */
    }
    irq_restore(state);
    if (!p) return 0;
    cache_forget(p, SMALL_BYTES);
    if (width == 1280) {                                    /* the caller may have drawn there */
        memset(p, 0, BAR * SMALL_W * 2);
        memset(p + (SMALL_H - BAR) * SMALL_W, 0, BAR * SMALL_W * 2);
    }
    return p;
}

void camera_zoom(u32 percent) { zoom = MIN(MAX(percent, 100), 400); }               /* the interrupt does it */
void camera_mains(u32 hz) { mains = hz == 60 ? 60 : 50; }                           /* judge() notices it */

int camera_large(u8 *to)
{
    u32 state, open;
    int r = 0;
    if (!width) return E_NOT_THERE;
    if ((u32)to & 31) return E_BAD_DATA;
    cache_flush();
    state = irq_off();
    open = !!large[0] + !!large[1] + !!orders[0] + !!orders[1];
    if (open == 2 || open + done_count == COUNT(done)) r = E_BUSY;
    else {
        orders[orders[0] ? 1 : 0] = to;
        place(large_turn ^ 1);
    }
    irq_restore(state);
    return r;
}

u8 *camera_large_ready(u32 wait_ms)
{
    u32 state;
    u8 *p = 0;
    if (!sem_wait(&large_fresh, wait_ms)) return 0;
    state = irq_off();
    if (done_count) {
        p = done[done_first];
        done_first = (done_first + 1) % COUNT(done);
        done_count--;
    }
    irq_restore(state);
    if (p) cache_forget(p, LARGE_BYTES);
    return p;
}

void camera_get_info(struct camera_info *i)
{
    i->pictures = pictures;
    i->lost = lost;
    i->large = large_pictures;
    i->lines = now.lines;
    i->gain = (16 + (now.gain & 15)) << (now.gain >> 4) << 2;
    i->red = red >> 4;
    i->blue = blue >> 4;
    i->brightness = MIN(brightness >> 4, 255);
}
