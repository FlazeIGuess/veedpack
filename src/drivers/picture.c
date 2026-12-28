/* VeedPack: the two JPEG units and scaler 0. Registers and the order of all steps: docs/hardware/jpeg.md and scaler.md
 *
 * Unit 0 only encodes and unit 1 only decodes, so a film can be recorded while pictures are shown. The decoder cannot make RGB565 and
 * cannot change the size, the scaler can do both. They work hand in hand (jpeg_draw): the decoder fills two places of 32 lines in turn,
 * the scaler empties them. So the largest photo needs 1 MB and not 96.
 *
 * A unit belongs to one thread at a time (take). Its interrupt wakes this thread. If nothing happens for PATIENCE, the job is given up.
 * Every job begins and ends with a reset, so whatever has gone wrong is over with the next picture. */
#include "drv.h"

/* How whole pictures get smaller: 1 = by averaging all dots, 0 = by leaving some out, so that thin lines get lost. If the width is no multiple of 16 (4:1:1 and
 * files with MCUs of 8 dots: of 32), every line in the RAM has some dots more; then it averages only from line to line. The scaler cannot leave these dots
 * out: measured, they get into the first ones of every line, and if the part begins somewhere else, the job never ends */
#define AVERAGE 1
#define GRID 8                                              /* the scaler only writes lines with a multiple of so many dots */

#define PATIENCE 1000                                       /* ms without any event */
#define LAST_PATIENCE 100                                   /* the same after the unit has asked for more data than the file has */
#define LOOK 10                                             /* ms between two looks at the flags, in case an interrupt gets lost */
#define LARGEST 0x1FF0                                      /* dots in each direction */
#define LINES 32                                            /* of a block between decoder and scaler */

/* ---- registers of the JPEG units, both have the same ---- */
#define ENCODER_AT 0xD0700000
#define DECODER_AT 0xD0400000
#define JPEG(at, o) REG((at) + (o))
#define JPEG0(o) JPEG(ENCODER_AT, o)
#define JPEG1(o) JPEG(DECODER_AT, o)
enum { INTERVAL = 0x1220, WIDTH = 0x12C4, HEIGHT = 0x12CC, PICTURE = 0x2380, PICTURE_CB = 0x2384, PICTURE_CR = 0x2388, PIECE = 0x238C,
       CONTROL = 0x23C0, ROOM = 0x23C4, DATA = 0x23CC, CONTROL_2 = 0x23D0, BLOCKS = 0x23D4, TOTAL = 0x23D8, RESET = 0x23DC, TELL = 0x23E0,
       FLAGS = 0x23E4, WRITTEN = 0x23F4 };
/* CONTROL: these and one sampling */
enum { ENCODE = 1 << 0, DECODE = 1 << 1, IN_LINES = 1 << 7, GO = 1 << 12, PACKED = 1 << 13, ENCODING = 1 << 14, TWICE = 3 << 19,
       DECODING = 1 << 26 };                                /* never without it: the decoder would hang */
enum { S444 = 0x00, S422 = 0x10, S420 = 0x20, S411 = 0x30, S422_VERTICAL = 0x50,
       GREY = 0x40 };                                       /* never goes to the unit, see "files that are written again". Together with IN_LINES it would stop the whole chip */
enum { ENCODED = 1 << 0, DECODED = 1 << 1, BLOCK = 1 << 2, USED_UP = 1 << 3, ERROR = 1 << 4, FULL = 1 << 6, ALL = 0x17F };                 /* FLAGS and TELL */
#define NOWHERE 0xF8500000                                  /* what is written there disappears */

/* ---- registers of the scaler ---- */
#define SCALER_AT 0xD1300000
#define SCALER(o) REG(SCALER_AT + (o))
enum { ACTION = 0x00, OUTSIDE = 0x04, TO_WIDTH = 0x08, TO_HEIGHT = 0x0C, STEP_X = 0x10, STEP_Y = 0x14, FIRST_X = 0x18, FIRST_Y = 0x1C, FROM_WIDTH = 0x20,
       FROM_HEIGHT = 0x24, TO_A = 0x28, TO_B = 0x2C, PIECES = 0x30, UNKNOWN = 0x38, MEAN = 0x3C, FROM = 0x48, EVENTS_ON = 0x80, EVENTS = 0x84, FILTER = 0xC8 };
enum { START = 1 << 0, NEXT = 1 << 1, STOP = 1 << 2, FROM_RAM = 4 << 4 };           /* ACTION; the layouts are at 8 (result) and 16 (source) */
enum { DONE = 1 << 1, EMPTY = 1 << 8 };                     /* EVENTS; EMPTY: it has used up its block and waits for the next one */
#define ALL_EVENTS 0xFFFEFFFF

/* ---------------------------------------------------------------- whom the units belong to, and waiting */

static void encoder_interrupt(void), decoder_interrupt(void), scaler_interrupt(void);

static struct unit {
    u32 at, source;                                         /* registers, number of the interrupt */
    void (*interrupt)(void);
    struct mutex lock;
    struct sem event;
    u32 events;                                             /* only the scaler: what has come and has not been fetched by wait_for */
} encoder = { .at = ENCODER_AT, .source = 0x37, .interrupt = encoder_interrupt },
  decoder = { .at = DECODER_AT, .source = 0x34, .interrupt = decoder_interrupt },
  scaler = { .at = SCALER_AT, .source = 0x20, .interrupt = scaler_interrupt };

static u32 scaler_look(void)
{
    u32 events = SCALER(EVENTS);
    SCALER(EVENTS) = events;
    scaler.events |= events;
    return events;
}

static void interrupt(struct unit *u, u32 came)
{
    if (!came) irq_disable(u->source);                      /* a cause that we do not know and cannot switch off. wait_for allows it again */
    sem_post(&u->event);
}

static void jpeg_interrupt(struct unit *u)
{
    u32 came = JPEG(u->at, FLAGS) & (JPEG(u->at, TELL) | ERROR);
    JPEG(u->at, TELL) &= ~came;                             /* the flags stay: without them the unit would go on */
    if (came & ERROR) JPEG(u->at, FLAGS) = ERROR;           /* nobody wants it (see decoder_block), and it is unknown whether it can be switched off */
    interrupt(u, came);
}

static void encoder_interrupt(void) { jpeg_interrupt(&encoder); }
static void decoder_interrupt(void) { jpeg_interrupt(&decoder); }
static void scaler_interrupt(void) { interrupt(&scaler, scaler_look()); }

static void take(struct unit *u)                            /* for this thread; whoever needs two of them takes the scaler last */
{
    mutex_lock(&u->lock);
    sem_init(&u->event, 0);
    irq_set(u->source, u->interrupt);
}

static u32 look(struct unit *u, u32 wanted)
{
    u32 state, came;
    if (u != &scaler) return JPEG(u->at, FLAGS) & wanted;
    state = irq_off();
    scaler_look();
    came = scaler.events & wanted;
    scaler.events &= ~came;
    irq_restore(state);
    return came;
}

