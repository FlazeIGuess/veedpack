/* VeedPack: decoder for MP3, from the bytes of a file to the 576 frequencies of a granule. mp3_synth.c makes sound of them, mp3_tables.c has the long tables.
 *
 * A frame has a head (4 bytes), the side information (9 to 32 bytes) and room for main data: scale factors and Huffman codes. The main data of a frame may begin up to 511
 * bytes before it, in the room that the frames before have left over; that is why the first frames after a jump are often useless. A frame consists of two granules (MPEG-1)
 * or one (MPEG-2 and 2.5) with 576 samples for each channel.
 *
 * Nothing in the data is trusted: every length is limited where it is used, not where it is read. */
#include "mp3.h"

#define LINES 576                                           /* frequencies of one channel in a granule */
#define RESERVOIR 511
#define SPARE 8                                             /* words behind the main data, damaged data may be read a little beyond the end */
#define CODES 4320                                          /* entries of all look-up tables for the Huffman codes */
enum { LONG_BLOCK, START_BLOCK, SHORT_BLOCKS, STOP_BLOCK };

extern const u16 mp3_codes[1410];
extern const u8 mp3_long[9][22], mp3_short[9][13];
extern const u32 mp3_power[259];
void mp3_make_window(s32 *w);
void mp3_hybrid(s32 *x, u32 lines, u32 type, u32 normal, s32 *tail, s32 *out);
void mp3_synthesis(const s32 *sub, s32 past[2][17][8][2], const s32 *window, u32 slot, s16 *out, u32 step);

struct head { u32 word, low, rates, rate, channels, kbit, bytes, side; };     /* low: MPEG-2 or 2.5; rates: line of the tables; side: where the side information begins */

struct granule {                                            /* of one channel */
    u32 bits, pairs, gain, compress, type, mixed, table[3], region[2], sub[3], preflag, scale, fours;
    u32 bands, longs;                                       /* bands in the order of the data: first the long ones, then those of short blocks, three windows for each */
    u8 width[39], factor[39], no_place[39];                 /* no_place: this factor does not mean a place between left and right (intensity stereo) */
};

struct mp3 {
    u32 skip;                                               /* bytes of a tag that are still to come */
    u32 format, in_step;                                    /* head of the frame before; the next one is expected directly behind it */
    u32 open_bytes;                                         /* free format: length of a frame, 0 = not known yet */
    u32 stored, running, slot;                              /* bytes of main data; there was sound since the last jump; position in the filter bank */
    u32 side[8 + SPARE], main[(RESERVOIR + 3 + MP3_FRAME_BYTES) / 4 + 1 + SPARE];         /* words with the first byte on top */
    struct granule g[2][2];
    union { s16 q[2][LINES]; s32 ordered[LINES]; } u;       /* numbers from the data; later short blocks in the order of their frequencies */
    s32 x[2][LINES], sub[18 * 32], tail[2][LINES], past[2][2][17][8][2], window[17 * 16 * 4];
    u16 code[CODES];
};

/* ---------------------------------------------------------------- bits */

struct bits { const u32 *w; u32 at; };

static inline u32 look(const u32 *w, u32 at)                /* the 32 bits from this place on */
{
    w += at >> 5;
    at &= 31;
    return w[0] << at | w[1] >> 1 >> (31 - at);
}

static u32 get(struct bits *b, u32 n)                       /* 0 to 31 bits */
{
    u32 v = look(b->w, b->at) >> 1 >> (31 - n);
    b->at += n;
    return v;
}

static void put_bytes(u32 *w, u32 at, const u8 *from, u32 n)       /* the first byte of a word is the highest one, the processor sees it the other way round */
{
    for (; n; n--, at++) ((u8 *)w)[at ^ 3] = *from++;
}

/* ---------------------------------------------------------------- heads and tags */

