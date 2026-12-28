/* VeedPack: layer III, from the 576 frequencies of a granule to samples. First every one of the 32 subbands gets its 18 samples (alias reduction, IMDCT, overlap), then the
 * filter bank turns one sample of each subband into 32 samples of sound, 18 times.
 *
 * Numbers: 1.0 = full scale = 1 << 26, that leaves room for sums 32 times as large. Factors: 1.0 = 1 << 27. The sums of the last step have 64 bits and are rounded once, at
 * the end.
 * The factors are written down here because nothing on the camera can calculate a cosine well enough. sec(a) = 1 / (2 cos(a)), and pi = 180 degrees. */
#include "mp3.h"

extern const s32 mp3_window[257];

/* In assembler, because the compiler makes several instructions of it when it knows the factor. The signal comes last: the multiplier is faster if that one is small */
static inline s32 mul(s32 a, s32 factor)
{
    u32 low;
    s32 high;
    __asm__("smull %0, %1, %3, %2" : "=&r"(low), "=&r"(high) : "r"(a), "r"(factor));
    return (s32)(low >> 27 | (u32)high << 5);
}

static inline s32 mul2(s32 a, s32 factor_a, s32 b, s32 factor_b)                            /* the sum of two products */
{
    u32 low;
    s32 high;
    __asm__("smull %0, %1, %3, %2\n smlal %0, %1, %5, %4" : "=&r"(low), "=&r"(high) : "r"(a), "r"(factor_a), "r"(b), "r"(factor_b));
    return (s32)(low >> 27 | (u32)high << 5);
}

/* ---------------------------------------------------------------- alias reduction: neighbours of the border between two subbands get a part of each other */

static const s32 alias_factor[8][2] = {                     /* 1 / sqrt(1 + c * c) and c / sqrt(1 + c * c) for the eight c of the standard */
    { 115090752, -69054451 }, { 118345408, -63314793 }, { 127457000, -42060810 }, { 131978251, -24415976 },
    { 133616139, -12693533 }, { 134105060, -5498307 }, { 134204198, -1905700 }, { 134216809, -496602 }
};

static void alias(s32 *x)
{
    s32 *down = x - 1;
    u32 i;
    for (i = 0; i < 8; i++, x++, down--) {
        s32 a = *down, b = *x, cs = alias_factor[i][0], ca = alias_factor[i][1];
        *down = mul2(a, cs, -b, ca);
        *x = mul2(b, cs, a, ca);
    }
}

/* ---------------------------------------------------------------- IMDCT
 * With y = the DCT-IV of the n = 18 (6) frequencies, the 2n results are, for i = 0 ... n/2 - 1:
 *     r[i] = y[n/2 + i]    r[n-1-i] = -y[n/2 + i]    r[n+i] = r[2n-1-i] = -y[n/2 - 1 - i]
 * and the DCT-IV comes from two DCT-III of half the length: y[j] = sec(j) * (e[j] + o[j] * sec'(j)), y[n-1-j] = sec(n-1-j) * (e[j] - o[j] * sec'(j)). The factors sec(j) are
 * already contained in the windows. */

/* for the kinds 0, 1 and 3; five numbers for each step: sec'(j), then the window for r[i], r[17-i], r[18+i] and r[35-i], where i = 8 - j */
static const s32 window36[3][45] = {
    { 769987862, 4332874, -99239140, -90935918, -3970348, 259288740, 14388994, -109295260, -83865202, -11041063, 158793100, 27033365, -121939631, -77684113, -17222153,
      117000734, 43703487, -138609753, -72155670, -22750595, 94906266, 67108864, -162015130, -67108864, -27797402, 81924796, 103048977, -197955242, -62415048, -32491218,
      74046439, 166594117, -261500383, -57973239, -36933027, 69476208, 312989196, -407895462, -53700456, -41205809, 67365209, 1039402296, -1134308561, -49524981, -45381284 },
    { 769987862, 4332874, -99239140, -91022551, 0, 259288740, 14388994, -109295260, -84588872, 0, 158793100, 27033365, -121939631, -79570245, 0,
      117000734, 43703487, -138609753, -75657322, 0, 94906266, 67108864, -162015130, -72638111, 0, 81924796, 103048977, -197955242, -70365598, 0,
      74046439, 166594117, -261500383, -68150169, -8972140, 69476208, 312989196, -407895462, -62535506, -25903055, 67365209, 1039402296, -1134308561, -53291763, -40892208 },
    { 769987862, 0, -99333684, -90935918, -3970348, 259288740, 0, -110238364, -83865202, -11041063, 158793100, 0, -124900266, -77684113, -17222153,
      117000734, 0, -145336363, -72155670, -22750595, 94906266, 0, -175363913, -67108864, -27797402, 81924796, 0, -223171166, -62415048, -32491218,
      74046439, 40470708, -307405549, -57973239, -36933027, 69476208, 196753234, -475004326, -53700456, -41205809, 67365209, 936585551, -1220582054, -49524981, -45381284 }
};
static const s32 window12[15] = {                           /* the same for short blocks */
    259288740, 14388994, -109295260, -83865202, -11041063, 94906266, 67108864, -162015130, -67108864, -27797402, 69476208, 312989196, -407895462, -53700456, -41205809
};