static u32 wait_for(struct unit *u, u32 wanted, u32 limit_ms)                       /* returns the flags that have come, 0 = the time is over */
{
    static u32 times;
    u32 start = now_ms(), came;
    while (!(came = look(u, wanted)) && now_ms() - start < limit_ms) {
        irq_enable(u->source);
        sem_wait(&u->event, LOOK);
    }
    if (!came && limit_ms == PATIENCE && times++ < 10) log_line("picture: unit %x is silent, waiting for %x", u->at, wanted);             /* the log is short */
    return came;
}

/* ---------------------------------------------------------------- the head of a file */

struct head {
    u32 w, h, interval, start;                              /* dots; MCUs between restart markers; where the data begin */
    u32 sampling, cell_w, cell_h;                           /* size of an MCU in dots */
    u32 line, lines;                                        /* what the decoder makes of it: whole MCUs, and always a multiple of 32 dots if they have 8 */
    const u8 *divisors[2];                                  /* for brightness and for colour: 64 numbers in the order of the file */
    const u8 *huffman[4];                                   /* DC, AC of brightness, DC, AC of colour: 16 numbers of codes, then the values */
};

/* What our own files have in front of the data. The Huffman tables are those of the standard (Annex K); films of other cameras often
 * leave them out and mean these. Size and divisors are filled in by jpeg_encode. */
enum { DIVISORS_AT = 5, SIZE_AT = 139, HUFFMAN_AT = 157, HUFFMAN_BYTES = 416 };
static u8 head[] = {
    0xFF, 0xDB, 0, 132, [69] = 1,
    [134] = 0xFF, 0xC0, 0, 17, 8, 0, 0, 0, 0, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1,
    0xFF, 0xC4, 0x01, 0xA2,
    0x00, 0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,
    0x10, 0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125,
    0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07, 0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xA1, 0x08,
    0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0, 0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28,
    0x29, 0x2A, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59,
    0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
    0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6,
    0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2,
    0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA,
    0x01, 0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,
    0x11, 0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119,
    0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71, 0x13, 0x22, 0x32, 0x81, 0x08, 0x14, 0x42, 0x91,
    0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33, 0x52, 0xF0, 0x15, 0x62, 0x72, 0xD1, 0x0A, 0x16, 0x24, 0x34, 0xE1, 0x25, 0xF1, 0x17, 0x18, 0x19, 0x1A, 0x26,
    0x27, 0x28, 0x29, 0x2A, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58,
    0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
    0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4,
    0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA,
    0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA,
    0xFF, 0xDA, 0, 12, 3, 1, 0x00, 2, 0x11, 3, 0x11, 0, 63, 0,
};

static bool huffman_tables(const u8 *s, u32 n, const u8 *tables[2][4])              /* the content of a DHT segment; false = damaged */
{
    while (n >= 17) {
        u32 kind = s[0], values = 0, codes = 0, i;
        for (i = 1; i <= 16; i++) {
            values += s[i];
            codes = codes * 2 + s[i];
            if (codes >= 1u << i) return false;             /* more codes than there are numbers with i bits. The last number is no code in any file */
        }
        if (kind & 0xEC || values > (kind >> 4 ? 254 : 16) || values > n - 17) return false;                        /* the unit has room for 256; see also `keep` */
        tables[kind >> 4][kind & 3] = s + 1;
        s += 17 + values;
        n -= 17 + values;
    }
    return true;
}

/* Reads everything up to the data. No length in the file is trusted. E_FULL = the head is not complete, E_BAD_DATA = damaged, or a kind
 * that the unit cannot decode: progressive, arithmetic, 12 bits, 16 bit divisors, 4 colours, the colours in scans of their own */
static int parse(const u8 *d, u32 bytes, struct head *p)
{
    static const u8 samplings[][2] = { { 0x11, S444 }, { 0x21, S422 }, { 0x22, S420 }, { 0x41, S411 }, { 0x12, S422_VERTICAL } };    /* by the brightness */
    const u8 *divisors[4] = { 0 }, *huffman[2][4] = { { 0 } }, *frame = 0, *s;
    u32 at = 2, kind, n, i;
    bool grey;
    if (bytes < 2) return E_FULL;
    if (d[0] != 0xFF || d[1] != 0xD8) return E_BAD_DATA;
    huffman_tables(head + HUFFMAN_AT, HUFFMAN_BYTES, huffman);
    p->interval = 0;
    for (;;) {
        while (at < bytes && d[at] != 0xFF) at++;           /* some programs leave a few bytes between the segments */
        while (at < bytes && d[at] == 0xFF) at++;
        if (bytes - at < 3) return E_FULL;
        kind = d[at];
        if (kind < 2 || (kind >= 0xD0 && kind <= 0xD8)) { at++; continue; }        /* they have no length */
        n = d[at + 1] << 8 | d[at + 2];
        if (n < 2 || kind == 0xD9) return E_BAD_DATA;
        if (n > bytes - at - 1) return E_FULL;
        s = d + at + 3;
        at += 1 + n;
        n -= 2;
        if (kind == 0xDA) break;
        if (kind == 0xDB) for (; n >= 65; n -= 65, s += 65) {
            if (s[0] > 3) return E_BAD_DATA;
            divisors[s[0]] = s + 1;
        } else if (kind == 0xC4) {
            if (!huffman_tables(s, n, huffman)) return E_BAD_DATA;
        } else if (kind == 0xDD && n >= 2) p->interval = s[0] << 8 | s[1];
        else if (kind == 0xC0 || kind == 0xC1) {            /* C1 only allows more tables, the data are the same */
            if (n < 9 || s[0] != 8 || (s[5] != 1 && s[5] != 3) || n < 6u + 3 * s[5]) return E_BAD_DATA;
            frame = s;
        } else if (kind > 0xC1 && kind < 0xD0) return E_BAD_DATA;
    }
    if (!frame || n < 1 || s[0] != frame[5] || n < 4u + 2 * s[0]) return E_BAD_DATA;
    if (at >= bytes) return E_FULL;
    p->start = at;
    p->h = frame[1] << 8 | frame[2];
    p->w = frame[3] << 8 | frame[4];
    if (!p->w || !p->h || p->w > LARGEST || p->h > LARGEST) return E_BAD_DATA;
    grey = frame[5] == 1;
    p->sampling = GREY;
    p->cell_w = p->cell_h = 8;                              /* of grey files, whatever factors they claim */
    if (!grey) {
        for (i = 0; samplings[i][0] != frame[7]; i++) if (i + 1 == COUNT(samplings)) return E_BAD_DATA;
        if (frame[10] != 0x11 || frame[13] != 0x11 || s[4] != s[6]) return E_BAD_DATA;             /* both colours share their Huffman tables */
        p->sampling = samplings[i][1];
        p->cell_w = (frame[7] >> 4) * 8;
        p->cell_h = (frame[7] & 15) * 8;
    }
    i = p->cell_w == 16 ? 16 : 32;
    p->line = (p->w + i - 1) & ~(i - 1);
    p->lines = (p->h + p->cell_h - 1) & ~(p->cell_h - 1);
    if (p->line > LARGEST) return E_BAD_DATA;
    i = grey ? 0 : 3;                                       /* grey: the same ones for the colours, they are empty */
    p->divisors[0] = divisors[frame[8] & 3];
    p->divisors[1] = divisors[frame[8 + i] & 3];
    if (!p->divisors[1]) p->divisors[1] = divisors[frame[8 + 2 * i] & 3];
    i = grey ? 0 : 2;
    p->huffman[0] = huffman[0][s[2] >> 4 & 3];
    p->huffman[1] = huffman[1][s[2] & 3];
    p->huffman[2] = huffman[0][s[2 + i] >> 4 & 3];
    p->huffman[3] = huffman[1][s[2 + i] & 3];
    for (i = 0; i < 4; i++) if (!p->huffman[i] || !p->divisors[i / 2]) return E_BAD_DATA;
    return 0;
}