static u32 big_endian(const u8 *p) { return (u32)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

static bool read_head(const u8 *p, struct head *h)          /* bytes = 0: free format, the length is not in the head */
{
    static const u8 eighths[2][15] = { { 0, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40 }, { 0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20 } };
    static const u16 rate[9] = { 44100, 48000, 32000, 22050, 24000, 16000, 11025, 12000, 8000 };
    u32 version = p[1] >> 3 & 3, index = p[2] >> 4, r = p[2] >> 2 & 3;
    if (p[0] != 0xFF || (p[1] & 0xE6) != 0xE2 || version == 1 || index == 15 || r == 3) return false;     /* layer III only */
    h->word = big_endian(p);
    h->low = version != 3;
    h->rates = r + (version == 3 ? 0 : version == 2 ? 3 : 6);
    h->rate = rate[h->rates];
    h->channels = p[3] >> 6 == 3 ? 1 : 2;
    h->kbit = eighths[h->low][index] * 8;
    h->side = p[1] & 1 ? 4 : 6;                             /* a checksum of two bytes may be between, it is not looked at */
    h->bytes = index ? (h->low ? 72000 : 144000) * h->kbit / h->rate + (p[2] >> 1 & 1) : 0;
    return true;
}

static u32 side_bytes(const struct head *h) { return h->low ? h->channels == 1 ? 9 : 17 : h->channels == 1 ? 17 : 32; }

static bool same_format(u32 a, u32 b)                       /* version, layer, rate, and both mono or both not */
{
    return !((a ^ b) & 0xFFFE0C00) && ((a >> 6 & 3) == 3) == ((b >> 6 & 3) == 3);
}

static u32 tag_bytes(const u8 *p, u32 bytes)                /* length of the ID3v2 tag that begins here, 0 = there is none */
{
    if (bytes < 10 || p[0] != 'I' || p[1] != 'D' || p[2] != '3' || p[3] == 255 || p[4] == 255 || (p[6] | p[7] | p[8] | p[9]) & 128) return 0;
    return (p[6] << 21 | p[7] << 14 | p[8] << 7 | p[9]) + (p[5] & 16 ? 20 : 10);
}

/* Free format: the length is the distance to the next head of the same kind. 0 = there is none so far. Every frame of this kind has room for its head, a checksum, the side
 * information and a filling byte, so the other functions do not have to look after that */
static u32 open_length(const u8 *p, u32 bytes, const struct head *h)
{
    struct head next;
    u32 n;
    for (n = 6 + side_bytes(h) + 1; n <= MP3_FRAME_BYTES && n + 4 <= bytes; n++)
        if (p[n] == 0xFF && read_head(p + n, &next) && !next.bytes && same_format(h->word, next.word)) return n;
    return 0;
}

/* Looks for the next frame. format: head of the frame before, 0 = none; in step means that the next frame has to begin at once. Everything before the returned place is
 * rubbish. h->bytes = 0: there is no complete frame at this place. The 11 bits of a head can turn up anywhere, so a frame counts only if another one follows directly behind.
 * Sometimes that cannot be checked, because the data end too early; the first one of this kind counts if there is no better one: perhaps it is the last frame of all */
static u32 find(const u8 *p, u32 bytes, u32 format, bool in_step, u32 *open_bytes, struct head *h)
{
    struct head next, maybe;
    u32 at, place = bytes, pad;                             /* place: where maybe is, the first one that cannot be checked */
    for (at = 0; at + 4 <= bytes; at++) {
        const u8 *q = p + at;
        u32 rest = bytes - at;
        if (at && q[0] == 'I' && q[1] == 'D' && q[2] == '3') break;                       /* perhaps a tag, that is for the next call */
        if (q[0] != 0xFF || !read_head(q, h)) continue;
        if (!h->bytes) {
            pad = q[2] >> 1 & 1;
            if (at || !in_step || !*open_bytes) {
                u32 n = open_length(q, rest, h);
                if (!n && rest >= MP3_FRAME_BYTES + 4) continue;
                *open_bytes = n ? n - pad : 0;
            }
            if (*open_bytes) h->bytes = *open_bytes + pad;
            h->kbit = h->low ? (h->bytes * h->rate + 36000) / 72000 : (h->bytes * h->rate + 72000) / 144000;
        }
        if (!at && in_step && same_format(h->word, format)) {
            if (h->bytes > rest) h->bytes = 0;
            return 0;
        }
        if (h->bytes && h->bytes + 4 <= rest) {
            if (read_head(q + h->bytes, &next) && same_format(h->word, next.word)) return at;
        } else if (place == bytes) {
            place = at;
            maybe = *h;
            if (h->bytes > rest || (format && !same_format(h->word, format))) maybe.bytes = 0;
        }
    }
    if (place == bytes) { h->bytes = 0; return at; }
    *h = maybe;
    return place;
}

/* Some encoders write a first frame without sound that tells how many frames there are. Returns where this frame has its table, 0 = it is a normal one */
static const u8 *count_table(const u8 *p, const struct head *h)
{
    const u8 *x = p + h->side + side_bytes(h), *v = p + 36;
    if (h->bytes < 60) return 0;
    if ((x[0] == 'X' && x[1] == 'i' && x[2] == 'n' && x[3] == 'g') || (x[0] == 'I' && x[1] == 'n' && x[2] == 'f' && x[3] == 'o')) return x;
    return v[0] == 'V' && v[1] == 'B' && v[2] == 'R' && v[3] == 'I' ? v : 0;
}

static u32 frames_to_ms(u32 frames, const struct head *h)
{
    u32 samples = h->low ? LINES : 2 * LINES;
    if (frames > 0xFFFFFFFF / samples) return 0;            /* more than a day: this number is damaged */
    samples *= frames;
    return samples / h->rate * 1000 + samples % h->rate * 1000 / h->rate;
}

u32 mp3_length(const u8 *in, u32 bytes, u32 file_bytes, u32 *skip)
{
    struct head h;
    const u8 *table;
    u32 at = 0, tag, open_bytes = 0, n = 0, sum = 0, first, ms = 0;
    while (at < bytes && (tag = tag_bytes(in + at, bytes - at))) at += tag;
    *skip = at;
    if (at >= bytes) return 0;                              /* the tag is longer than what is there */
    at += find(in + at, bytes - at, 0, false, &open_bytes, &h);
    if (!h.bytes) return 0;
    *skip = first = at;
    table = count_table(in + at, &h);
    if (table && table[0] == 'V') ms = frames_to_ms(big_endian(table + 14), &h);
    else if (table && table[7] & 1) ms = frames_to_ms(big_endian(table + 8), &h);
    if (ms) return ms;
    if (table) at += h.bytes;                               /* no number of frames: the bit rate of the first frames has to do */
    while (n < 100 && at < bytes) {
        at += find(in + at, bytes - at, h.word, true, &open_bytes, &h);
        if (!h.bytes) break;
        sum += h.kbit;
        at += h.bytes;
        n++;
    }
    if (!sum || file_bytes <= first) return 0;
    file_bytes -= first;
    return file_bytes / sum * (8 * n) + file_bytes % sum * (8 * n) / sum;
}

/* ---------------------------------------------------------------- side information and scale factors */

static void read_side(struct bits *b, struct granule *g, const struct head *h)
{
    u32 i;
    g->bits = get(b, 12);
    g->pairs = get(b, 9);
    g->gain = get(b, 8);
    g->compress = get(b, h->low ? 9 : 4);
    g->type = LONG_BLOCK;
    g->mixed = 0;
    for (i = 0; i < 3; i++) g->table[i] = g->sub[i] = 0;
    if (get(b, 1)) {
        g->type = get(b, 2);
        g->mixed = get(b, 1);
        for (i = 0; i < 2; i++) g->table[i] = get(b, 5);
        for (i = 0; i < 3; i++) g->sub[i] = get(b, 3);
        if (g->type == LONG_BLOCK) g->pairs = 511;          /* not allowed; with too many pairs the granule stays silent */
        g->region[0] = g->type == SHORT_BLOCKS && !g->mixed ? 9 : 8;                       /* here every window of a short band counts */
        g->region[1] = 39;
    } else {
        for (i = 0; i < 3; i++) g->table[i] = get(b, 5);
        g->region[0] = get(b, 4) + 1;
        g->region[1] = get(b, 3) + 1 + g->region[0];
    }
    g->preflag = h->low ? 0 : get(b, 1);
    g->scale = get(b, 1);
    g->fours = get(b, 1);
}

static void list_bands(struct granule *g, const struct head *h)
{
    const u8 *l = mp3_long[h->rates], *s = mp3_short[h->rates];
    u32 i, n = 0;
    g->longs = g->type != SHORT_BLOCKS ? 22 : !g->mixed ? 0 : h->low ? 6 : 8;
    while (n < g->longs) g->width[n++] = *l++;
    if (g->type == SHORT_BLOCKS) for (i = g->mixed ? 3 : 0; i < 13; i++) { g->width[n] = g->width[n + 1] = g->width[n + 2] = s[i]; n += 3; }
    g->bands = n;
}

static u32 some_factors(struct bits *b, struct granule *g, u32 at, u32 count, u32 bits, u32 no_place)
{
    for (; count; count--, at++) { g->factor[at] = get(b, bits); g->no_place[at] = no_place; }
    return at;
}

/* share: bit 3 to 0, these four groups are the same as in the granule before */
static void factors_1(struct bits *b, struct granule *g, const struct granule *before, u32 share)
{
    static const u8 bits[16][2] = { { 0, 0 }, { 0, 1 }, { 0, 2 }, { 0, 3 }, { 3, 0 }, { 1, 1 }, { 1, 2 }, { 1, 3 },
                                    { 2, 1 }, { 2, 2 }, { 2, 3 }, { 3, 1 }, { 3, 2 }, { 3, 3 }, { 4, 2 }, { 4, 3 } };
    static const u8 edge[5] = { 0, 6, 11, 16, 21 };
    const u8 *n = bits[g->compress];
    u32 i, k;
    if (g->type == SHORT_BLOCKS) { some_factors(b, g, some_factors(b, g, 0, g->mixed ? 17 : 18, n[0], 7), 18, n[1], 7); return; }
    for (i = 0; i < 4; i++) {
        if (!(share >> (3 - i) & 1)) some_factors(b, g, edge[i], edge[i + 1] - edge[i], n[i > 1], 7);
        else for (k = edge[i]; k < edge[i + 1]; k++) { g->factor[k] = before->factor[k]; g->no_place[k] = 7; }
    }
}

/* MPEG-2: compress tells the bits for four groups and how large the groups are; the right channel of intensity stereo has groups of its own */
static void factors_2(struct bits *b, struct granule *g, bool places)
{
    static const u8 count[6][3][4] = {                      /* for long, short and mixed blocks */
        { { 6, 5, 5, 5 }, { 9, 9, 9, 9 }, { 6, 9, 9, 9 } },          { { 6, 5, 7, 3 }, { 9, 9, 12, 6 }, { 6, 9, 12, 6 } },
        { { 11, 10, 0, 0 }, { 18, 18, 0, 0 }, { 15, 18, 0, 0 } },    { { 7, 7, 7, 0 }, { 12, 12, 12, 0 }, { 6, 15, 12, 0 } },
        { { 6, 6, 6, 3 }, { 12, 9, 9, 6 }, { 6, 12, 9, 6 } },        { { 8, 8, 5, 0 }, { 15, 12, 9, 0 }, { 6, 18, 9, 0 } } };
    u32 c = places ? g->compress >> 1 : g->compress, n[4] = { 0, 0, 0, 0 }, kind, i, at = 0;
    const u8 *many;
    if (places) {
        if (c < 180) { kind = 3; n[0] = c / 36; n[1] = c % 36 / 6; n[2] = c % 6; }
        else if (c < 244) { kind = 4; c -= 180; n[0] = c >> 4; n[1] = c >> 2 & 3; n[2] = c & 3; }
        else { kind = 5; c -= 244; n[0] = c / 3; n[1] = c % 3; }
    } else {
        if (c < 400) { kind = 0; n[0] = c / 80; n[1] = (c >> 4) % 5; n[2] = c >> 2 & 3; n[3] = c & 3; }
        else if (c < 500) { kind = 1; c -= 400; n[0] = c / 20; n[1] = (c >> 2) % 5; n[2] = c & 3; }
        else { kind = 2; c -= 500; n[0] = c / 3; n[1] = c % 3; g->preflag = 1; }
    }
    many = count[kind][g->type != SHORT_BLOCKS ? 0 : g->mixed ? 2 : 1];
    for (i = 0; i < 4; i++) at = some_factors(b, g, at, many[i], n[i], (1 << n[i]) - 1);
}

/* ---------------------------------------------------------------- Huffman codes
 * The look-up tables: the first 6 bits of the data select an entry of the table. A code of up to 6 bits is found there (length * 256 + values, as in mp3_codes), for longer
 * ones the entry says (bit 15) at which 8 entries it goes on with the next 3 bits, and so on. */

static void make_tables(u16 *code)
{
    const u16 *from = mp3_codes;
    u32 table, room = 17 * 64;                              /* the 17 tables come first, then all the parts behind them */
    for (table = 0; table < 17; table++) {
        u32 value = 0;                                      /* the present code, first bit on top; 0 again when all of them are used up */
        do {
            u32 e = *from++, rest = e >> 8, bits = value, width = 6, i;
            u16 *t = code + table * 64;
            value += 1u << (32 - rest);
            while (rest > width) {
                t += bits >> (32 - width);
                if (!*t) { *t = 0x8000 | room; room += 8; }
                t = code + (*t & 0x7FFF);
                bits <<= width;
                rest -= width;
                width = 3;
            }
            t += bits >> (32 - width);
            for (i = 0; i < 1u << (width - rest); i++) t[i] = e;
        } while (value);
    }
}

/* n values in pairs. Returns the new place in the data. This and scale_band() are the busiest loops of this file; not inline, so that their variables stay in registers */
static __attribute__((noinline)) u32 read_pairs(const u16 *code, const u32 *w, u32 at, u32 stop, u32 table, s16 *q, u32 n)
{
    static const u8 which[32] = { 255, 0, 1, 2, 255, 3, 4, 5, 6, 7, 8, 9, 10, 11, 255, 12, 13, 13, 13, 13, 13, 13, 13, 13, 14, 14, 14, 14, 14, 14, 14, 14 };
    static const u8 more[32] = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6, 8, 10, 13, 4, 5, 6, 7, 8, 9, 11, 13 };
    const u16 *t = code + which[table] * 64;
    u32 extra = more[table];
    s16 *end = q + n;
    if (which[table] < 255) while (q < end && at < stop) {
        u32 v = look(w, at), e = t[v >> 26], x, y;
        if (e & 0x8000) {
            u32 b = v << 6;
            do { e = code[(e & 0x7FFF) + (b >> 29)]; b <<= 3; } while (e & 0x8000);
        }
        v <<= e >> 8;
        at += e >> 8;
        x = e >> 4 & 15;
        y = e & 15;
        if (extra && x == 15) { x += v >> (32 - extra); at += extra; v = look(w, at); }
        if (x) { if (v >> 31) x = -x; v <<= 1; at++; }
        if (extra && y == 15) { v = look(w, at); y += v >> (32 - extra); at += extra; v = look(w, at); }
        if (y) { if (v >> 31) y = -y; at++; }
        q[0] = x;
        q[1] = y;
        q += 2;
    }
    while (q < end) *q++ = 0;
    return at;
}

