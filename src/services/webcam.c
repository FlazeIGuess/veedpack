/* VeedPack: the camera as a webcam: USB video class (UVC) 1.0, motion JPEG in three sizes
 *
 * The unit cuts the pictures into packets itself, and it seems to know its endpoints, the settings of the second interface and their packet
 * sizes. So all these numbers are those of docs/hardware/usb.md. The camera has nothing that the computer could adjust, therefore there is no
 * processing unit: the camera leads straight to the output.
 *
 * The computer proposes a size ("probe"), reads what has become of the proposal and decides ("commit"). Then it chooses a setting of the
 * second interface: 0 = no pictures. */
#include "../drivers/usb_unit.h"

#define INTERVAL 400000                                     /* of two pictures, 100 ns: 25 per second */
#define TWO(n) (n) & 255, (n) >> 8 & 255
#define FOUR(n) TWO(n), (n) >> 16 & 255, (n) >> 24 & 255
enum { SIZE_BYTES = 30, PROPOSAL_BYTES = 26 };

static const u16 sizes[][2] = { { 640, 480 }, { 1280, 720 }, { 320, 240 } };        /* the first one is what the computer gets if it does not say anything. The last one is the real size of all effects */
static u32 proposed;                                        /* number of the size */
static u8 hint;                                             /* what the computer wants to keep in its proposal. We only tell it again */
static volatile u32 chosen, pictures;

static struct { const u8 *jpeg; u32 bytes, w, wait_ms; int result; } picture;       /* from webcam_send to the thread */
static volatile enum { NONE, OFFERED, TAKEN } state;        /* of it */
static struct sem answered;
static struct mutex one;                                    /* picture at a time */

static u32 largest(u32 size) { return sizes[size][0] * sizes[size][1] * 2; }        /* no JPEG file needs more; computers reserve memory for it */

/* ---------------------------------------------------------------- questions of the computer, in the interrupt */

static void put(u8 *p, u32 n)
{
    u32 i;
    for (i = 0; i < 4; i++) p[i] = n >> 8 * i;
}

static int request(const struct usb_request *r, u8 *data)
{
    bool commit = r->value == 0x0200;
    u32 size = commit ? chosen : proposed;
    if (r->type != (r->number & 0x80 ? 0xA1 : 0x21) || r->index != 1 || (r->value != 0x0100 && !commit)) return USB_REFUSED;
    switch (r->number) {
    case 0x01:                                              /* set */
        if (r->length < PROPOSAL_BYTES) return USB_REFUSED;
        hint = data[0];
        proposed = data[3] - 1u < COUNT(sizes) ? data[3] - 1 : 0;
        if (commit && chosen != proposed) { chosen = proposed; usb_again(); }       /* nobody wants the rest of a picture that has another size */
        return 0;
    case 0x87: size = 0; break;                             /* default */
    case 0x81: case 0x82: case 0x83: break;                 /* current, minimum, maximum: each size has only one variant */
    case 0x84: memset(data, 0, PROPOSAL_BYTES); return PROPOSAL_BYTES;              /* steps: none */
    case 0x85: data[0] = PROPOSAL_BYTES; data[1] = 0; return 2;                     /* length */
    case 0x86: data[0] = 3; return 1;                       /* it can be read and set */
    default: return USB_REFUSED;
    }
    memset(data, 0, PROPOSAL_BYTES);
    data[0] = hint;
    data[2] = 1;                                            /* format */
    data[3] = size + 1;
    put(data + 4, INTERVAL);
    put(data + 18, largest(size));
    put(data + 22, usb_packet() == 512 ? 1024 : 512);       /* in one packet: tells the computer which setting it needs */
    return PROPOSAL_BYTES;
}

/* ---------------------------------------------------------------- pictures */

static bool change(u32 from, u32 to)                        /* sender and thread may want it at the same time, only one of them succeeds */
{
    u32 s = irq_off();
    bool yes = state == from;
    if (yes) state = to;
    irq_restore(s);
    return yes;
}

static bool wanted(u32 w) { return usb_setting() && w == sizes[chosen][0]; }        /* somebody is watching, in this size */

static void work(bool reset)
{
    if (reset) proposed = chosen = 0;
    while (usb_pause(FOREVER)) {
        if (!change(OFFERED, TAKEN)) continue;
        /* the computer may have chosen another size since webcam_send has looked. If it does so from now on, usb_again ends the picture */
        picture.result = wanted(picture.w) ? video_send(picture.jpeg, picture.bytes, picture.wait_ms) : E_NOT_THERE;
        if (!picture.result) pictures++;
        state = NONE;
        sem_post(&answered);
    }
}