int jpeg_size(const u8 *data, u32 bytes, u32 *w, u32 *h)
{
    struct head p;
    int r = parse(data, bytes, &p);
    if (r) return r;
    *w = p.w;
    *h = p.h;
    return 0;
}

/* ---------------------------------------------------------------- what encoding and decoding have in common */

static bool jpeg_reset(u32 at)                              /* also stops a unit that is working */
{
    bool answers;
    JPEG(at, TELL) = 0;
    JPEG(at, RESET) = 0x10;
    answers = reg_wait(at + RESET, 0x10, 0x10, 10);
    JPEG(at, CONTROL) = 0;
    JPEG(at, 0x1238) = 0;
    JPEG(at, RESET) = 3;
    JPEG(at, RESET) = 0;
    JPEG(at, FLAGS) = ALL;
    return answers;
}

static bool jpeg_prepare(u32 at)
{
    bool answers = jpeg_reset(at) || jpeg_reset(at);        /* a unit that hangs does not answer, but it works again after the other steps */
    JPEG(at, CONTROL_2) = 0;
    JPEG(at, 0x1210) = 1;
    JPEG(at, INTERVAL) = 0;
    JPEG(at, DATA) = NOWHERE;
    JPEG(at, PICTURE) = NOWHERE;
    JPEG(at, PICTURE_CB) = NOWHERE;
    JPEG(at, PICTURE_CR) = NOWHERE;
    JPEG(at, PIECE) = 0;
    JPEG(at, BLOCKS) = 0;
    JPEG(at, ROOM) = 0x03FFFFFF;
    return answers;
}

static void jpeg_tables(u32 at, const struct head *p)
{
    static const u8 rows[64] = {                            /* place in a table that is written row by row, for every number in the order of the file */
        0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
        35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63 };
    static const struct { u16 codes, values, room; } places[4] = {
        { 0x3000, 0x3080, 16 }, { 0x3200, 0x4000, 256 }, { 0x3100, 0x3180, 16 }, { 0x3280, 0x4400, 256 } };
    u32 i, k;
    for (k = 0; k < 2; k++) for (i = 0; i < 64; i++) JPEG(at, k * 0x100 + rows[i] * 4) = p->divisors[k][i];
    for (k = 0; k < 4; k++) {
        const u8 *counts = p->huffman[k];
        u32 code = 0, number = 0;
        for (i = 0; i < 16; i++) {
            JPEG(at, places[k].codes + i * 4) = code & 0xFFFF;
            JPEG(at, places[k].codes + 0x40 + i * 4) = number;
            number += counts[i];
            code = (code + counts[i]) * 2;
        }
        for (i = 0; i < places[k].room; i++) JPEG(at, places[k].values + i * 4) = i < number ? counts[16 + i] : 0;
    }
}

/* ---------------------------------------------------------------- encoding */

static void head_for(u32 w, u32 h, u32 quality)             /* films ask for the same one 25 times per second, so it is kept */
{
    static const u8 best[128] = {                           /* divisors of Annex K, in the order of the file */
        16, 11, 12, 14, 12, 10, 16, 14, 13, 14, 18, 17, 16, 19, 24, 40, 26, 24, 22, 22, 24, 49, 35, 37, 29, 40, 58, 51, 61, 60, 57, 51,
        56, 55, 64, 72, 92, 78, 64, 68, 87, 69, 55, 56, 80, 109, 81, 87, 95, 98, 103, 104, 103, 62, 77, 113, 121, 112, 100, 120, 92, 101, 103, 99,
        17, 18, 18, 24, 21, 24, 47, 26, 26, 47, 99, 66, 56, 66, [78 ... 127] = 99 };
    static u32 size_now, quality_now;
    u32 scale = quality < 50 ? 5000 / quality : 200 - 2 * quality, size = h << 16 | w, i;
    if (size == size_now && quality == quality_now) return;
    size_now = size;
    quality_now = quality;
    for (i = 0; i < 128; i++) head[DIVISORS_AT + i + i / 64] = MIN(MAX((best[i] * scale + 50) / 100, 1), 255);
    for (i = 0; i < 4; i++) head[SIZE_AT + i] = size >> (24 - 8 * i);
}

static u32 write_head(const struct jpeg_order *o)           /* returns its length, a multiple of 32; 0 = no room */
{
    static const u8 jfif[] = { 0xFF, 0xE0, 0, 16, 'J', 'F', 'I', 'F', 0, 1, 1, 0, 0, 1, 0, 1, 0, 0 };           /* some programs want to see this or Exif */
    const void *first = o->extra ? o->extra : jfif;
    u32 bytes = o->extra ? o->extra_bytes : sizeof jfif, fill = -(2 + bytes + sizeof head) & 31;
    u8 *p = o->to;
    if (fill && fill < 4) fill += 32;                       /* the shortest comment */
    if (2 + bytes + fill + sizeof head >= o->room) return 0;
    *p++ = 0xFF;
    *p++ = 0xD8;
    memcpy(p, first, bytes);
    p += bytes;
    if (fill) {
        memset(p, ' ', fill);
        p[0] = 0xFF;
        p[1] = 0xFE;
        p[2] = 0;
        p[3] = fill - 2;
        p += fill;
    }
    memcpy(p, head, sizeof head);
    return p + sizeof head - o->to;
}

static bool ends_here(const u8 *data, u32 bytes)            /* are the last bytes of a full buffer the end marker? It can stand nowhere else in the data */
{
    const u8 *end = data + bytes;
    u32 i;
    cache_forget(data, bytes);
    for (i = 2; i <= 17; i++) if (end[-i] == 0xFF && end[1 - i] == 0xD9) return true;
    return false;
}

/* The unit takes whole rows of 16 lines. If h is no multiple of 16, it also reads the lines that follow in the RAM, up to the next multiple:
 * they have to be part of the buffer. Nobody sees them, but the last visible lines look best if they repeat the last one.
 * picture: a multiple of 8, better of 32. twice: measured with w = 320, which is right, and 1920, which is not; the limit is somewhere in between */