/* Reads the numbers of one channel, returns how many there are; all others are 0 */
static u32 read_lines(struct mp3 *m, const struct granule *g, s16 *q, u32 at, u32 stop)
{
    const u16 *t = m->code + (15 + g->fours) * 64;
    u32 n = 0, all = g->pairs * 2, band = 0, edge = 0, i, k;
    if (all > LINES) return 0;
    for (i = 0; i < 3; i++) {
        u32 to = all;
        if (i < 2) {
            while (band < g->region[i] && band < g->bands) edge += g->width[band++];
            to = MIN(edge, all);
        }
        at = read_pairs(m->code, m->main, at, stop, g->table[i], q + n, to - n);
        n = to;
    }
    while (at < stop && n + 4 <= LINES) {                   /* then groups of four that are only -1, 0 or 1 */
        u32 v = look(m->main, at), e = t[v >> 26];
        v <<= e >> 8;
        at += e >> 8;
        for (k = 0; k < 4; k++) {
            q[n + k] = 0;
            if (e & 8 >> k) { q[n + k] = v >> 31 ? -1 : 1; v <<= 1; at++; }
        }
        if (at > stop) break;                               /* that was not a group any more, but filling bits */
        n += 4;
    }
    return n;
}

/* ---------------------------------------------------------------- from the numbers to frequencies: x = q^(4/3) * 2^(e/4), 1.0 = 1 << 26 */

