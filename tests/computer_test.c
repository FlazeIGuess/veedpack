/* VeedPack: a drive that keeps its blocks in the RAM and a webcam with one picture, both as short as possible. They prove that parts_usb.py
 * (the USB unit of the chip) and computer.py (the other end of the cable) work together. And they make mistakes on purpose, one at a time:
 * test_computer.py checks that these are found. Written only from docs/hardware/usb.md, nothing of the project's own USB code is used.
 *
 * One thread does everything in a loop. The interrupt only wakes it up. */
#include "../src/kernel/kernel.h"

enum mistake {
    NONE,
    /* switching on */
    TOO_EARLY, TRANSCEIVER_OFF, BIT_15, NO_RESET, NO_RESET_WAIT, STEP_LEFT_OUT, NO_STALL_VALUE, FLAGS_LAST, NO_A2, NO_TUNING, TUNE_IN_A_HURRY, MODE_LATER, UNKNOWN_REGISTER, NO_DISCONNECT_TIME,
    /* endpoint 0 */
    SETUP_ONCE, WRONG_COUNT0, NO_MASK0, WRONG_MASK0, MORE_THAN_WANTED, NO_PIECES, NO_EMPTY_PACKET, STATUS_FOR_THE_UNIT, STALL_FOR_THE_UNIT, ENABLE_FIRST, FLAG_STAYS, BIT_8_STAYS, NO_STATUS, NO_ANSWER,
    /* bus reset, bulk transfers */
    NO_CLEAN_UP, ARMED_TOO_EARLY, NO_PREPARE, PREPARE_AT_ONCE, NO_ABORT, WRONG_DMA_LENGTH, ODD_ADDRESS, NOT_ALIGNED, OLD_LENGTH, BULK_BEFORE_DMA, NO_FORGET, NO_FLUSH, FLAG_B_STAYS, BUFFER_NOT_FREED,
    WRONG_BUFFER, NO_LENGTH, NO_MASK1, READS_TOO_MUCH, BIG_PACKET, CHANGED_TOO_EARLY, STALL_TAKEN_BACK, SHORT_TRANSFER, NO_ABORT_AFTER_RESET, OPEN_INTERRUPT,
    /* descriptors */
    WRONG_PACKET_SIZE, WRONG_TOTAL, WRONG_ENDPOINT, NO_QUALIFIER, RUBBISH_STRING, SHORT_SERIAL, LANGUAGE,
    /* drive */
    WRONG_TAG, WRONG_SIGNATURE, WRONG_REST, SHORT_STATUS, NO_STALL_AT_THE_END, NO_PHASE_ERROR, TAKES_WRONG_COMMANDS, SENSE_LENGTH,
    /* webcam */
    NO_END_MARK, WRONG_HEADER, WRONG_VIDEO_TOTAL, WRONG_TERMINAL, WRONG_DEFAULT_SIZE, HALF_PICTURE, PROBE_TOO_SHORT
};

/* The test changes these before the start. poll: look every ms instead of using the interrupt. protected: 1 = refuses to write, 2 = the same, but with a stall */
volatile struct { u32 mistake, full_speed, webcam, poll, protected; } want = { NONE, 0, 0, 1, 0 };
volatile struct { u32 resets, configured, commands, pictures, others; } seen = { 0, 0, 0, 0, 1 };        /* others: requests that the unit answers itself and still tells about */
#define WRONG(name) (want.mistake == name)

#define USB(offset) REG(0xD1100000 + (offset))
#define DMA1   USB(0x000)
#define ADDR1  USB(0x004)
#define TUNE   USB(0x020)
#define TUNEDATA USB(0x024)
#define LINK   USB(0x080)
#define ON_B   USB(0x084)
#define FLAG_B USB(0x088)
#define VFIFO  USB(0x140)
#define VHEAD  USB(0x144)
#define VSTATE USB(0x148)
#define VTIME  USB(0x14C)
#define VMODE  USB(0x150)
#define OWNER  USB(0x160)
#define ALT    USB(0x174)
#define BULK   USB(0x330)
#define BULK2  USB(0x334)
#define MASK0  USB(0x340)
#define SETUP  USB(0x348)
#define EP0    USB(0x34C)
#define COUNT0 USB(0x350)
#define DATA0  USB(0x354)
#define DATA1  USB(0x370)
#define MASK1  USB(0x398)
#define SET1   USB(0x3B0)
#define MODE   USB(0x3B4)
#define SPEED  USB(0x3B8)
#define STALL  USB(0x3BC)
#define SET2   USB(0x3C0)
#define FLAG_A USB(0x400)
#define ON_A   USB(0x404)
#define FLAG_D USB(0x410)
#define ON_D   USB(0x414)
#define TRANSCEIVER REG(0xD0000008)
#define GO     0x80000000u