int jpeg_encode(const struct jpeg_order *o)
{
    struct head p;
    u32 w = o->w << o->twice, h = o->h << o->twice, lines = (o->h + 15) & ~15, start, room, came;
    u32 control = ENCODING | IN_LINES | S420 | (o->twice ? TWICE : 0);
    int r = E_HARDWARE;
    if (!w || !h || o->w & 15 || o->h & 1 || w > LARGEST || h > LARGEST || (u32)o->picture & 7 || (u32)o->to & 31 || o->room & 15
        || (o->twice && o->w > 640)) return E_BAD_DATA;
    take(&encoder);
    head_for(w, h, MIN(MAX(o->quality, 1), 100));
    start = write_head(o);
    if (!start) r = E_FULL;
    else if (parse(o->to, o->room, &p)) r = E_BAD_DATA;     /* the extra segments are none */
    else if (jpeg_prepare(ENCODER_AT)) {
        room = o->room - start;
        jpeg_tables(ENCODER_AT, &p);
        JPEG0(CONTROL) = IN_LINES | S420;
        JPEG0(WIDTH) = o->w;
        JPEG0(HEIGHT) = o->h;
        JPEG0(PICTURE) = (u32)o->picture;
        JPEG0(PICTURE_CB) = 0;
        JPEG0(PICTURE_CR) = 0;
        JPEG0(PIECE) = 1u << 31 | o->w * lines * 2;         /* more than there is, so that it never asks for the next piece */
        JPEG0(FLAGS) = USED_UP;
        JPEG0(TELL) = USED_UP;
        JPEG0(DATA) = (u32)o->to + start;
        JPEG0(ROOM) = MIN(room, 0x03FFFFF0);
        JPEG0(CONTROL) = control;
        JPEG0(CONTROL_2) = 0;
        JPEG0(TOTAL) = o->w * lines / 2 * (o->twice ? 12 : 3);
        JPEG0(WIDTH) = w;                                   /* only now the size of the finished picture */
        JPEG0(HEIGHT) = h;
        JPEG0(FLAGS) = JPEG0(FLAGS);
        JPEG0(TELL) = ENCODED | USED_UP | FULL;
        cache_flush();
        JPEG0(CONTROL) = control | GO | ENCODE;
        came = wait_for(&encoder, ENCODED | FULL, PATIENCE);
        if (came == FULL && ends_here(o->to + start, room)) came = wait_for(&encoder, ENCODED, PATIENCE);           /* it fits exactly: "done" follows by itself */
        r = came & ENCODED ? (int)(start + JPEG0(WRITTEN)) : came ? E_FULL : E_TIMEOUT;
        jpeg_reset(ENCODER_AT);
        cache_forget(o->to + start, room);
    }
    mutex_unlock(&encoder.lock);
    return r;
}

/* ---------------------------------------------------------------- scaler */

struct walk { u32 first, step; bool average; };             /* how it goes over the source in one direction, in 1/65536 dots */

struct scaling {
    u32 from, from_layout, line, lines;                     /* the source in RAM: dots in a line, lines */
    struct walk x, y;
    u32 to, to_layout, w, h, to_line;                       /* to_line: dots from one line to the next */
    u32 blocks;                                             /* for PIECES: how the source comes */
    void *between;                                          /* see place_open */
};

/* `in` dots become `out`. all: the whole source is used. The scaler can stand between two dots, there it mixes them. Behind the last one everything is black */
static struct walk walk(u32 in, u32 out, bool all)
{
    struct walk k = { 0, (in << 16) / out, false };
    if (out >= in) k.step = MAX(((in - 1) << 16) / MAX(out - 1, 1), 1);             /* from the first dot to the last one */
    else if (AVERAGE && all) {
        k.average = true;
        k.step = ((out << 16) + in - 1) / in;
    } else k.first = (k.step - 0x10000) / 2;                /* the middle of the dots that each one stands for. Half the size: the average of two */
    return k;
}

static void scaler_stop(u32 how)
{
    SCALER(ACTION) = how;
    SCALER(EVENTS_ON) = 0;
    SCALER(EVENTS) = ALL_EVENTS;
    SCALER(ACTION) = 0;
}

static void scaler_prepare(const struct scaling *s)         /* everything but the start */
{
    static const u8 unused[] = { 0x34, 0x50, 0x60, 0xB0, 0xB4, 0xC0, 0xC4, 0xD0, 0xD4 };
    u32 i, w = (s->w + GRID - 1) & ~(GRID - 1);             /* it would do that itself, and then the lines would be too long */
    scaler_stop(STOP);
    scaler.events = 0;
    for (i = 0; i < COUNT(unused); i++) SCALER(unused[i]) = 0;
    reg_change(SCALER_AT + FILTER, 0x133F3, 0x10000);
    SCALER(ACTION) = FROM_RAM | s->from_layout << 16 | s->to_layout << 8;
    SCALER(FROM) = s->from;
    SCALER(TO_A) = s->to;
    SCALER(TO_B) = s->to;
    SCALER(FROM_WIDTH) = s->line - 1;
    SCALER(FROM_HEIGHT) = s->lines - 1;
    SCALER(TO_WIDTH) = (s->to_line - w) << 16 | (w - 1);
    SCALER(TO_HEIGHT) = (s->w > s->line) << 17 | (s->h - 1);
    SCALER(STEP_X) = s->x.step;
    SCALER(STEP_Y) = s->y.step;
    SCALER(FIRST_X) = s->x.first;
    SCALER(FIRST_Y) = s->y.first;
    SCALER(PIECES) = s->blocks | s->h;
    SCALER(MEAN) = s->x.average << 16 | s->y.average << 17;
    SCALER(OUTSIDE) = 0x80008080;                           /* black */
    SCALER(UNKNOWN) = 0x8020;
    SCALER(EVENTS_ON) = 0xFFFFBFFF;
}

static void scaler_go(u32 action)                           /* START or NEXT */
{
    cache_flush();                                          /* it reads what the processor has written */
    SCALER(ACTION) |= action;
}

/* RGB565 may go to any place in a larger picture. If places, widths and lines are multiples of 32 bytes, the scaler writes it there. Everything
 * else gets a buffer in between, where every line has room for the dots that the scaler adds (GRID), and the processor copies it. So the
 * scaler never writes into a cache line while somebody else changes the other half of it. */
static bool place_open(struct scaling *s, u16 *to, u32 line)                        /* false = no memory */
{
    s->between = 0;
    if (((u32)to | s->w * 2 | line * 2) & 31) {
        line = (s->w + 15) & ~15;
        if (!(to = s->between = mem_alloc(line * s->h * 2))) return false;
    }
    s->to = (u32)to;
    s->to_layout = LAYOUT_RGB565;
    s->to_line = line;
    return true;
}

static void place_close(struct scaling *s, u16 *to, u32 line)
{
    const u16 *from = (const u16 *)s->to;
    u32 y;
    cache_forget(from, s->h * s->to_line * 2);
    if (s->between) for (y = 0; y < s->h; y++) memcpy(to + y * line, from + y * s->to_line, s->w * 2);
    mem_free(s->between);
}