#define LOUDEST (3 << 26)                                   /* no encoder needs more. With damaged data many of them together can still overflow later, that is only noise */
static const s32 root[4] = { 1073741824, 1276901417, 1518500250, 1805811301 };              /* 2^(0/4) to 2^(3/4), 1.0 = 1 << 30 */

static s32 any_value(u32 q, s32 e)
{
    u32 p, k, f, shift;
    u64 v;
    if (q > 256) {                                          /* a value between those of the table, on a parabola through three of them: q^(4/3) = 16 * (q/8)^(4/3) */
        s32 d, dd;
        k = q < 2048 ? 3 : 6;
        f = q & ((1 << k) - 1);
        q >>= k;
        d = mp3_power[q + 1] - mp3_power[q];
        dd = mp3_power[q + 2] - mp3_power[q + 1] - d;
        p = mp3_power[q] + (d * f >> k) - (dd * f * ((1 << k) - f) >> (2 * k + 1));
        e += k == 3 ? 16 : 32;
    } else p = mp3_power[q];
    shift = 24 - (e >> 2);                                  /* at least 5 */
    v = shift < 64 ? (u64)p * root[e & 3] >> shift : 0;
    return MIN(v, LOUDEST);
}

static __attribute__((noinline)) void scale_band(s32 *x, const s16 *q, u32 n, s32 e)
{
    s32 factor = root[e & 3], shift = -8 - (e >> 2), i;
    if (shift > 31) return;                                 /* everything too small, and x is 0 already */
    for (i = 0; i < (s32)n; i++) {
        s32 v = q[i];
        u32 a = v < 0 ? -v : v;
        if (!v) continue;
        if (a > 256 || shift < 0) a = any_value(a, e);
        else a = (u32)((u64)mp3_power[a] * factor >> 32) >> shift;
        x[i] = v < 0 ? -a : a;
    }
}