bool webcam_wanted(u32 *w, u32 *h)
{
    u32 size = chosen;
    *w = sizes[size][0];
    *h = sizes[size][1];
    return usb_setting();
}

/* A picture that is too large for the unit, for the computer or for the time is not even begun, or the computer would show a damaged one */
static bool too_large(u32 bytes, u32 ms)
{
    u32 packet = MIN(128u << usb_setting(), usb_packet() * 8) - 12;                 /* there is one every 125 us, in full speed every ms */
    return bytes >> 18 || bytes > largest(chosen) || bytes / packet >= ms * (usb_packet() == 512 ? 8 : 1);
}

int webcam_send(const u8 *jpeg, u32 bytes, u32 w, u32 wait_ms)
{
    int r = E_NOT_THERE;
    mutex_lock(&one);
    if (wanted(w) && too_large(bytes, wait_ms)) r = E_TIMEOUT;
    else if (wanted(w)) {
        picture.jpeg = jpeg;
        picture.bytes = bytes;
        picture.w = w;
        picture.wait_ms = wait_ms;
        picture.result = r;
        state = OFFERED;
        usb_wake();
        while (!sem_wait(&answered, 20) && (usb_setting() || !change(OFFERED, NONE))) { }           /* nobody takes it any more: back again */
        r = picture.result;
    }
    mutex_unlock(&one);
    return r;
}

static void info(struct usb_info *i)
{
    i->state = usb_setting() ? USB_AT_WORK : USB_THERE;
    i->pictures = pictures;
}

int webcam_start(void)
{
#define SIZE(number, w, h) SIZE_BYTES, 0x24, 7, number, 0, TWO(w), TWO(h), FOUR(w * h), FOUR(w * h * 40), FOUR(w * h * 2), FOUR(INTERVAL), 1, FOUR(INTERVAL)
#define SETTING(number, bytes) 9, 4, 1, number, 1, 14, 2, 0, 0, 7, 5, 0x85, 5, TWO(bytes), 1                     /* packets every 125 us (1 ms in full speed), without a fixed clock */
    enum { CAMERA_BYTES = 13 + 18 + 9, VIDEO_BYTES = 14 + 11 + 3 * SIZE_BYTES + 6, ALL = 9 + 8 + 9 + CAMERA_BYTES + 7 + 5 + 9 + VIDEO_BYTES + 3 * 16 };
    static const u8 configuration[] = {
        9, 2, TWO(ALL), 2, 1, 0, 0xC0, 50,                  /* two interfaces; a supply of its own, 100 mA for the battery */
        8, 11, 0, 2, 14, 3, 0, 2,                           /* that belong together */
        9, 4, 0, 0, 1, 14, 1, 0, 2,                         /* the first one: what there is */
        13, 0x24, 1, TWO(0x0100), TWO(CAMERA_BYTES), FOUR(6000000), 1, 1,           /* UVC 1.00, clock of the time stamps, the pictures come from interface 1 */
        18, 0x24, 2, 1, TWO(0x0201), 0, 0, 0, 0, 0, 0, 0, 0, 3, 0, 0, 0,            /* 1: a camera, nothing can be adjusted */
        9, 0x24, 3, 2, TWO(0x0101), 0, 1, 0,                /* 2: output to USB, comes from 1 */
        7, 5, 0x83, 3, TWO(64), 16, 5, 0x25, 3, TWO(64),    /* for messages, there are never any */
        9, 4, 1, 0, 0, 14, 2, 0, 0,                         /* the second one: the pictures. Setting 0 = none */
        14, 0x24, 1, 1, TWO(VIDEO_BYTES), 0x85, 0, 2, 0, 0, 0, 1, 0,                /* one format; comes from 2 */
        11, 0x24, 6, 1, 3, 0, 1, 0, 0, 0, 0,                /* motion JPEG, three sizes, the first one is the usual one */
        SIZE(1, 640, 480),
        SIZE(2, 1280, 720),
        SIZE(3, 320, 240),
        6, 0x24, 13, 1, 1, 4,                               /* colours like every JPEG file */
        SETTING(1, 256), SETTING(2, 512), SETTING(3, 1024),
    };
    static const struct usb_device webcam = { USB_WEBCAM, 0xEF, 2, 1, true, USB_MAKER " Camera", configuration, request, work, info };
    _Static_assert(sizeof configuration == ALL && ALL <= USB_LONGEST, "length of the configuration");
    if (usb_started()) return E_BUSY;
    pictures = proposed = chosen = hint = 0;
    return usb_begin(&webcam, 0);
}