/* from: a multiple of 32. For the layouts 422 and 420 `to` is a multiple of 32 and to_w of 16. After an error the target may contain anything */
int picture_scale(const struct scale_job *j)
{
    bool rgb = j->to_layout == LAYOUT_RGB565;
    struct scaling s = { .from = (u32)j->from, .from_layout = j->from_layout, .line = j->from_w, .lines = j->from_h,
                         .to = (u32)j->to, .to_layout = j->to_layout, .w = j->to_w, .h = j->to_h, .to_line = j->to_w };
    int r = E_NO_MEMORY;
    if ((j->from_layout != LAYOUT_422 && j->from_layout != LAYOUT_420) || s.from & 31 || s.line & 15 || s.line > LARGEST || s.lines > LARGEST
        || (j->from_layout == LAYOUT_420 && s.lines & 1) || !s.w || !s.h || s.w > LARGEST || s.h > LARGEST
        || !j->w || !j->h || j->w > s.line || j->x > s.line - j->w || j->h > s.lines || j->y > s.lines - j->h) return E_BAD_DATA;
    if (rgb) {
        if (j->to_line < s.w || j->to_line > LARGEST) return E_BAD_DATA;
    } else if ((j->to_layout != LAYOUT_422 && j->to_layout != LAYOUT_420) || s.to & 31 || s.w & 15 || (j->to_layout == LAYOUT_420 && s.h & 1)) return E_BAD_DATA;
    s.x = walk(j->w, s.w, j->w == s.line);
    s.y = walk(j->h, s.h, j->h == s.lines);
    s.x.first += j->x << 16;
    s.y.first += j->y << 16;
    take(&scaler);
    if (!rgb || place_open(&s, j->to, j->to_line)) {
        scaler_prepare(&s);
        scaler_go(START);
        r = wait_for(&scaler, DONE, PATIENCE) ? 0 : E_TIMEOUT;
        scaler_stop(0);
        if (rgb) place_close(&s, j->to, j->to_line);
        else cache_forget(j->to, j->to_layout == LAYOUT_420 ? s.w * s.h / 2 * 3 : s.w * s.h * 2);
    }
    mutex_unlock(&scaler.lock);
    return r;
}

/* ---------------------------------------------------------------- files that are written again
 *
 * Two kinds of files are too much for the decoder. Those without colours: it has a mode for them, but nobody understands yet what it writes then. And those
 * with MCUs of 8 dots if a line has no multiple of 4 of them: then it writes to wrong places, also behind its buffer. So the processor makes another file
 * with the same picture, piece by piece while the decoder is working: every MCU gets two empty blocks for Cb and Cr, or every line gets empty MCUs at its
 * end. Nobody sees them, the scaler leaves them out. An empty block has the same brightness or colour everywhere, the one of the block before.
 *
 * All codes of a block stay as they are, only its first number (DC) is written anew: it is the difference to the block before, but behind a restart marker
 * the difference to 0. The new file has no markers, because with the empty MCUs they would not come at regular distances any more. What is damaged becomes
 * grey up to the next marker of the old file, so the decoder always gets a complete file without mistakes. */

#define REWRITTEN 4096                                      /* bytes of a piece */
#define REWRITTEN_MORE 2048                                 /* the longest MCU: 4 blocks with 64 codes of 31 bits, all its bytes are FF and need a 0 behind them. And the end of the file */
#define THE_END 64                                          /* of a block: all numbers that are missing are 0 */

struct stream {
    u32 window, have;                                       /* the next bits of the old file, the first one on top, zeros behind them; so many are there */
    u32 out, waiting;                                       /* the last bits of the new file; so many are not in the piece yet */
    u8 *to;                                                 /* the next place in the piece */
};

struct rewriting {
    u8 piece[REWRITTEN + REWRITTEN_MORE];                   /* the next one for the decoder */
    u8 tables[4][16 + 256], divisors[2][64];                /* of the file: its next piece may overwrite the head */
    u16 quick[2][256];                                      /* step_at for the next 8 bits, 0 = the code is longer, or there is none */
    u32 sizes[12], end[2];                                  /* code_for the size of a first number, and for the end of a block */
    struct stream s;
    struct jpeg_source made;                                /* what the decoder gets; rewrite_more makes it from: */
    const struct jpeg_source *file;
    const u8 *from, *to;                                    /* the rest of its last piece */
    int error;                                              /* what it has said */
    bool last, lost, damaged, grey;                         /* it has no further piece; nothing can be read up to the next marker; that has happened; it has no colours */
    u32 marker, interval, left;                             /* the data have ended with this one, 0 = not yet; MCUs from one to the next; until the next one */
    u32 x, across, line, rows, high;                        /* MCUs: the next one in its line, in a line of the old file, of the new one; lines that are missing; blocks of brightness in an MCU */
    s32 dc[3], new_dc[3];                                   /* first number of the last block: in the old file (0 behind a marker), in the new one */
};

static u32 code_at(const u8 *t, u32 bits)                   /* the code at the beginning of these 32 bits -> its length << 8 | its value, 0 = there is none */
{
    u32 n, first = 0, values = 16;
    for (n = 0; n < 16; n++) {                              /* the codes with the same length are consecutive numbers */
        u32 number = (bits >> (31 - n)) - first;
        if (number < t[n]) return (n + 1) << 8 | t[values + number];
        values += t[n];
        first = (first + t[n]) * 2;
    }
    return 0;
}

static u32 step_at(const u8 *t, u32 bits)                   /* the same for AC tables -> how many of the 64 numbers this code is for << 8 | its length with the number behind it. 0 = there is none */
{
    u32 code = code_at(t, bits), size = code & 15, zeros = code >> 4 & 15;          /* the number has so many bits, and so many zeros are in front of it */
    if (!code) return 0;
    return (size || zeros == 15 ? zeros + 1 : THE_END) << 8 | ((code >> 8) + size);
}

static u32 code_for(const u8 *t, u32 value)                 /* the other way round -> length << 16 | code */
{
    const u8 *v = t + 16;
    u32 n, i, code = 0;
    for (n = 0; n < 16; n++, code *= 2) for (i = 0; i < t[n]; i++, code++) if (*v++ == value) return (n + 1) << 16 | code;
    return 0;
}

static int rewrite_byte(struct rewriting *g)                /* the next byte of the file, -1 = there is none */
{
    if (g->from == g->to) {
        int n = g->last ? 0 : g->file->more(g->file->who, g->file->data, g->file->bytes);
        if (n < 0) g->error = n;
        if (n < (int)g->file->bytes) g->last = true;
        if (n <= 0) return -1;
        g->from = g->file->data;
        g->to = g->from + n;
    }
    return *g->from++;
}

static void rewrite_fill(struct rewriting *g)               /* the window gets at least 25 bits, if the data do not end before */
{
    const u8 *from = g->from, *to = g->to;
    u32 window = g->s.window, have = g->s.have;
    if (g->marker) return;
    while (have <= 24) {
        int byte, next = 0;
        if (from != to && *from != 0xFF) byte = *from++;
        else {
            g->from = from;
            byte = rewrite_byte(g);
            if (byte == 0xFF) do next = rewrite_byte(g); while (next == 0xFF);      /* FF 00 is a byte FF, everything else a marker */
            from = g->from;
            to = g->to;
            if (byte < 0 || next) {
                g->marker = next > 0 ? next : 0xD9;
                break;
            }
        }
        window |= (u32)byte << (24 - have);
        have += 8;
    }
    g->from = from;
    g->s.window = window;
    g->s.have = have;
}