/* x has to be 0 already. quiet: for sum and difference of the channels, times 1/sqrt(2) */
static void scale_lines(const struct granule *g, const s16 *q, u32 lines, u32 quiet, s32 *x)
{
    static const u8 pre[22] = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 3, 3, 3, 2, 0 };
    s32 gain = g->gain - 210 - (quiet ? 2 : 0);
    u32 b, at, step = g->scale ? 2 : 1;
    for (b = at = 0; at < lines; at += g->width[b++]) {
        s32 e = gain - (b < g->longs ? (g->factor[b] + (g->preflag ? pre[b] : 0)) << step : (g->factor[b] << step) + 8 * g->sub[(b - g->longs) % 3]);
        scale_band(x + at, q + at, MIN(g->width[b], lines - at), e);
    }
}

/* ---------------------------------------------------------------- stereo */

static void sum_and_difference(s32 *l, s32 *r, u32 n)
{
    for (; n; n--) {
        s32 a = *l, b = *r;
        *l++ = a + b;
        *r++ = a - b;
    }
}

static void divide(s32 *l, s32 *r, u32 n, s32 to_left, s32 to_right)                       /* 1.0 = 1 << 30 */
{
    for (; n; n--) {
        s32 v = *l;
        *l++ = (s32)((s64)v * to_left >> 30);
        *r++ = (s32)((s64)v * to_right >> 30);
    }
}