#define C30 116235962   /* cos 30 */
#define C40 102816745   /* cos 40 */
#define C50 86273493    /* cos 50 */
#define C70 45905167    /* cos 70 */
#define C80 23306664    /* cos 80 */

/* DCT-III of the nine values a[0], a[2] ... a[16] */
static void dct9(const s32 *a, s32 *out)
{
    s32 a2 = a[4], a4 = a[8], a8 = a[16], h = a[0] + (a[12] >> 1), k = a2 - a4 - a8;
    s32 p = mul2(a2 + a4, C40, a2 + a8, C80), q = mul2(a8 - a4, C40, -a2 - a4, C80);
    s32 e0 = h + p, e2 = h + q, e3 = h - p - q, e1 = a[0] - a[12] + (k >> 1);
    s32 a1 = a[2], a5 = a[10], a7 = a[14], z = mul(a[6], C30);
    s32 u = mul2(a1 + a5, C50, a1 + a7, C70), v = mul2(a1 + a7, C50, a7 - a5, C70);
    s32 o0 = u + z, o1 = mul(a1 - a5 - a7, C30), o2 = v - z, o3 = u - v - z;
    out[0] = e0 + o0;
    out[1] = e1 + o1;
    out[2] = e2 + o2;
    out[3] = e3 + o3;
    out[4] = a[0] - a[12] - k;
    out[5] = e3 - o3;
    out[6] = e2 - o2;
    out[7] = e1 - o1;
    out[8] = e0 - o0;
}

/* 18 frequencies (are overwritten) -> one subband of the 18 slots, plus the overlap with the granule before */
static void long_block(s32 *x, const s32 *w, s32 *tail, s32 *out)
{
    s32 even[9], odd[9], *early = out, *late = out + 17 * 32, *end = tail + 17, c = x[17] + x[16];
    s32 i;
    for (i = 16; i > 0; i -= 2) {                           /* c[k] = x[k] + x[k-1]; the even ones go to e[], the odd ones as c[k] + c[k-2] to o[] */
        s32 next = x[i - 1] + x[i - 2];
        x[i + 1] = c + next;
        x[i] += x[i - 1];
        c = next;
    }
    x[1] = c;
    dct9(x, even);
    dct9(x + 1, odd);
    for (i = 8; i >= 0; i--, w += 5) {
        s32 o = mul(odd[i], w[0]), a = even[i] - o, b = even[i] + o;
        *early = *tail + mul(a, w[1]);
        *late = *end + mul(a, w[2]);
        *tail++ = mul(b, w[3]);
        *end-- = mul(b, w[4]);
        early += 32;
        late -= 32;
    }
}

static void dct3(s32 a, s32 b, s32 c, s32 *out)
{
    s32 h = a + (c >> 1);
    b = mul(b, C30);
    out[0] = h + b;
    out[1] = a - c;
    out[2] = h - b;
}