static u32 rewrite_get(struct rewriting *g, u32 n)          /* the next n bits, at most 16. Behind the end of the data there are zeros */
{
    u32 bits;
    if (n > g->s.have) rewrite_fill(g);
    if (n > g->s.have) {
        g->lost = true;
        g->s.have = n;
    }
    bits = g->s.window >> 1 >> (31 - n);                    /* n may be 0 */
    g->s.window <<= n;
    g->s.have -= n;
    return bits;
}

static inline void put(struct stream *s, u32 bits, u32 n)   /* at most 25 */
{
    s->out = s->out << n | bits;
    for (s->waiting += n; s->waiting >= 8;) {
        u32 byte = s->out >> (s->waiting -= 8) & 0xFF;
        *s->to++ = byte;
        if (byte == 0xFF) *s->to++ = 0;
    }
}

static void rewrite_put(struct rewriting *g, u32 bits, u32 n) { put(&g->s, bits, n); }                  /* smaller, for everything that is not in a hurry */

static void rewrite_block(struct rewriting *g, u32 part, bool real)                 /* part: 0 = brightness, 1 = Cb, 2 = Cr. real: the file has this block */
{
    u32 colour = part > 0, k = 1, code, n;                  /* k: so many of the 64 numbers are done */
    s32 dc = g->new_dc[part], d;
    if (real) {
        if (!g->lost) {
            rewrite_fill(g);
            code = code_at(g->tables[colour * 2], g->s.window);
            n = code & 0xFF;                                /* the difference has so many bits */
            if (!code || n >= COUNT(g->sizes)) g->lost = true;
            else {
                rewrite_get(g, code >> 8);
                d = rewrite_get(g, n);
                g->dc[part] += d < 1 << n >> 1 ? d - (1 << n) + 1 : d;              /* those that begin with a 0 are negative */
            }
        }
        dc = g->lost ? 0 : MIN(MAX(g->dc[part], -1024), 1023);                      /* 0 = grey */
    }
    d = dc - g->new_dc[part];
    g->new_dc[part] = dc;
    for (n = 0; (d < 0 ? -d : d) >> n; n++);
    code = g->sizes[n];
    rewrite_put(g, (code & 0xFFFF) << n | ((d + (d >> 31)) & ((1 << n) - 1)), (code >> 16) + n);
    if (real && !g->lost) {
        struct stream s = g->s;                             /* in registers: this loop needs most of the time */
        for (code = 0; k < 64; k += code >> 8) {
            if (s.have < 16) {
                g->s = s;
                rewrite_fill(g);
                s = g->s;
            }
            code = g->quick[colour][s.window >> 24];
            if (!code && !(code = step_at(g->tables[colour * 2 + 1], s.window))) break;
            if (k + (code >> 8) > 64) break;                /* the end, or damaged */
            n = code & 0xFF;
            if (n <= s.have && n <= 25) {
                put(&s, s.window >> (32 - n), n);
                s.window <<= n;
                s.have -= n;
            } else {                                        /* a very long one, or the data end here */
                u32 half = MIN(n, 16);
                g->s = s;
                rewrite_put(g, rewrite_get(g, half), half);
                rewrite_put(g, rewrite_get(g, n - half), n - half);
                s = g->s;
                if (g->lost) { k += code >> 8; break; }
            }
        }
        g->s = s;
        if (k < 64) {
            if (code >> 8 == THE_END) rewrite_get(g, code & 0xFF);
            else g->lost = true;
        }
    }
    if (k < 64) rewrite_put(g, g->end[colour] & 0xFFFF, g->end[colour] >> 16);
}

static void rewrite_restart(struct rewriting *g)            /* here the file has a marker. If it was damaged before, this is the next one that can be found */
{
    while ((g->marker & 0xF8) != 0xD0 && g->marker != 0xD9) {
        g->s.window = g->s.have = g->marker = 0;
        rewrite_fill(g);
    }
    g->lost = g->marker == 0xD9;                            /* the end of the file */
    if (!g->lost) g->marker = 0;
    g->s.window = g->s.have = 0;
    g->left = g->interval;
    memset(g->dc, 0, sizeof g->dc);
}

static int rewrite_more(void *who, void *to, u32 bytes)     /* see struct jpeg_source. Always fills its own piece */
{
    struct rewriting *g = who;
    u8 *full = g->piece + REWRITTEN;
    u32 i;
    (void)to, (void)bytes;
    if (g->s.to >= full) {                                  /* the last MCU was too long for the piece before */
        g->s.to -= REWRITTEN;
        memcpy(g->piece, full, g->s.to - g->piece);
    }
    while (g->s.to < full && g->rows) {
        bool real = g->x < g->across;
        if (real && !g->left) rewrite_restart(g);
        for (i = 0; i < g->high; i++) rewrite_block(g, 0, real);
        for (i = 1; i < 3; i++) rewrite_block(g, i, real && !g->grey);
        g->left -= real;
        g->damaged |= g->lost;
        if (++g->x < g->line) continue;
        g->x = 0;
        if (--g->rows) continue;
        i = -g->s.waiting & 7;                              /* the end: ones up to the next byte, the marker, zeros because the length has to be a multiple of 16 */
        rewrite_put(g, (1 << i) - 1, i);
        *g->s.to++ = 0xFF;
        *g->s.to++ = 0xD9;
        while ((g->s.to - g->piece) & 31) *g->s.to++ = 0;
    }
    return g->error ? g->error : (int)MIN(g->s.to - g->piece, REWRITTEN);
}

static const u8 *keep(u8 *to, const u8 *table)              /* 16 numbers of codes, then the values. If the file never needs a value 0, it gets the last code: */
{
    u32 n = 16, i;                                          /* for AC tables this is the end of a block, and the empty ones need it. parse has made sure that there is room */
    for (i = 0; i < 16; i++) n += table[i];
    memcpy(to, table, n);
    for (i = 16; i < n && to[i]; i++);
    if (i == n) {
        to[15]++;
        to[n] = 0;
    }
    return to;
}

/* ---------------------------------------------------------------- showing a file */

struct decoding {
    const struct jpeg_source *source;
    struct head p;
    bool last_piece, shown;                                 /* the source has nothing more; the scaler has finished the picture */
};

static void decoder_go_on(u32 flag)                         /* it has been waiting since it has set this flag */
{
    JPEG1(FLAGS) = flag;
    reg_change(DECODER_AT + TELL, 0, flag);
}

static bool decoder_start(const struct decoding *d, const u8 *places)
{
    const struct jpeg_source *s = d->source;
    const struct head *p = &d->p;
    u32 control = DECODING | PACKED | p->sampling;
    if (!jpeg_prepare(DECODER_AT)) return false;
    JPEG1(WIDTH) = p->w;
    JPEG1(HEIGHT) = p->h;
    JPEG1(CONTROL) = p->sampling;
    jpeg_tables(DECODER_AT, p);
    JPEG1(INTERVAL) = p->interval;
    JPEG1(PICTURE) = (u32)places;
    JPEG1(PICTURE_CB) = 0;
    JPEG1(PICTURE_CR) = 0;
    JPEG1(BLOCKS) = 1;                                      /* 32 lines */
    decoder_go_on(BLOCK);
    JPEG1(DATA) = (u32)s->data + p->start;                  /* the only address that needs no alignment */
    if (d->last_piece) JPEG1(ROOM) = (s->bytes - p->start + 15) & ~15;
    else {
        JPEG1(ROOM) = 0x03FFFFF0;                           /* nobody has told us the length of the file; more does no harm */
        JPEG1(PIECE) = 3u << 30 | (s->bytes - p->start);
        decoder_go_on(USED_UP);
    }
    JPEG1(CONTROL) = control;
    JPEG1(TOTAL) = p->line * p->lines * 2;
    JPEG1(0x23A0) = 0;
    decoder_go_on(DECODED);
    cache_flush();
    JPEG1(CONTROL) = control | GO | DECODE;
    return true;
}