/* the parts for left and right, for a place between them. coarse: MPEG-2 with steps of 3 dB instead of 1.5 dB; quiet: the left channel has been scaled for sum and difference,
 * that is undone here */
static void parts(u32 place, bool low, u32 coarse, u32 quiet, s32 *left, s32 *right)
{
    static const s32 share[2][7] = {                        /* t / (1 + t), t = tan(place * 15 degrees); then the same times sqrt(2) */
        { 0, 226908345, 393016785, 536870912, 680725039, 846833479, 1073741824 }, { 0, 320896859, 555809667, 759250125, 962690583, 1197603391, 1518500250 } };
    s32 e, small;
    if (!low) { *left = share[quiet][place]; *right = share[quiet][6 - place]; return; }
    e = (quiet ? 2 : 0) - (s32)((place + 1) >> 1 << coarse);
    small = root[e & 3] >> -(e >> 2);
    *left = place & 1 ? small : root[quiet ? 2 : 0];
    *right = place & 1 ? root[quiet ? 2 : 0] : small;
}

/* Joint stereo: sum and difference, or intensity: above the last band where the right channel has something, there is only one channel, and the scale factors of the right one
 * say where it is. That limit is a different one for each window of short blocks. Works in the order of the data */
static void stereo(struct mp3 *m, const struct head *h, const struct granule *g, u32 *lines)
{
    u32 quiet = h->word >> 5 & 1, last = g->type == SHORT_BLOCKS ? 3 : 1, all = MAX(lines[0], lines[1]), seen = 0, b = g->bands, at = LINES, i;
    if (!(h->word >> 4 & 1)) { if (quiet) sum_and_difference(m->x[0], m->x[1], all); lines[0] = lines[1] = all; return; }
    while (b--) {
        u32 n = g->width[b], window = b < g->longs ? 7 : 1 << (b - g->longs) % 3, from = b + last < g->bands ? b : b - last, place = g->factor[from];
        bool empty = true;                                  /* from: the highest bands have no factors, there the place of the band below counts */
        at -= n;
        for (i = at; i < at + n && i < lines[1]; i++) if (m->u.q[1][i]) { empty = false; break; }
        if (!empty) seen |= window;
        if (at >= all) continue;
        if (!(seen & window) && place < g->no_place[from]) {
            s32 left, right;
            parts(place, h->low, g->compress & 1, quiet, &left, &right);
            divide(m->x[0] + at, m->x[1] + at, n, left, right);
        } else if (quiet) sum_and_difference(m->x[0] + at, m->x[1] + at, n);
    }
    lines[0] = lines[1] = all;
}