#define BLOCKS 2048
#define PIECE  16384
u8 *disk, *picture;                     /* the test looks into the first and fills the second one */
volatile u32 picture_bytes = 1;
static u8 buffer[2][PIECE + 16] ALIGN(16);

static struct sem asked;
static u32 leftovers;                   /* so many data packets may still come although they have been refused: nobody knows whether a stall throws away what is already in the unit */
static bool configured, dead;           /* dead: whatever was going on has no sense any more, wait for the next command */

static void handler(void)
{
    u32 come = FLAG_A & ON_A & 0x80D8;
    if (WRONG(OPEN_INTERRUPT) && come) ON_A &= ~come; else irq_disable(0x35);
    sem_post(&asked);
}

static void pause(void)                 /* until the unit wants something. What it is the loop finds out */
{
    if (want.poll) { sleep_ms(1); return; }
    irq_enable(0x35);
    sem_wait(&asked, 5);
    if (!WRONG(OPEN_INTERRUPT)) irq_disable(0x35);
}

static u32 mask(u32 bytes) { return bytes < 4 ? (1u << bytes) - 1 : 15; }
static u32 word(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }
static u32 big(const u8 *p) { return (u32)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

/* ---------------------------------------------------------------- switching on */

static void prepare(void)
{
    if (WRONG(NO_PREPARE)) return;
    if (WRONG(PREPARE_AT_ONCE)) { BULK &= ~0xF00; return; }
    BULK |= 1;
    BULK &= ~0xF00;
    BULK &= ~1;
}

static void empty(void)
{
    DMA1 = 0x08000000;
    DMA1 |= 0x20000000;
    while (!(DMA1 & 0x40000000)) ;
}

static void tune(void)
{
    static const u16 values[] = { 0x013B, 0x0C83, 0x0E79, 0x150C, 0x1600, 0x1805 };
    u32 i;
    for (i = 0; i < COUNT(values); i++) {
        TUNEDATA = values[i];
        TUNE = 7;
        while (TUNE & 1 && !WRONG(TUNE_IN_A_HURRY)) ;
    }
}

static void connect(void)
{
    bool cam = want.webcam;
    if (!WRONG(TRANSCEIVER_OFF)) TRANSCEIVER &= ~0x100;
    if (!WRONG(BIT_15)) TRANSCEIVER &= ~0x8000;
    sleep_ms(10);
    if (!WRONG(NO_RESET)) LINK |= 0x40000;
    while (LINK & 0x40000 && !WRONG(NO_RESET_WAIT)) ;
    if (cam) {
        MODE |= 4;
        SET1 |= 1;
    } else {
        LINK |= GO;
        VFIFO |= 2;
        VFIFO &= ~2;
        DMA1 &= ~GO;
        DMA1 |= 0x20000000;
        while (!(DMA1 & 0x40000000)) ;
        DMA1 = 0x08000000;
    }
    SET1 |= 4;
    ON_B = 0;
    SET2 = 1;
    SET1 |= 0x34;
    MODE |= 1;
    if (want.full_speed) MODE |= 0x10; else MODE &= ~0x10;
    EP0 = 0x20;
    if (cam) STALL |= 0x700; else if (!WRONG(NO_STALL_VALUE)) STALL = 0x3700;
    COUNT0 = 0;
    BULK |= 4;
    if (!WRONG(STEP_LEFT_OUT)) USB(0x358) |= 4;
    FLAG_B = ~0u;
    ON_B = 0x0F000000;
    if (!WRONG(FLAGS_LAST)) FLAG_A = ~0u;
    ON_A = 0;
    ON_A = WRONG(NO_A2) ? 0x70001 : 0x70005;
    if (WRONG(FLAGS_LAST)) FLAG_A = ~0u;
    LINK |= 0xFFFF;
    SET2 |= 1;
    if (cam) {
        USB(0x28) = 0x80030100;
        VMODE = 1;
        VHEAD = WRONG(WRONG_HEADER) ? 2 : 12;
        VTIME = 3;
        USB(0x200) = 4;
        ON_D = 0x300;
        SET1 &= ~1;
        MODE &= ~4;
    } else {
        VFIFO &= ~1;
        VMODE &= ~1;
        OWNER &= ~1;
        FLAG_D = ~0u;
        ON_D = 0;
        ON_D |= 0x303;
        BULK = 0;
        BULK2 = 0;
        SET1 &= ~1;
    }
    LINK &= ~GO;
    if (!WRONG(NO_TUNING)) tune();
    if (WRONG(MODE_LATER)) MODE ^= 0x10;
    if (WRONG(UNKNOWN_REGISTER)) USB(0x204) = 1;
}

static void disconnect(void)
{
    LINK |= GO;
    TRANSCEIVER |= 0x100;
    TRANSCEIVER |= 0x8000;
    configured = false;
    dead = true;
}

/* ---------------------------------------------------------------- endpoint 0 */

static bool until0(u32 flag)            /* false: a bus reset or a new request has ended this one */
{
    while (!(FLAG_A & flag)) {
        if (FLAG_A & 5 || !(REG(0xD0000068) & 4)) return false;
        pause();
    }
    return true;
}

static bool send0(const u8 *p, u32 n)
{
    u32 i;
    EP0 |= 1;
    COUNT0 = 0;
    for (i = 0; i < n; i += 4) {
        if (!WRONG(NO_MASK0)) MASK0 = WRONG(WRONG_MASK0) ? 15 : mask(n - i);
        DATA0 = word(p + i);
    }
    if (n) COUNT0 = WRONG(WRONG_COUNT0) ? n + 1 : n;
    if (WRONG(ENABLE_FIRST)) ON_A |= 0x10;
    FLAG_A = 0x10;
    ON_A |= 0x10;
    EP0 |= 0x108;
    if (!until0(0x10)) return false;
    ON_A &= ~0x10;
    if (!WRONG(FLAG_STAYS)) FLAG_A = 0x10;
    if (!WRONG(BIT_8_STAYS)) EP0 &= ~0x100;
    return true;
}

static bool wait0(void)
{
    EP0 |= 0x20;
    EP0 &= ~1;
    FLAG_A = 8;
    ON_A |= 8;
    EP0 |= 0x100;
    if (!until0(8)) return false;
    ON_A &= ~8;
    FLAG_A = 8;
    EP0 &= ~0x100;
    return true;
}

static void answer(const void *data, u32 n, u32 wanted)
{
    const u8 *p = data;
    u32 at = 0, piece, most = WRONG(NO_PIECES) ? 256 : 64;
    bool empty_packet = n < wanted && !WRONG(NO_EMPTY_PACKET);
    if (!WRONG(MORE_THAN_WANTED)) n = MIN(n, wanted);
    do {
        piece = MIN(most, n - at);
        if (!send0(p + at, piece)) return;
        at += piece;
    } while (piece == 64 && (at < n || empty_packet));
    if (!WRONG(NO_STATUS)) wait0();
}

static bool receive0(u8 *p, u32 n)      /* one packet of data from the computer */
{
    u32 i, k, w;
    if (!wait0()) return false;
    n = MIN(n, COUNT0);
    for (i = 0; i < n; i += 4) {
        MASK0 = mask(n - i);
        for (w = DATA0, k = i; k < MIN(n, i + 4); k++, w >>= 8) p[k] = w;
    }
    EP0 |= 0x20;
    return true;
}

/* ---------------------------------------------------------------- descriptors */

#define W(n) (n) & 255, (n) >> 8
#define D(n) (n) & 255, (n) >> 8 & 255, (n) >> 16 & 255, (n) >> 24

static const u8 device[] = { 18, 1, W(0x200), 0, 0, 0, 64, W(0x1209), W(0x0001), W(0x100), 1, 2, 3, 1 };
static const u8 drive[] = {
    9, 2, W(32), 1, 1, 0, 0xC0, 50,
    9, 4, 0, 0, 2, 8, 6, 0x50, 0,
    7, 5, 0x81, 2, W(512), 0,
    7, 5, 0x02, 2, W(512), 0,
};
#define CONTROL_BYTES (13 + 15 + 7 + 11 + 9)
#define STREAM_BYTES (14 + 11 + 30 + 34)
static const u8 webcam[] = {
    9, 2, W(9 + 8 + 9 + CONTROL_BYTES + 7 + 5 + 9 + STREAM_BYTES + 3 * (9 + 7)), 2, 1, 0, 0xC0, 250,
    8, 11, 0, 2, 14, 3, 0, 2,
    9, 4, 0, 0, 1, 14, 1, 0, 2,
    13, 0x24, 1, W(0x100), W(CONTROL_BYTES), D(6000000), 1, 1,
    15, 0x24, 2, 1, W(0x201), 0, 0, W(0), W(0), W(0), 0,                    /* camera terminal without controls */
    7, 0x24, 4, 2, 1, 1, 0,                                                 /* selector */
    11, 0x24, 5, 3, 2, W(0), 2, W(1), 0,                                    /* processing unit: brightness */
    9, 0x24, 3, 4, W(0x101), 0, 3, 0,                                       /* output */
    7, 5, 0x83, 3, W(64), 8,
    5, 0x25, 3, W(64),
    9, 4, 1, 0, 0, 14, 2, 0, 0,
    14, 0x24, 1, 1, W(STREAM_BYTES), 0x85, 0, 4, 0, 0, 0, 1, 0,
    11, 0x24, 6, 1, 2, 1, 1, 0, 0, 0, 0,                                    /* MJPEG, two sizes */
    30, 0x24, 7, 1, 0, W(1280), W(720), D(8000000), D(400000000), D(1843200), D(333333), 1, D(333333),
    34, 0x24, 7, 2, 0, W(640), W(360), D(8000000), D(400000000), D(460800), D(333333), 2, D(333333), D(666666),
    9, 4, 1, 1, 1, 14, 2, 0, 0,  7, 5, 0x85, 5, W(256), 1,
    9, 4, 1, 2, 1, 14, 2, 0, 0,  7, 5, 0x85, 5, W(512), 1,
    9, 4, 1, 3, 1, 14, 2, 0, 0,  7, 5, 0x85, 5, W(1024), 1,
};
static const char *const strings[] = { "VeedPack test", "a name of exactly 31 characters", "0123456789ABCDEF" };
static u8 out[512];

static bool fast(void) { return !(SPEED & 2); }

static u32 configuration(u32 type, bool high)
{
    const u8 *from = want.webcam ? webcam : drive;
    u32 i, n = want.webcam ? sizeof webcam : sizeof drive;
    memcpy(out, from, n);
    out[1] = type;
    for (i = 0; i < n; i += out[i]) {
        if (out[i + 1] == 5 && (out[i + 3] & 3) == 2 && high == WRONG(WRONG_PACKET_SIZE)) out[i + 4] = 64, out[i + 5] = 0;
        if (out[i + 1] == 5 && (out[i + 3] & 3) == 1 && !high && out[i + 5] == 4) out[i + 5] = 2;
        if (WRONG(WRONG_ENDPOINT) && out[i + 1] == 5 && out[i + 2] == 0x81) out[i + 2] = 0x84;
        if (WRONG(WRONG_VIDEO_TOTAL) && out[i + 1] == 0x24 && out[i] == 14) out[i + 4]++;
        if (WRONG(WRONG_TERMINAL) && out[i + 1] == 0x24 && out[i] == 14) out[i + 8] = 2;
        if (WRONG(WRONG_DEFAULT_SIZE) && out[i + 1] == 0x24 && out[i + 2] == 6) out[i + 6] = 3;
    }
    if (WRONG(WRONG_TOTAL)) out[2]--;
    return n;
}

static u32 descriptor(u32 type, u32 n)  /* into out; returns the length, 0 = there is no such thing */
{
    static const u8 class[] = { 0xEF, 2, 1 };
    const char *s;
    u32 i;
    switch (type) {
    case 1:
        memcpy(out, device, 18);
        if (want.webcam) memcpy(out + 4, class, 3);
        return 18;
    case 2: return configuration(2, fast());
    case 3:
        if (!n) { memcpy(out, WRONG(LANGUAGE) ? "\x04\x03\x07\x04" : "\x04\x03\x09\x04", 4); return 4; }
        if (n > 3 && !WRONG(RUBBISH_STRING)) return 0;
        s = strings[(n - 1) % 3];
        if (n == 3 && WRONG(SHORT_SERIAL)) s = "42";
        for (i = 0; s[i]; i++) out[2 + 2 * i] = s[i], out[3 + 2 * i] = 0;
        out[0] = 2 + 2 * i; out[1] = 3;
        return out[0];
    case 6:
        if (want.full_speed || WRONG(NO_QUALIFIER)) return 0;
        memcpy(out, "\x0A\x06\x00\x02\x00\x00\x00\x40\x01\x00", 10);
        if (want.webcam) memcpy(out + 4, class, 3);
        return 10;
    case 7: return want.full_speed ? 0 : configuration(7, !fast());
    }
    return 0;
}

/* ---------------------------------------------------------------- requests of the webcam */

static u8 agreed[26];
static s16 brightness;

static bool video_request(u32 kind, u32 what, u32 value, u32 index, u32 length)
{
    static const s16 limits[] = { 0, -64, 64, 1, 2, 3, 0 };                 /* current, lowest, highest, step, length, info, default */
    u32 n;
    if (index == 1 && (value == 0x100 || value == 0x200)) {                 /* probe, commit */
        if (!agreed[2]) { agreed[2] = 1; agreed[3] = 1; }
        if (kind == 0x21 && what == 1 && length == 26) {
            if (!receive0(agreed, 26)) return true;
            if (agreed[3] != 2) agreed[3] = 1;
            send0(0, 0);
            return true;
        }
        n = agreed[3] == 2 ? 666666 : 333333;
        if (word(agreed + 4) != 666666 || agreed[3] != 2) memcpy(agreed + 4, &(u32){ 333333 }, 4);
        memcpy(agreed + 18, &(u32){ agreed[3] == 2 ? 460800 : 1843200 }, 4);
        memcpy(agreed + 22, &(u32){ fast() ? 1024 : 512 }, 4);
        if (kind != 0xA1) return false;
        if (what == 0x85) { answer(&(u16){ 26 }, 2, length); return true; }
        if (what == 0x86) { answer(&(u8){ 3 }, 1, length); return true; }
        if (what != 0x81 && what != 0x82 && what != 0x83 && what != 0x87) return false;
        answer(agreed, WRONG(PROBE_TOO_SHORT) ? 22 : 26, length);
        return true;
    }
    if (index != 0x300 || value != 0x200) return false;                     /* brightness */
    if (kind == 0x21 && what == 1 && length == 2) {
        if (receive0((u8 *)&brightness, 2)) send0(0, 0);
        return true;
    }
    if (kind != 0xA1 || what < 0x81 || what > 0x87) return false;
    n = what == 0x86 ? 1 : 2;
    answer(what == 0x81 ? &brightness : &limits[what - 0x81], n, length);
    return true;
}

/* ---------------------------------------------------------------- everything except the bulk transfers */

static void request(void)
{
    u32 a = SETUP, b = WRONG(SETUP_ONCE) ? 0 : SETUP, n;
    u32 kind = a & 255, what = a >> 8 & 255, value = a >> 16, index = b & 0xFFFF, length = b >> 16;
    static const u8 zero;
    if (!(kind & 0x60) && what != 6) {                                      /* the unit has answered already */
        seen.others++;
        if (WRONG(STALL_FOR_THE_UNIT)) STALL |= 1;
        return;
    }
    if (kind == 0x80) {
        n = descriptor(value >> 8, value & 255);
        if (n) { answer(out, n, length); return; }
        if (WRONG(NO_ANSWER)) return;
    }
    if (want.webcam && (kind & 0x7F) == 0x21 && video_request(kind, what, value, index, length)) return;
    if (!want.webcam && kind == 0xA1 && what == 0xFE && !value && !index && length == 1) { answer(&zero, 1, 1); return; }
    if (!want.webcam && kind == 0x21 && what == 0xFF && !value && !index && !length) {
        dead = true;
        prepare();
        if (!WRONG(NO_ABORT_AFTER_RESET)) empty();
        STALL |= 0x600;
        send0(0, 0);
        return;
    }
    STALL |= 1;
}

static void arm(void);

static void look(void)
{
    u32 f = FLAG_A, d = FLAG_D & 0x303;
    if (!(REG(0xD0000068) & 4)) dead = true;                                /* the cable is out, the unit does not tell it */
    if (f & 1) {
        FLAG_A = 1;
        configured = false;
        dead = true;
        seen.resets++;
        if (!WRONG(NO_CLEAN_UP)) { prepare(); empty(); }
        ON_A = 0x70005;
        if (WRONG(ARMED_TOO_EARLY)) arm();
    } else if (f & 0x30000) FLAG_A = f & 0x30000;
    else if (f & 0x40000) {
        FLAG_A = 0x40000;
        configured = dead = true;
        seen.configured++;
        if (WRONG(STATUS_FOR_THE_UNIT)) send0(0, 0);
    } else if (f & 4) {
        FLAG_A = 4;
        if (EP0 & 6) request();
    }
    if (d) FLAG_D = d & -d;
    if (d & 0x200) dead = true;                                             /* another setting: the picture that is just being sent is not wanted any more */
}

/* ---------------------------------------------------------------- bulk transfers. false: nobody wants it any more */

static bool until(volatile u32 *flags, u32 flag)
{
    while (!(*flags & flag)) {
        look();
        if (dead) return false;
        if (!(*flags & flag)) pause();
    }
    return true;
}

static void arm(void)
{
    prepare();
    DMA1 = 0x08000000;
    BULK2 |= 1;
    BULK |= 4;
    FLAG_A = 0x80;
    ON_A |= 0x80;
    BULK |= 0x200;
}

static bool receive_packet(u8 *p, u32 room, u32 *length)
{
    u32 n, i, k, w;
    arm();
    if (!until(&FLAG_A, 0x80)) return false;
    ON_A &= ~0x80;
    FLAG_A = 0x80;
    BULK &= ~0x300;
    if (WRONG(NO_LENGTH)) n = 31;
    else n = BULK2 & 4 && !WRONG(WRONG_BUFFER) ? USB(0x368) | USB(0x36C) << 8 : USB(0x39C) | USB(0x3A0) << 8;
    if (WRONG(READS_TOO_MUCH)) n += 4;
    prepare();
    for (i = 0; i < n; i += 4) {
        if (!WRONG(NO_MASK1)) MASK1 = mask(n - i);
        for (w = DATA1, k = i; k < MIN(room, i + 4); k++, w >>= 8) p[k] = w;
    }
    if (!WRONG(BUFFER_NOT_FREED)) BULK |= 8;
    *length = n;
    return true;
}

static bool receive_dma(u8 *p, u32 n)
{
    if (WRONG(NOT_ALIGNED)) p += 4;
    prepare();
    if (WRONG(NO_ABORT)) DMA1 = 0x08000000; else empty();
    BULK |= 4;
    BULK2 |= 1;
    ADDR1 = (u32)p;
    if (WRONG(OLD_LENGTH)) DMA1 |= 0x40;
    DMA1 |= n;
    DMA1 |= 0x10000000;
    FLAG_B = 0x02000000;
    ON_B |= 0x02000000;
    if (WRONG(BULK_BEFORE_DMA)) BULK |= 0x200;
    DMA1 |= GO;
    if (!WRONG(BULK_BEFORE_DMA)) BULK |= 0x200;
    if (!until(&FLAG_B, 0x02000000)) return false;
    if (!WRONG(FLAG_B_STAYS)) FLAG_B = 0x02000000;
    ON_B &= ~0x02000000;
    BULK &= ~0x300;
    if (!WRONG(NO_FORGET)) cache_forget(p, n);
    return true;
}

static bool send_packet(const u8 *p, u32 n)
{
    u32 i;
    prepare();
    BULK |= 4;
    BULK2 |= 1;
    BULK |= 0x100;
    for (i = 0; i < n; i += 4) {
        if (!WRONG(NO_MASK1)) MASK1 = mask(n - i);
        DATA1 = word(p + i);
    }
    FLAG_A = 0x40;
    ON_A |= 0x40;
    BULK |= 0x10;
    if (!until(&FLAG_A, 0x40)) return false;
    ON_A &= ~0x40;
    FLAG_A = 0x40;
    BULK &= ~0x300;
    return true;
}

static bool send_dma(u8 *p, u32 n)
{
    if (!WRONG(NO_FLUSH)) cache_flush();
    if (WRONG(ODD_ADDRESS)) p += 2;
    if (WRONG(WRONG_DMA_LENGTH)) n -= 100;
    prepare();
    OWNER &= ~1;
    BULK |= 4;
    BULK |= 0x100;
    BULK2 |= 1;
    ADDR1 = (u32)p;
    DMA1 |= n;
    DMA1 &= ~0x10000000;
    FLAG_A = 0x8000;
    ON_A |= 0x8000;
    DMA1 |= GO;
    if (WRONG(CHANGED_TOO_EARLY)) p[n - 1] ^= 1;
    if (!until(&FLAG_A, 0x8000)) return false;
    ON_A &= ~0x8000;
    FLAG_A = 0x8000;
    BULK &= ~0x300;
    return true;
}

static bool send(u8 *p, u32 n)          /* whole blocks by DMA, the rest by the processor. Afterwards the last packet is at the computer if it was not a whole block */
{
    u32 whole = n & ~511, most = fast() ? 512 : 64, piece;
    if (whole && !send_dma(p, whole)) return false;
    for (p += whole, n -= whole; n; p += piece, n -= piece) if (!send_packet(p, piece = MIN(n, most))) return false;
    return true;
}

/* ---------------------------------------------------------------- the drive */

static u8 sense[18] = { 0x70, 0, 0, 0, 0, 0, 0, 10 };
static struct { u32 tag, total; bool to_pc; } now;

static bool swallow(u32 n)              /* data that nobody wants. A stall instead of it is dangerous: if the last packet is in the unit already, it hits the next command */
{
    u32 k;
    while (n) {
        k = MIN(n & ~511, PIECE);
        if (!(k ? receive_dma(buffer[0], k) : receive_packet(buffer[0], PIECE, &k))) return false;
        n -= MIN(k, n);
    }
    return true;
}

static void finish(u32 moved, u32 result)       /* the end of a command. If fewer data have been moved than announced, the computer has to learn that before the status comes */
{
    u32 rest = now.total - moved, s[4] = { WRONG(WRONG_SIGNATURE) ? 0x43425355 : 0x53425355, WRONG(WRONG_TAG) ? now.tag + 1 : now.tag, WRONG(WRONG_REST) ? rest + 1 : rest, result };
    if (rest && now.to_pc) {
        if (moved % (fast() ? 512 : 64) == 0 && !WRONG(NO_STALL_AT_THE_END)) STALL |= 2;                /* a short packet at the end says the same */
        if (WRONG(STALL_TAKEN_BACK)) STALL &= ~2;
    } else if (rest && want.protected == 2) {
        STALL |= 4;
        leftovers = 2;
    } else if (rest && !swallow(rest)) return;
    send_packet((u8 *)s, WRONG(SHORT_STATUS) ? 12 : 13);
}

static void fail(u32 key, u32 code)     /* an error: nothing has been moved */
{
    sense[2] = key;
    sense[12] = code;
    finish(0, 1);
}

static void reply(u8 *p, u32 n)         /* a short answer */
{
    if (n && !(now.total && now.to_pc) && !WRONG(NO_PHASE_ERROR)) { finish(0, 2); return; }
    n = MIN(n, now.total);
    if (!n || send(p, n)) finish(n, 0);
}

static void blocks(u32 at, u32 n, bool to_pc)
{
    u32 i = 0, piece, bytes = MIN(n * 512, now.total), end = at + bytes / 512;
    if (at + n > BLOCKS) { fail(5, 0x21); return; }
    if (!to_pc && want.protected) { fail(7, 0x27); return; }
    if (n && (n * 512 > now.total || to_pc != now.to_pc) && !WRONG(NO_PHASE_ERROR)) { finish(0, 2); return; }         /* the computer has announced too little or the other direction */
    for (; at < end; at += piece / 512, i ^= 1) {
        piece = MIN((end - at) * 512, PIECE);
        if (to_pc) {
            bool last = bytes < now.total && at + piece / 512 == end;       /* a stall follows, so the last packet has to go by the processor: only A6 says that it has arrived */
            u32 size = fast() || WRONG(BIG_PACKET) ? 512 : 64, tail = last ? 512 : 0;
            memcpy(buffer[i], disk + at * 512, piece);
            if (piece > tail && !send_dma(buffer[i], piece - tail)) return;
            for (; tail; tail -= size) if (!send_packet(buffer[i] + piece - tail, size)) return;
        } else {
            if (!receive_dma(buffer[i], WRONG(SHORT_TRANSFER) ? PIECE : piece)) return;
            memcpy(disk + at * 512, buffer[i], piece);
        }
    }
    finish(bytes, 0);
}

static void command(void)
{
    static const u8 inquiry[36] = "\0\x80\x02\x02\x1F\0\0\0VeedPackTest drive      1.0 ";
    u8 c[32] ALIGN(4), a[36] ALIGN(4);
    u32 n;
    if (!receive_packet(c, 32, &n)) return;
    if (n != 31 && leftovers) { leftovers--; return; }
    leftovers = 0;
    if (!WRONG(TAKES_WRONG_COMMANDS) && (n != 31 || word(c) != 0x43425355 || c[13] || c[14] < 1 || c[14] > 16)) {
        STALL |= 6;
        while (!dead) { look(); pause(); }                                  /* only the reset request or a bus reset help now */
        return;
    }
    seen.commands++;
    now.tag = word(c + 4);
    now.total = word(c + 8);
    now.to_pc = c[12] >> 7;
    memset(a, 0, sizeof a);
    switch (c[15]) {
    case 0x00: case 0x1B: case 0x1E: case 0x2F: case 0x35: reply(a, 0); break;
    case 0x03: memcpy(a, sense, 18); memset(sense + 2, 0, 1); sense[12] = 0; reply(a, MIN(c[19], WRONG(SENSE_LENGTH) ? 16 : 18)); break;
    case 0x12: if (c[16] & 1) fail(5, 0x24); else { memcpy(a, inquiry, 36); reply(a, MIN(c[19], 36)); } break;
    case 0x1A: a[0] = 3; a[2] = want.protected ? 0x80 : 0; reply(a, MIN(c[19], 4)); break;
    case 0x23: a[3] = 8; a[6] = BLOCKS >> 8; a[8] = 2; a[10] = 2; reply(a, MIN((u32)c[22] << 8 | c[23], 12)); break;
    case 0x25: a[2] = (BLOCKS - 1) >> 8; a[3] = (BLOCKS - 1) & 255; a[6] = 2; reply(a, 8); break;
    case 0x28: case 0x2A: blocks(big(c + 17), (u32)c[22] << 8 | c[23], c[15] == 0x28); break;
    default: fail(5, 0x20);
    }
}

/* ---------------------------------------------------------------- the webcam */

static bool stream(void)                /* one picture */
{
    u32 end = now_ms() + 100, n = WRONG(HALF_PICTURE) ? picture_bytes / 2 : picture_bytes;
    while (VSTATE & 2) { look(); if (dead || now_ms() > end) return false; sleep_ms(1); }
    VFIFO |= 2;
    VFIFO &= ~2;
    VSTATE = 1;
    OWNER |= 1;
    ADDR1 = (u32)picture;
    DMA1 |= n;
    DMA1 &= ~0x10000000;
    FLAG_A = 0x01000000;
    ON_A |= 0x01000000;
    DMA1 |= GO;
    if (!until(&FLAG_A, 0x01000000)) return false;
    ON_A &= ~0x01000000;
    FLAG_A = 0x01000000;
    FLAG_A = 0x00200000;
    for (end = now_ms() + 100; !(FLAG_A & 0x00200000); sleep_ms(1)) { look(); if (dead || now_ms() > end) return false; }
    if (!WRONG(NO_END_MARK)) VSTATE = 2;
    seen.pictures++;
    return true;
}

static void stop_video(void)
{
    VFIFO |= 2;
    VFIFO &= ~2;
    DMA1 &= ~GO;
    DMA1 |= 0x20000000;
    while (!(DMA1 & 0x40000000)) ;
    DMA1 = 0x08000000;
}

/* ---------------------------------------------------------------- main loop */

void main_thread(void *none)
{
    bool in = false;
    (void)none;
    irq_set(0x35, handler);
    disk = mem_alloc(BLOCKS * 512);
    picture = mem_alloc(200000);
    for (;;) {
        bool cable = REG(0xD0000068) & 4;
        if (cable && !in) { if (!WRONG(TOO_EARLY)) sleep_ms(100); connect(); }
        if (!cable && in) disconnect();
        in = cable;
        if (!in) { sleep_ms(1); continue; }
        look();
        dead = false;
        if (!configured) pause();
        else if (!want.webcam) command();
        else if (FLAG_D & 0x200) continue;                                  /* looks at the new setting first, else its flag would end a picture that has just begun */
        else if (ALT >> 4 & 15) { if (!stream()) stop_video(); }
        else sleep_ms(1);
        if (WRONG(NO_DISCONNECT_TIME) && seen.commands == 3) { seen.commands++; disconnect(); sleep_ms(50); connect(); }
    }
}