/* Until the decoder has filled a block, or the last one of the picture; brings it the file meanwhile. After an error the block may contain anything */
static int decoder_block(struct decoding *d, bool last)
{
    const struct jpeg_source *s = d->source;
    u32 wanted = BLOCK | DECODED | USED_UP, limit = PATIENCE, came;
    while ((came = wait_for(&decoder, wanted, limit)) == USED_UP) {
        int n = d->last_piece ? 0 : s->more(s->who, s->data, s->bytes);
        if (n < 0) return n;
        if ((u32)n < s->bytes) d->last_piece = true;
        if (n) {
            JPEG1(DATA) = (u32)s->data;
            JPEG1(PIECE) = 3u << 30 | n;
            cache_flush();
            decoder_go_on(USED_UP);
        } else {                                            /* perhaps it has already swallowed enough */
            wanted &= ~USED_UP;
            limit = LAST_PATIENCE;
        }
    }
    /* The error flag says nothing: good files with restart markers have it at their end, damaged files without them do not. The decoder makes a
     * complete picture of anything. So this only happens if the end of the file is missing and it waits for more */
    return came & BLOCK || (came & DECODED && last) ? 0 : E_BAD_DATA;
}

/* From now on d->source makes the new file piece by piece, and d->p is its head */
static int rewrite_open(struct rewriting *g, struct decoding *d)
{
    struct head *p = &d->p;
    const u8 *sizes = head + HUFFMAN_AT + 1;                /* DC of the standard: it has all sizes, the table of the file may have less */
    u32 i, k;
    int n;
    memset(g, 0, sizeof *g);
    g->s.to = g->piece;
    g->file = d->source;
    g->from = g->file->data + p->start;
    g->to = g->file->data + g->file->bytes;
    g->last = d->last_piece;
    g->grey = p->sampling == GREY;
    g->interval = p->interval;
    g->left = g->interval ? g->interval : ~0u;
    g->across = (p->w + 7) / 8;
    g->line = p->line / 8;
    g->rows = p->lines / p->cell_h;
    g->high = p->cell_h / 8;
    for (i = 0; i < 12; i++) g->sizes[i] = code_for(sizes, i);
    for (i = 0; i < 4; i++) p->huffman[i] = keep(g->tables[i], p->huffman[i]);
    for (i = 0; i < 2; i++) {
        const u8 *t = g->tables[2 * i + 1];
        g->end[i] = code_for(t, 0);
        for (k = 0; k < 256; k++) {
            u32 code = code_at(t, k << 24);
            g->quick[i][k] = code >> 8 <= 8 ? step_at(t, k << 24) : 0;
        }
        p->divisors[i] = memcpy(g->divisors[i], p->divisors[i], 64);
        p->huffman[2 * i] = sizes;
    }
    if (g->grey) p->sampling = S444;
    p->w = p->line;
    p->interval = p->start = 0;
    if ((n = rewrite_more(g, 0, 0)) < 0) return n;
    g->made = (struct jpeg_source){ g->piece, n, rewrite_more, g };
    d->source = &g->made;
    d->last_piece = n < REWRITTEN;
    return 0;
}

/* Decoder and scaler side by side: docs/hardware/jpeg.md, "Decoding to the screen" */
static int decode_and_scale(struct decoding *d, const struct scaling *s, u8 *places)
{
    u32 size = d->p.line * LINES * 2, count = (d->p.lines + LINES - 1) / LINES, came = 0, n;
    u8 *block = places;
    int r = 0;
    scaler_prepare(s);
    if (!decoder_start(d, places)) return E_HARDWARE;
    for (n = 0; n < count; n++) {
        if (!r) {
            block = places + (n & 1) * size;
            r = decoder_block(d, n + 1 == count);
            if (r) {                                        /* from here on everything is grey, always from this place */
                jpeg_reset(DECODER_AT);
                memset(block, 0x80, size);
            }
        }
        if (n && (came = wait_for(&scaler, EMPTY | DONE, PATIENCE)) != EMPTY) break;        /* empty: the other place is free. Done: it does not need the rest */
        SCALER(FROM) = (u32)block;
        scaler_go(n ? NEXT : START);
        if (!r && n + 1 < count) decoder_go_on(BLOCK);
    }
    if (n == count) came = wait_for(&scaler, DONE, PATIENCE);
    d->shown = came & DONE;
    scaler_stop(0);
    jpeg_reset(DECODER_AT);
    return d->shown ? r : E_TIMEOUT;
}

/* One direction of the view. step: 1/65536 dots of the picture for each dot on the screen; it grows if the whole picture has to become smaller, a multiple
 * of `grid` dots. If less than 1 % is missing to the next multiple, it takes this one: nobody sees that the picture is a little too wide, but many photos
 * are nearly 4:3 and would get a black frame. A grid of 1 would also be possible, but then the scaler adds dots from outside of the source while it averages,
 * and nobody has tried that with photos yet. middle: 0 ... 1000. Returns the number of dots on the screen */
static u32 visible(struct walk *k, u32 in, u32 room, u32 *step, u32 grid, u32 middle, bool all)
{
    u32 full = ((in << 16) + *step / 2) / *step, out = MIN(MAX(full, 1), room);
    s32 first, last;
    if (grid > 1 && out > grid) {
        out = MIN(out + out / 128, room);
        out -= out % grid;
    }
    if (full <= room) {
        *step = MAX(*step, (in << 16) / out);
        *k = walk(in, out, all);
        return out;
    }
    k->step = out > 1 ? MAX(MIN(*step, ((in - 1) << 16) / (out - 1)), 1) : *step;
    first = (in << 16) / 1000 * MIN(middle, 1000) - out * k->step / 2;              /* here the part begins, if it is not moved to one end */
    last = (in << 16) - out * k->step;
    first = MIN(MAX(first, 0), last) + (s32)(k->step - 0x10000) / 2;                /* the middle of what the first dot stands for */
    last = ((in - 1) << 16) - (out - 1) * k->step;
    k->first = MIN(MAX(first, 0), last);
    k->average = false;
    return out;
}

static void black(const struct jpeg_view *v, u32 x, u32 y, u32 w, u32 h)            /* everything in the view that is not in this part */
{
    u32 i;
    for (i = 0; i < v->h; i++) {
        u16 *line = v->to + i * v->line;
        bool beside = i - y < h;
        memset(line, 0, (beside ? x : v->w) * 2);
        if (beside) memset(line + x + w, 0, (v->w - x - w) * 2);
    }
}