/* ---------------------------------------------------------------- frames */

/* short blocks: the data have one window behind the other in each band, the IMDCT wants the three values of a frequency side by side. Returns the new number of lines */
static u32 order(s32 *to, const s32 *from, const struct granule *g, u32 lines)
{
    s32 *start = to;
    u32 b, i, n;
    for (b = 0; b < g->longs; b++) for (n = g->width[b]; n; n--) *to++ = *from++;
    for (; b < g->bands && (u32)(to - start) < lines; b += 3, from += 2 * n) {
        n = g->width[b];
        for (i = 0; i < n; i++, from++) { *to++ = from[0]; *to++ = from[n]; *to++ = from[2 * n]; }
    }
    n = to - start;
    memset(to, 0, (LINES - n) * 4);
    return n;
}

static void silence(struct mp3 *m)                          /* the filters forget what was before */
{
    memset(m->tail, 0, sizeof(m->tail));
    memset(m->past, 0, sizeof(m->past));
    m->running = 0;
}

/* one granule of all channels. at: place of its main data, end: end of all data */
static void granule(struct mp3 *m, const struct head *h, struct granule *g, const struct granule *before, u32 share, u32 at, u32 end, s16 *out)
{
    u32 joint = (h->word >> 6 & 3) == 1 ? h->word >> 4 & 3 : 0, lines[2], c;
    for (c = 0; c < h->channels; c++) {
        struct bits b = { m->main, at };
        u32 stop = MIN(at + g[c].bits, end);
        at += g[c].bits;
        list_bands(&g[c], h);
        memset(g[c].factor, 0, sizeof(g[c].factor));
        lines[c] = 0;
        if (b.at < stop) {
            if (h->low) factors_2(&b, &g[c], c && joint & 1);
            else factors_1(&b, &g[c], &before[c], share >> 4 * (h->channels - 1 - c) & 15);
            lines[c] = read_lines(m, &g[c], m->u.q[c], b.at, stop);
        }
        memset(m->x[c], 0, sizeof(m->x[c]));
        scale_lines(&g[c], m->u.q[c], lines[c], joint >> 1, m->x[c]);
    }
    if (joint) stereo(m, h, &g[1], lines);
    for (c = 0; c < h->channels; c++) {
        s32 *x = m->x[c];
        u32 n = lines[c];
        if (g[c].type == SHORT_BLOCKS) { n = order(m->u.ordered, x, &g[c], n); x = m->u.ordered; }
        mp3_hybrid(x, n, g[c].type, g[c].mixed ? h->rates == 8 ? 4 : 2 : 0, m->tail[c], m->sub);
        mp3_synthesis(m->sub, m->past[c], m->window, m->slot, out + c, h->channels);
    }
    m->slot = (m->slot + 18) & 15;
}