/* the same for three short blocks, whose frequencies are side by side: the second one begins 6 slots after the first one, the third one 12 */
static void short_blocks(const s32 *x, s32 *tail, s32 *out)
{
    s32 r[36], even[3], odd[3], *to = r;
    s32 i, n;
    memset(r, 0, sizeof(r));
    for (n = 0; n < 3; n++, x++) {
        const s32 *w = window12;
        s32 c1 = x[3] + x[0], c3 = x[9] + x[6], c5 = x[15] + x[12];
        to += 6;
        dct3(x[0], x[6] + x[3], x[12] + x[9], even);
        dct3(c1, c3 + c1, c5 + c3, odd);
        for (i = 0; i < 3; i++, w += 5) {
            s32 o = mul(odd[2 - i], w[0]), a = even[2 - i] - o, b = even[2 - i] + o;
            to[i] += mul(a, w[1]);
            to[5 - i] += mul(a, w[2]);
            to[6 + i] = mul(b, w[3]);
            to[11 - i] = mul(b, w[4]);
        }
    }
    for (i = 0; i < 18; i++) {
        out[i * 32] = tail[i] + r[i];
        tail[i] = r[18 + i];
    }
}

/* x: 576 frequencies (are overwritten), all 0 from lines on; type: kind of the block; normal: so many subbands have a long block with the normal window in any case (mixed
 * blocks); tail: overlap, 576 values from one granule to the next one; out: 18 slots of 32 subbands */
void mp3_hybrid(s32 *x, u32 lines, u32 type, u32 normal, s32 *tail, s32 *out)
{
    u32 sb, i, used = MIN((lines + 17) / 18 + 1, 32), borders = MIN(type == 2 ? normal : 32, used);      /* the alias reduction reaches into the next subband */
    for (sb = 1; sb < borders; sb++) alias(x + sb * 18);
    for (sb = 0; sb < 32; sb++, x += 18, tail += 18, out++) {
        if (sb >= used) for (i = 0; i < 18; i++) { out[i * 32] = tail[i]; tail[i] = 0; }
        else if (sb < normal || type != 2) long_block(x, window36[sb < normal ? 0 : type == 3 ? 2 : type], tail, out);
        else short_blocks(x, tail, out);
    }
}

/* ---------------------------------------------------------------- filter bank
 * a[n] = sum of the subbands s[k] * cos(n * (2k + 1) * pi / 64) is a DCT-II of 32 values. It is divided into two of 16 values: s[k] + s[31-k] gives the even a[n];
 * (s[k] - s[31-k]) * sec(k) gives g[n], and a[2n+1] = g[n] + g[n+1]. And so on, down to one value.
 *
 * Every sample of sound is the sum of 16 of these results from the last 16 slots, each times one value of the window. Sample j and sample 32 - j need the same ones: a[16+j]
 * from this slot and every second one before it, a[16-j] from the slots between. So they are kept in pairs, for even and odd slots separately:
 * past[slot & 1][j][slot / 2] = { a[16+j] of this slot, a[16-j] of the slot before }. */

static const s32 sec32[16] = {
    67189797, 67843164, 69182167, 71275330, 74236348, 78240207, 83551089, 90571242,
    99929967, 112655602, 130535899, 156959571, 199201203, 276190692, 457361460, 1367679739
};
static const s32 sec16[8] = {
    67433575, 70128577, 76093940, 86814950, 105784323, 142361749, 231182936, 684664578
};

static void dct4(s32 a, s32 b, s32 c, s32 d, s32 *out)
{
    s32 p = a + d, q = b + c, r = mul(a - d, 72638111), s = mul(b - c, 175363913), t = mul(r - s, 94906266);
    out[0] = p + q;
    out[1] = r + s + t;
    out[2] = mul(p - q, 94906266);
    out[3] = t;
}

static void dct8(s32 *x)
{
    s32 a[4], b[4];
    dct4(mul(x[0] - x[7], 68423604), mul(x[1] - x[6], 80711144), mul(x[2] - x[5], 120792764), mul(x[3] - x[4], 343988688), b);
    dct4(x[0] + x[7], x[1] + x[6], x[2] + x[5], x[3] + x[4], a);
    x[0] = a[0];
    x[1] = b[0] + b[1];
    x[2] = a[1];
    x[3] = b[1] + b[2];
    x[4] = a[2];
    x[5] = b[2] + b[3];
    x[6] = a[3];
    x[7] = b[3];
}