int jpeg_draw(const struct jpeg_source *source, const struct jpeg_view *v)
{
    struct decoding d = { .source = source };
    struct scaling s = { .blocks = 3 << 16 };               /* 32 lines */
    const struct head *p = &d.p;
    struct rewriting *g = 0;
    u32 step, x, y, size, zoom = MAX(v->zoom, 1);
    u8 *places;
    u16 *to;
    bool again;
    int r;
    if (!v->w || !v->h || v->w > v->line || v->h > LARGEST || v->line > LARGEST) return E_BAD_DATA;
    r = parse(source->data, source->bytes, &d.p);
    if (r == E_FULL && !source->more) r = E_BAD_DATA;
    d.last_piece = !source->more || source->bytes & 31;     /* only the end of a file can have such a length */
    if (!d.last_piece && (u32)source->data & 31) r = E_BAD_DATA;
    if (r) {
        black(v, 0, 0, 0, 0);
        return r;
    }
    s.line = p->line;
    s.lines = p->h;
    again = p->sampling == GREY || (p->cell_w == 8 && p->line - p->w > 7);

    step = MAX(((p->w << 16) + v->w - 1) / v->w, ((p->h << 16) + v->h - 1) / v->h);         /* the same in both directions: the picture keeps its shape */
    step = MIN(((u64)step * 100 + zoom - 1) / zoom, 1u << 30);                              /* a bit less, and every few dots would show their neighbour */
    s.w = visible(&s.x, p->w, v->w, &step, GRID, v->x, p->w == s.line);
    s.h = visible(&s.y, p->h, v->h, &step, 1, v->y, true);
    x = (v->w - s.w) / 2 & ~1;                              /* even: then place_close can copy whole words */
    y = (v->h - s.h) / 2;
    to = v->to + y * v->line + x;

    take(&decoder);
    take(&scaler);
    size = s.line * LINES * 2;
    places = mem_alloc(2 * size + 32);                      /* the decoder wants a multiple of 64 */
    if (again) g = mem_alloc(sizeof *g);
    r = E_NO_MEMORY;
    if (places && (g || !again) && place_open(&s, to, v->line)) {
        r = again ? rewrite_open(g, &d) : 0;
        if (!r) r = decode_and_scale(&d, &s, (u8 *)(((u32)places + 63) & ~63));
        if (!r && again && g->damaged) r = E_BAD_DATA;
        place_close(&s, to, v->line);
        cache_forget(places, 2 * size + 32);                /* the next owner of this memory must not find old lines in the cache */
    }
    mem_free(g);
    mem_free(places);
    mutex_unlock(&scaler.lock);
    mutex_unlock(&decoder.lock);
    black(v, x, y, d.shown ? s.w : 0, d.shown ? s.h : 0);
    return r;
}

/* ---------------------------------------------------------------- RGB565 -> 4:2:0 in lines
 *
 * Y, Cb and Cr are sums of a red, a green and a blue part. So each of the two bytes of a dot has its own share of all three, and two tables
 * with 256 entries save all multiplications. An entry contains the three shares at once: Y x 4 from bit 22 on, Cb x 2 from bit 11 on,
 * Cr x 2 from bit 0 on. There is just enough room to add up the colours of four dots. */

static u32 shares[2][256];                                  /* for the lower byte, for the upper byte */

static u32 share(s32 r, s32 g, s32 b, s32 y, s32 c)         /* red and blue 0 ... 31, green 0 ... 63. y, c: for rounding, and because grey is 128 */
{
    s32 cb, cr;
    y += (40297 * r + 38928 * g + 15364 * b + 2048) >> 12;
    cb = c + ((-11370 * r - 10984 * g + 33613 * b + 2048) >> 12);
    cr = c + ((33613 * r - 13883 * g - 5479 * b + 2048) >> 12);
    return ((u32)y << 22) + ((u32)cb << 11) + cr;
}

/* Two lines of dots -> two lines of brightness and one of colours. Always 2 x 2 dots at once. The compiler would keep half of the pointers on the stack
 * and need 12 ms for a whole screen instead of 9 */
static void two_lines(const u16 *upper, u8 *first, u32 w)
{
    const u16 *lower = upper + w;
    u8 *colour = first + w, *second = colour + w;
    const u32 *low = shares[0], *high = shares[1];
    u32 dots, sum, y, t, left = w / 2;
#define DOTS(from, to, start)                               /* two dots; `start` begins the sum, or goes on with it */ \
        "   ldr   %[dots], [%[" from "]], #4\n" \
        "   and   %[t], %[dots], #0xFF\n" \
        "   ldr   %[y], [%[low], %[t], lsl #2]\n" \
        "   and   %[t], %[dots], #0xFF00\n" \
        "   ldr   %[t], [%[high], %[t], lsr #6]\n" \
        "   add   %[y], %[y], %[t]\n" \
        "   " start "\n" \
        "   mov   %[t], %[y], lsr #24\n" \
        "   strb  %[t], [%[" to "]], #1\n" \
        "   and   %[t], %[dots], #0xFF0000\n" \
        "   ldr   %[y], [%[low], %[t], lsr #14]\n" \
        "   mov   %[t], %[dots], lsr #24\n" \
        "   ldr   %[t], [%[high], %[t], lsl #2]\n" \
        "   add   %[y], %[y], %[t]\n" \
        "   add   %[sum], %[sum], %[y]\n" \
        "   mov   %[t], %[y], lsr #24\n" \
        "   strb  %[t], [%[" to "]], #1\n"
    __asm__ volatile(
        "1:\n"
        DOTS("upper", "first", "mov   %[sum], %[y]")
        DOTS("lower", "second", "add   %[sum], %[sum], %[y]")
        "   mov   %[t], %[sum], lsr #14\n"                  /* Cb: the sum has 3 bits more */
        "   strb  %[t], [%[colour]], #1\n"
        "   mov   %[t], %[sum], lsr #3\n"
        "   strb  %[t], [%[colour]], #1\n"
        "   subs  %[left], %[left], #1\n"
        "   bne   1b\n"
        : [upper] "+r"(upper), [lower] "+r"(lower), [first] "+r"(first), [second] "+r"(second), [colour] "+r"(colour), [left] "+r"(left),
          [dots] "=&r"(dots), [sum] "=&r"(sum), [y] "=&r"(y), [t] "=&r"(t)
        : [low] "r"(low), [high] "r"(high)
        : "cc", "memory");
#undef DOTS
}

void picture_from_rgb(u8 *to, const u16 *rgb, u32 w, u32 h)                         /* rgb: a multiple of 4, like everything from mem_alloc */
{
    static volatile bool ready;                             /* volatile: not before the tables. If two threads fill them at the same time, they write the same */
    u32 i;
    if (!ready) for (i = 0; i < 256; i++) {
        shares[0][i] = share(0, i >> 5, i & 31, 0, 0);
        shares[1][i] = share(i >> 3, (i & 7) << 3, 0, 2, 257);
    }
    __asm__ volatile("" : : : "memory");
    ready = true;
    for (i = 0; i + 1 < h; i += 2) two_lines(rgb + i * w, to + i / 2 * 3 * w, w);
}