/* a complete frame. Returns the samples for each channel, 0 = the main data are not there */
static u32 frame(struct mp3 *m, const u8 *in, const struct head *h, s16 *out)
{
    struct bits b = { m->side, 0 };
    u32 n = h->side + side_bytes(h), count = h->low ? 1 : 2, drop, have, begin, share = 0, at, i, c;
    put_bytes(m->side, 0, in + h->side, side_bytes(h));
    drop = m->stored > RESERVOIR ? (m->stored - RESERVOIR) & ~3 : 0;                       /* no frame can reach it any more; whole words, so the order of the bytes stays */
    have = m->stored - drop;
    memmove(m->main, m->main + drop / 4, (have + 3) & ~3);
    put_bytes(m->main, have, in + n, h->bytes - n);
    m->stored = have + h->bytes - n;

    begin = get(&b, h->low ? 8 : 9);
    get(&b, h->low ? h->channels : h->channels == 1 ? 5 : 3);                              /* private bits */
    if (!h->low) share = get(&b, 4 * h->channels);
    for (i = 0; i < count; i++) for (c = 0; c < h->channels; c++) read_side(&b, &m->g[i][c], h);
    if (begin > have) {
        if (!m->running) return 0;                          /* the usual thing after a jump */
        for (i = 0; i < count; i++) for (c = 0; c < h->channels; c++) m->g[i][c].bits = 0; /* a frame is missing: silence for as long as this one takes */
        begin = have;
    }
    m->running = 1;
    at = (have - begin) * 8;
    for (i = 0; i < count; i++) {
        granule(m, h, m->g[i], m->g[0], i ? share : 0, at, m->stored * 8, out + i * LINES * h->channels);
        for (c = 0; c < h->channels; c++) at += m->g[i][c].bits;
    }
    return count * LINES;
}

struct mp3 *mp3_new(void)
{
    struct mp3 *m = mem_alloc(sizeof(*m));
    if (!m) return 0;
    memset(m, 0, sizeof(*m));
    make_tables(m->code);
    mp3_make_window(m->window);
    return m;
}

void mp3_free(struct mp3 *m) { mem_free(m); }

void mp3_reset(struct mp3 *m)
{
    m->skip = m->in_step = m->open_bytes = m->stored = 0;
    silence(m);
}

u32 mp3_decode(struct mp3 *m, const u8 *in, u32 bytes, s16 *out, struct mp3_info *info)
{
    struct head h;
    u32 at;
    memset(info, 0, sizeof(*info));
    if (!m->skip) {
        if (bytes < 10) return 0;                           /* no frame is so short, and a tag cannot be recognized yet */
        m->skip = tag_bytes(in, bytes);
    }
    if (m->skip) {
        at = MIN(m->skip, bytes);
        m->skip -= at;
        m->in_step = m->stored = 0;
        return at;
    }
    at = find(in, bytes, m->format, m->in_step, &m->open_bytes, &h);
    if (at) { m->in_step = m->stored = 0; return at; }      /* rubbish; the main data of the frames behind it do not fit to those before */
    if (!h.bytes) return 0;
    if (!same_format(h.word, m->format)) { m->stored = 0; silence(m); }
    m->format = h.word;
    m->in_step = 1;
    info->rate = h.rate;
    info->channels = h.channels;
    info->kbit = h.kbit;
    if (!count_table(in, &h)) info->samples = frame(m, in, &h, out);
    return h.bytes;
}