/* One slot: the 32 subbands -> a[16 + j] to now[j * 16], a[16 - j] to next[j * 16]. In odd slots every second subband is upside down */
static void dct32(const s32 *s, u32 odd, s32 *now, s32 *next)
{
    s32 x[4][9];                                            /* four DCT of 8 values, and a 0 behind each */
    u32 k, m;
    for (k = 0; k < 8; k++) {
        s32 a = s[k], b = s[31 - k], c = s[15 - k], d = s[16 + k], u, v, g, h;
        if (!odd) { u = a + b; g = a - b; v = c + d; h = c - d; }
        else if (k & 1) { u = b - a; g = -a - b; v = c - d; h = c + d; }
        else { u = a - b; g = a + b; v = d - c; h = -c - d; }
        g = mul(g, sec32[k]);
        h = mul(h, sec32[15 - k]);
        x[0][k] = u + v;
        x[1][k] = mul(u - v, sec16[k]);
        x[2][k] = g + h;
        x[3][k] = mul(g - h, sec16[k]);
    }
    for (k = 0; k < 4; k++) { dct8(x[k]); x[k][8] = 0; }
    next[0] = x[0][4];                                      /* a[16] is in both halves */
    next += 16 * 16;
    for (m = 0; m < 8; m++) {
        s32 g = x[3][m] + x[3][m + 1], a0 = x[0][m], a1 = x[2][m] + g, a2 = x[1][m] + x[1][m + 1], a3 = g + x[2][m + 1];
        if (m < 4) { next[0] = a0; next[-16] = a1; next[-32] = a2; next[-48] = a3; next -= 64; }
        else { now[0] = a0; now[16] = a1; now[32] = a2; now[48] = a3; now += 64; }
    }
}

static inline s16 sample(u32 low, s32 high)                 /* 1 << 42 = full scale */
{
    s32 v = (s32)(low >> 27 | (u32)high << 5);
    return v == (s16)v ? v : v >> 31 ^ 32767;
}

/* 32 samples of one slot. v: the pairs, w: the rows of the window that fit to them. This is where most of the time goes */
static void sound(const s32 *v, const s32 *w, s16 *out, u32 step)
{
    s16 *down = out + 32 * step;
    u32 j;
    for (j = 0; j < 17; j++, w += 32, out += step, down -= step) {
        u32 al = 1 << 26, bl = 1 << 26;
        s32 ah = 0, bh = 0;
        __asm__(".rept 8\n"
                "ldmia %[v]!, {r4, r5}\n"
                "ldmia %[w]!, {r6, r7, r8, r9}\n"
                "smlal %[al], %[ah], r4, r6\n"              /* the smaller factor comes last, that is faster */
                "smlal %[al], %[ah], r5, r7\n"
                "smlal %[bl], %[bh], r4, r8\n"
                "smlal %[bl], %[bh], r5, r9\n"
                ".endr" : [v] "+r"(v), [w] "+r"(w), [al] "+r"(al), [ah] "+r"(ah), [bl] "+r"(bl), [bh] "+r"(bh) : : "r4", "r5", "r6", "r7", "r8", "r9", "memory");
        if (j) *down = sample(bl, bh);
        *out = sample(al, ah);
    }
}

/* the window in the order in which sound() needs it: for each j the 8 steps twice, because the newest slot can be at any of the 8 places */
void mp3_make_window(s32 *w)
{
    u32 j, k, n;
    for (j = 0; j < 17; j++) for (k = 0; k < 16; k++) {
        u32 at = (0 - k & 7) * 64, place[4] = { at + j, at + 32 + j, at + 32 - j, at + 64 - j };
        for (n = 0; n < 4; n++) {
            s32 d = place[n] <= 256 ? mp3_window[place[n]] : place[n] & 63 ? -mp3_window[512 - place[n]] : mp3_window[512 - place[n]];
            *w++ = n ? -d : d;
        }
    }
}

/* 18 slots of one channel -> 576 samples, step = distance between them. slot: number of the first one, 0 to 15 */
void mp3_synthesis(const s32 *sub, s32 past[2][17][8][2], const s32 *window, u32 slot, s16 *out, u32 step)
{
    u32 i;
    for (i = 0; i < 18; i++, sub += 32, out += 32 * step) {
        u32 odd = slot & 1, now = slot >> 1;
        slot = (slot + 1) & 15;
        dct32(sub, odd, &past[odd][0][now][0], &past[slot & 1][0][slot >> 1][1]);
        sound(&past[odd][0][0][0], window + (0 - now & 7) * 4, out, step);
    }
}
