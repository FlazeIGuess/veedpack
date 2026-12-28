/* VeedPack: the USB unit. Registers, the order of all steps and what is only guessed about them: docs/hardware/usb.md
 *
 * The unit answers most of the standard requests by itself. The rest of the work has two places:
 *
 *   interrupt   endpoint 0 with descriptors and class requests, bus reset, the end of every transfer. So the computer gets its answers
 *               also while the thread waits for a slow card
 *   thread      looks for the cable, switches the unit on and off and runs the service (usb_unit.h), which starts transfers and waits
 *
 * The unit gives no sign if the computer has given up a transfer. The way out is always one of the events that begin a new conversation or
 * end the last one. They are counted (beginnings): a transfer of an old conversation is not started any more, and who waits for one
 * is sent away with E_NOT_THERE.
 *
 * Interrupt and thread change the same registers, so the thread does it with interrupts off. */
#include "usb_unit.h"

/* ---- registers ---- */
#define USB_AT 0xD1100000
#define USB(o) REG(USB_AT + (o))
enum {
    DMA = 0x000, ADDRESS = 0x004, TUNE = 0x020, TUNE_DATA = 0x024, VIDEO_SETUP = 0x028, LINK = 0x080,
    ON_B = 0x084, FLAG_B = 0x088, FLAG_A = 0x400, ON_A = 0x404, FLAG_D = 0x410, ON_D = 0x414, FLAG_C = 0x420, ON_C = 0x424,         /* events: flags and what may interrupt */
    VIDEO_FIFO = 0x140, VIDEO_HEAD = 0x144, VIDEO_STATE = 0x148, VIDEO_TIME = 0x14C, VIDEO_MODE = 0x150, OWNER = 0x160, SETTINGS = 0x174, VIDEO_SETUP_2 = 0x200,
    BULK = 0x330, BULK2 = 0x334, LENGTH = 0x39C, LENGTH_HIGH = 0x3A0, OTHER_LENGTH = 0x368, OTHER_LENGTH_HIGH = 0x36C, DATA1 = 0x370, MASK1 = 0x398,
    MASK0 = 0x340, SETUP = 0x348, EP0 = 0x34C, COUNT0 = 0x350, DATA0 = 0x354, START_ONLY = 0x358,
    SET1 = 0x3B0, MODE = 0x3B4, SPEED = 0x3B8, STALL = 0x3BC, SET2 = 0x3C0,
};
enum { UNIT_RESET = 1 << 18 };                              /* LINK */
#define ALONE (1u << 31)                                    /* LINK: disconnected */
enum { DMA_IDLE = 1 << 27, FROM_COMPUTER = 1 << 28, DMA_EMPTY = 1 << 29, DMA_IS_EMPTY = 1 << 30 };          /* DMA; the length is below */
#define DMA_GO (1u << 31)
enum { CHANGING = 1 << 0, ALWAYS_ON = 1 << 2, HAS_BEEN_READ = 1 << 3, SEND_IT = 1 << 4, SENDING = 1 << 8, RECEIVING = 1 << 9 };              /* BULK */
enum { TO_COMPUTER0 = 1 << 0, SETUP_WAITS = 3 << 1, SEND_IT0 = 1 << 3, NOT_SENT = 1 << 4, THROW_AWAY = 1 << 5, HAS_DATA = 1 << 6, ON0 = 1 << 8 };       /* EP0 */
enum { BUS_RESET = 1 << 0, SETUP_CAME = 1 << 2, RECEIVED0 = 1 << 3, SENT0 = 1 << 4, SENT = 1 << 6, RECEIVED = 1 << 7, DMA_SENT = 1 << 15,                /* group A */
       SLEEP = 3 << 16, CONFIGURED = 1 << 18, VIDEO_EMPTY = 1 << 21, VIDEO_SENT = 1 << 24 };
enum { DMA_RECEIVED = 1 << 25 };                            /* group B */
enum { ANSWERED = 1 << 0, NEW_ADDRESS = 1 << 8, NEW_SETTING = 1 << 9 };             /* group D */
enum { ALWAYS_A = BUS_RESET | SETUP_CAME | SLEEP | CONFIGURED, ALWAYS_B = 0x0D000000, ALWAYS_D = 0x303 };

#define TRANSCEIVER 0xD0000008                              /* bits 8 and 15: 1 = off */
#define HIGH_SPEED_REGISTER 0x60                            /* of the always-on part: bit 3 = 0 means only full speed */
enum { IRQ_USB = 0x35 };

/* ---- times, ms ---- */
enum { LOOK = 20,                                           /* so often the thread looks at the cable */
       SETTLE = 125,                                        /* after plugging in: 100, and the last look without a cable was a bit earlier */
       GAP = 50,                                            /* a shorter one is no pulled out cable but a bad contact */
       REST = 400,                                          /* between two connections, so that the computer notices the difference */
       FOR_COMPUTER = 2000,                                 /* it has asked something until then, or it is a charger */
       FOR_PICTURE_END = 20 };                              /* the last packets of a picture need less than 5 */

u32 usb_number;

/* ---- state ---- */
static const struct usb_device *volatile device;            /* 0 = not started */
static void *lent;                                          /* memory of the service */
static struct sem event, asked, ended;                      /* something has happened, for the thread; a request has come; the thread is at its end */
static volatile bool stopping, configured, fresh;           /* fresh: there was a bus reset, the service has not been told yet */
static volatile u32 beginnings;                             /* of conversations */
static u32 ours;                                            /* the one that the service is busy with */
static volatile bool on;                                    /* connected ... */
static volatile u32 since;                                  /* ... or not, since then */
static bool only_full;                                      /* the computer shall not even try high speed */
static volatile bool slow;                                  /* full speed it is */

static volatile u32 busy;                                   /* the flag that ends the running transfer, 0 = none is running */
static volatile int result;                                 /* of the last one */
static void *target; static u32 target_bytes;               /* RAM that it fills, bytes = 0: the processor does it */

static struct usb_request request;                          /* on endpoint 0, the last one */
static u32 answer[USB_LONGEST / 4];                         /* its data in both directions */
static u32 at, end;                                         /* bytes of them that have passed and that will have to pass */
static bool empty_too;                                      /* a packet without data has to end them */
static bool late;                                           /* the computer waits until the thread listens (USB_LATER) */

/* ---------------------------------------------------------------- small steps. Interrupts are off */

static void put(u32 port, u32 mask, const void *data, u32 bytes)
{
    const u32 *w = data;
    for (; bytes; bytes -= MIN(bytes, 4)) { USB(mask) = bytes < 4 ? (1 << bytes) - 1 : 15; USB(port) = *w++; }
}

static void get(u32 port, u32 mask, void *data, u32 bytes)  /* writes whole words */
{
    u32 *w = data;
    for (; bytes; bytes -= MIN(bytes, 4)) { USB(mask) = bytes < 4 ? (1 << bytes) - 1 : 15; *w++ = USB(port); }
}

static void prepare(void)                                   /* goes before every bulk transfer: both directions off */
{
    USB(BULK) |= CHANGING;
    USB(BULK) &= ~0xF00;
    USB(BULK) &= ~CHANGING;
}

static void empty_dma(void)
{
    u32 start = now_us();
    USB(DMA) = DMA_IDLE;
    USB(DMA) |= DMA_EMPTY;
    while (!(USB(DMA) & DMA_IS_EMPTY) && now_us() - start < 50) { }
}

static void empty_video(void)
{
    USB(VIDEO_FIFO) |= 2;
    USB(VIDEO_FIFO) &= ~2;
}

static void begin_again(void)
{
    beginnings++;
    sem_post(&event);
}

/* ---------------------------------------------------------------- endpoint 0, in the interrupt */

void usb_serial(char *to)                                   /* mass storage allows only 0 ... 9 and A ... F */
{
    u32 i;
    memcpy(to, "5650", 4);                                  /* VP */
    for (i = 0; i < 8; i++) to[4 + i] = "0123456789ABCDEF"[usb_number >> (28 - 4 * i) & 15];
    to[12] = 0;
}

static int descriptor(u32 type, u32 number)                 /* writes it into answer, returns its length */
{
    const u8 *c = device->configuration;
    u8 *d = (u8 *)answer;
    const char *s;
    char serial[13];
    u32 i, n;
    if (type >= 6 && only_full) return USB_REFUSED;         /* there is no other speed */
    switch (type) {
    case 1: case 6: {                                       /* device; and what is different at the other speed: nothing */
        const u8 whole[] = { 18, type, 0x00, 0x02, device->class, device->subclass, device->protocol, 64, USB_VENDOR & 255, USB_VENDOR >> 8,
                             device->product & 255, device->product >> 8, USB_RELEASE & 255, USB_RELEASE >> 8, 1, 2, 3, 1 };
        memcpy(d, whole, sizeof whole);
        if (type == 1) return 18;
        d[0] = 10; d[8] = 1; d[9] = 0;
        return 10;
    }
    case 2: case 7:                                         /* configuration for this speed and for the other one */
        if (number) break;
        n = c[2] | c[3] << 8;
        memcpy(d, c, n);
        d[1] = type;
        if ((usb_packet() == 512) == (type == 2)) return n;
        for (i = 0; i < n; i += d[i]) if (d[i + 1] == 5) {  /* endpoints in full speed */
            if (d[i + 3] == 2) { d[i + 4] = 64; d[i + 5] = 0; }                     /* bulk */
            else d[i + 5] = MIN(d[i + 5], 2);               /* the high byte: not more than 512 */
        }
        return n;
    case 3:                                                 /* text */
        if (!number) { answer[0] = 0x04090304; return 4; }  /* languages: English */
        usb_serial(serial);
        if (!(s = number == 1 ? USB_MAKER : number == 2 ? device->name : number == 3 ? serial : 0)) break;
        for (n = 2; *s; n += 2) { d[n] = *s++; d[n + 1] = 0; }
        d[0] = n; d[1] = 3;
        return n;
    }
    return USB_REFUSED;
}

static void send0(void)                                     /* the next packet; without data if there are none left */
{
    u32 n = MIN(end - at, 64);
    USB(EP0) |= TO_COMPUTER0;
    USB(COUNT0) = 0;
    if (n) { put(DATA0, MASK0, (u8 *)answer + at, n); USB(COUNT0) = n; }
    at += n;
    USB(FLAG_A) = SENT0;
    USB(ON_A) |= SENT0;
    USB(EP0) |= ON0 | SEND_IT0;
}

static void listen0(void)                                   /* for the next packet, or for the empty one that says that all has arrived */
{
    USB(EP0) |= THROW_AWAY;
    USB(EP0) &= ~TO_COMPUTER0;
    USB(FLAG_A) = RECEIVED0;
    USB(ON_A) |= RECEIVED0;
    USB(EP0) |= ON0;
}

static void reply(int n)
{
    if (n == USB_LATER) { late = true; return; }
    if (n < 0) { USB(STALL) |= 1; return; }                 /* the next setup packet ends it */
    at = 0;
    end = MIN((u32)n, request.length);
    empty_too = end && end < request.length && !(end & 63); /* else the computer would wait for more */
    send0();
}

static void setup(void)
{
    u32 w[2], waiting;
    USB(FLAG_A) = SETUP_CAME;
    if (!(USB(EP0) & SETUP_WAITS)) return;
    w[0] = USB(SETUP);
    w[1] = USB(SETUP);
    slow = USB(SPEED) & 2;                                  /* known since the end of the bus reset */
    memcpy(&request, w, sizeof request);
    waiting = USB(ON_A) & (SENT0 | RECEIVED0);
    if (waiting) {                                          /* the computer has given up the last one */
        USB(ON_A) &= ~waiting;
        USB(FLAG_A) = waiting;
        USB(EP0) &= ~ON0;
    }
    at = end = 0;
    late = false;
    sem_post(&asked);
    if (!device->configuration) return;                     /* usb_computer: that was all we wanted to know */
    switch (request.type & 0x60) {
    case 0x00:                                              /* standard: the unit answers all others, a second answer would only get in the way */
        if (request.number == 6) reply(descriptor(request.value >> 8, request.value & 255));
        break;
    case 0x20:                                              /* class */
        if (request.type & 0x80 || !request.length) reply(device->request(&request, (u8 *)answer));
        else if (request.length > sizeof answer) reply(USB_REFUSED);
        else { end = request.length; listen0(); }
        break;
    default: reply(USB_REFUSED);
    }
}

static void sent0(void)
{
    if (USB(EP0) & NOT_SENT) { USB(FLAG_A) = SENT0; return; }
    USB(ON_A) &= ~SENT0;
    USB(FLAG_A) = SENT0;
    USB(EP0) &= ~ON0;
    if (at < end) send0();
    else if (empty_too) { empty_too = false; send0(); }
    else if (request.type & 0x80) listen0();
}

static void received0(void)
{
    u32 n;
    if (at < end && !(USB(EP0) & HAS_DATA)) { USB(FLAG_A) = RECEIVED0; return; }
    USB(ON_A) &= ~RECEIVED0;
    USB(FLAG_A) = RECEIVED0;
    USB(EP0) &= ~ON0;
    if (at == end) return;                                  /* nothing but the sign that all has arrived */
    n = MIN(USB(COUNT0), end - at);
    get(DATA0, MASK0, (u8 *)answer + at, n);
    USB(EP0) |= THROW_AWAY;
    at += n;
    if (at < end) listen0();
    else reply(device->request(&request, (u8 *)answer));
}

/* ---------------------------------------------------------------- interrupt */

static void bus_reset(void)
{
    USB(FLAG_A) = BUS_RESET;
    prepare();
    empty_dma();
    USB(ON_A) = ALWAYS_A;
    busy = 0;
    late = configured = false;
    fresh = true;
    begin_again();
}

static void finished(void)                                  /* the transfer that somebody waits for */
{
    u32 n = 0;
    if (busy == DMA_RECEIVED) { USB(FLAG_B) = busy; USB(ON_B) &= ~busy; }
    else { USB(ON_A) &= ~busy; USB(FLAG_A) = busy; }
    if (busy == VIDEO_SENT) USB(FLAG_A) = VIDEO_EMPTY;      /* video_send waits for it now. Here and not there: the rest may be out in no time */
    else USB(BULK) &= ~(SENDING | RECEIVING);
    if (busy == RECEIVED) {
        bool other = USB(BULK2) & 4;                        /* there are two buffers with a length of their own */
        n = (USB(other ? OTHER_LENGTH : LENGTH) & 255) | (USB(other ? OTHER_LENGTH_HIGH : LENGTH_HIGH) & 255) << 8;
        n = MIN(n, 512);
        prepare();
        get(DATA1, MASK1, target, n);
        USB(BULK) |= HAS_BEEN_READ;
    }
    result = n;
    busy = 0;
    sem_post(&event);
}

static void others(void)                                    /* groups B, C and D */
{
    u32 f = USB(FLAG_B) & USB(ON_B) & 0x7F000000 & ~(USB(FLAG_A) & USB(ON_A));      /* the registers of group B also show group A, and there may be something new */
    if (f & busy) { finished(); return; }
    if (f) { USB(ON_B) &= ~f; USB(FLAG_B) = f; }
    f = USB(FLAG_C) & USB(ON_C);
    if (f) { USB(ON_C) &= ~f; USB(FLAG_C) = f; }
    f = USB(FLAG_D) & USB(ON_D);
    if (f & NEW_SETTING) { USB(FLAG_D) = NEW_SETTING; begin_again(); }
    else if (f & NEW_ADDRESS) USB(FLAG_D) = NEW_ADDRESS;
    else if (f & ANSWERED) {                                /* the unit has answered a request itself. The original reads it then, so perhaps it would be in the way */
        bool waits = USB(EP0) & SETUP_WAITS;
        USB(FLAG_D) = ANSWERED;
        if (waits && !(USB(FLAG_A) & SETUP_CAME)) { (void)USB(SETUP); (void)USB(SETUP); }
    }
    else if (f) { USB(ON_D) &= ~f; USB(FLAG_D) = f; }
}

/* One event per call, like the original. An unknown one is switched off, or the interrupt would never end */
static void interrupt(void)
{
    u32 f = USB(FLAG_A) & USB(ON_A);
    if (f & BUS_RESET) bus_reset();
    else if (f & SLEEP) USB(FLAG_A) = f & SLEEP;            /* the computer sleeps or wakes up, perhaps. We have a battery */
    else if (f & CONFIGURED) { USB(FLAG_A) = CONFIGURED; configured = true; begin_again(); }
    else if (f & SETUP_CAME) setup();
    else if (f & SENT0) sent0();
    else if (f & RECEIVED0) received0();
    else if (f & busy) finished();
    else if (f) { USB(ON_A) &= ~f; USB(FLAG_A) = f; }
    else others();
}

/* ---------------------------------------------------------------- conversation, in the thread */

static bool cable_out(void)
{
    static u32 seen;
    if (power_charger()) seen = now_ms();
    return now_ms() - seen > GAP;
}

static bool gone(void) { return stopping || cable_out(); }
static bool over(void) { return gone() || beginnings != ours; }

bool usb_pause(u32 ms)
{
    if (over()) return false;
    sem_wait(&event, MIN(ms, LOOK));
    return !over();
}

void usb_wake(void) { sem_post(&event); }

static void clear_video(void)                               /* or whoever looks next gets the rest of an old picture first */
{
    u32 state = irq_off();
    empty_video();
    empty_dma();
    empty_video();                                          /* until now the DMA has filled it again */
    irq_restore(state);
}

void usb_again(void)
{
    if (device->video) clear_video(); else USB(STALL) |= 0x600;
    begin_again();
}

u32 usb_setting(void) { return configured ? USB(SETTINGS) >> 4 & 15 : 0; }
u32 usb_packet(void) { return slow ? 64 : 512; }

/* ---------------------------------------------------------------- transfers, in the thread */

static bool begin(void)                                     /* interrupts are off. false = nobody wants this transfer any more */
{
    result = E_NOT_THERE;                                   /* it stays like this if it never comes to its end */
    target_bytes = 0;
    return !over();
}

static void expect(u32 flag)                                /* the last step before the start: an old flag is not mistaken for the new one */
{
    if (flag == DMA_RECEIVED) { USB(FLAG_B) = flag; USB(ON_B) |= flag; }
    else { USB(FLAG_A) = flag; USB(ON_A) |= flag; }
    busy = flag;
}

static void drop(void)                                      /* gives up what is running */
{
    u32 state = irq_off();
    if (busy) {
        USB(ON_A) &= ~(SENT | RECEIVED | DMA_SENT | VIDEO_SENT);
        USB(ON_B) &= ~DMA_RECEIVED;
        if (busy != VIDEO_SENT) { prepare(); USB(BULK) |= ALWAYS_ON; USB(BULK) &= ~2; }
        empty_dma();
        busy = 0;
    }
    irq_restore(state);
}

void bulk_move(bool to_computer, void *data, u32 bytes)
{
    u32 state;
    cache_flush();
    if (!to_computer) cache_forget(data, bytes);
    state = irq_off();
    if (begin()) {
        prepare();
        if (to_computer) {
            USB(OWNER) &= ~1;
            USB(BULK) |= ALWAYS_ON;
            USB(BULK) |= SENDING;
            USB(BULK2) |= 1;
            USB(ADDRESS) = (u32)data;
            USB(DMA) |= bytes;
            USB(DMA) &= ~FROM_COMPUTER;
            expect(DMA_SENT);
            USB(DMA) |= DMA_GO;
        } else {
            empty_dma();
            USB(BULK) |= ALWAYS_ON;
            USB(BULK2) |= 1;
            USB(ADDRESS) = (u32)data;
            USB(DMA) |= bytes;
            USB(DMA) |= FROM_COMPUTER;
            expect(DMA_RECEIVED);
            USB(DMA) |= DMA_GO;
            USB(BULK) |= RECEIVING;
            target = data;
            target_bytes = bytes;
        }
    }
    irq_restore(state);
}

void bulk_send(const void *data, u32 bytes)
{
    u32 state = irq_off();
    if (begin()) {
        prepare();
        USB(BULK) |= ALWAYS_ON;
        USB(BULK2) |= 1;
        USB(BULK) |= SENDING;
        put(DATA1, MASK1, data, bytes);
        expect(SENT);
        USB(BULK) |= SEND_IT;
    }
    irq_restore(state);
}

void bulk_listen(void *to)
{
    u32 state = irq_off();
    if (begin()) {
        prepare();
        USB(DMA) = DMA_IDLE;
        USB(BULK2) |= 1;
        USB(BULK) |= ALWAYS_ON;
        target = to;
        expect(RECEIVED);
        USB(BULK) |= RECEIVING;
        if (late) { late = false; reply(0); }               /* now the computer may go on */
    }
    irq_restore(state);
}

int bulk_wait(u32 limit_ms)
{
    u32 start = now_ms(), t;
    while (busy) {
        if (over()) { drop(); return E_NOT_THERE; }
        if ((t = now_ms() - start) >= limit_ms) return E_TIMEOUT;
        sem_wait(&event, MIN(limit_ms - t, LOOK));
    }
    if (target_bytes) cache_forget(target, target_bytes);
    return result;
}

int bulk_take(void)
{
    u32 state = irq_off();
    if (busy == RECEIVED) finished();
    irq_restore(state);
    return bulk_wait(0);
}

void bulk_stall(bool both)
{
    u32 state = irq_off();
    if (begin()) USB(STALL) |= both ? 6 : 2;
    irq_restore(state);
}

static bool wait_for(u32 o, u32 bit, u32 before, u32 limit_ms)                      /* like reg_wait, but the end of the conversation ends it, too */
{
    u32 start = now_ms();
    while ((USB(o) & bit) == before && !over() && now_ms() - start < limit_ms) sleep_ms(1);
    return (USB(o) & bit) != before;
}

/* The unit cuts the picture into packets and writes their headers. If a sign does not come, the computer has stopped fetching packets: then the
 * DMA of the next picture does not get any further, and that is what its limit is for. */
int video_send(const void *jpeg, u32 bytes, u32 limit_ms)
{
    u32 state;
    int r;
    cache_flush();
    if (!wait_for(VIDEO_STATE, 2, 2, FOR_PICTURE_END)) {    /* the end mark of the last picture is still there */
        clear_video();
        wait_for(VIDEO_STATE, 2, 2, 1);
    }
    state = irq_off();
    if (begin() && !(USB(FLAG_D) & NEW_SETTING)) {          /* the computer has just chosen a setting, and the interrupt will end this conversation at once */
        empty_video();
        USB(VIDEO_STATE) = 1;
        USB(OWNER) |= 1;
        USB(ADDRESS) = (u32)jpeg;
        USB(DMA) |= bytes;
        USB(DMA) &= ~FROM_COMPUTER;
        expect(VIDEO_SENT);
        USB(DMA) |= DMA_GO;
    }
    irq_restore(state);
    if ((r = bulk_wait(limit_ms)) == E_TIMEOUT) drop();
    if (!r) {
        wait_for(FLAG_A, VIDEO_EMPTY, 0, FOR_PICTURE_END);
        if (over()) r = E_NOT_THERE; else USB(VIDEO_STATE) = 2;                     /* the end mark */
    }
    if (r < 0) clear_video();
    return r;
}

/* ---------------------------------------------------------------- on and off, in the thread */

static void switch_on(void)
{
    static const u16 tune[] = { 0x013B, 0x0C83, 0x0E79, 0x150C, 0x1600, 0x1805 };                       /* number and value; what they do is unknown */
    bool video = device->video;
    u32 i;
    int speed = always_on_read(HIGH_SPEED_REGISTER);
    only_full = speed >= 0 && !(speed & 8);
    reg_change(TRANSCEIVER, 1 << 8, 0);
    reg_change(TRANSCEIVER, 1 << 15, 0);
    sleep_ms(10);
    USB(LINK) |= UNIT_RESET;
    if (!reg_wait(USB_AT + LINK, UNIT_RESET, UNIT_RESET, 100)) log_line("usb: the reset does not end");
    USB(LINK) |= ALONE;
    if (video) { USB(MODE) |= 4; USB(SET1) |= 1; }
    else {
        empty_video();
        USB(DMA) &= ~DMA_GO;
        USB(DMA) |= DMA_EMPTY;
        reg_wait(USB_AT + DMA, DMA_IS_EMPTY, 0, 10);
        USB(DMA) = DMA_IDLE;
    }
    USB(SET1) |= 4;
    USB(ON_B) = 0;
    USB(SET2) = 1;
    USB(SET1) |= 0x34;
    USB(MODE) |= 1;
    if (only_full) USB(MODE) |= 0x10; else USB(MODE) &= ~0x10;
    USB(EP0) = THROW_AWAY;
    if (video) USB(STALL) |= 0x700; else USB(STALL) = 0x3700;
    USB(COUNT0) = 0;
    USB(BULK) |= ALWAYS_ON;
    USB(START_ONLY) |= 4;
    USB(FLAG_B) = 0xFFFFFFFF;
    USB(ON_B) = ALWAYS_B;
    USB(FLAG_A) = 0xFFFFFFFF;
    USB(ON_A) = 0;
    USB(ON_A) = ALWAYS_A;
    USB(LINK) |= 0xFFFF;
    USB(SET2) |= 1;
    if (video) {
        USB(VIDEO_SETUP) = 0x80030100;
        USB(VIDEO_MODE) = 1;                                /* the unit writes the headers of the packets */
        USB(VIDEO_HEAD) = 12;
        USB(VIDEO_TIME) = 3;
        USB(VIDEO_SETUP_2) = 4;
    } else {
        USB(VIDEO_FIFO) &= ~1;
        USB(VIDEO_MODE) &= ~1;
        USB(OWNER) &= ~1;
    }
    USB(FLAG_D) = 0xFFFFFFFF;
    USB(ON_D) = 0;
    USB(ON_D) |= video ? 0x300 : ALWAYS_D;
    if (!video) { USB(BULK) = 0; USB(BULK2) = 0; }
    USB(SET1) &= ~1;
    if (video) USB(MODE) &= ~4;
    USB(LINK) &= ~ALONE;                                    /* now the computer sees us */
    since = now_ms();
    on = true;
    for (i = 0; i < COUNT(tune); i++) {
        USB(TUNE_DATA) = tune[i];
        USB(TUNE) = 7;
        reg_wait(USB_AT + TUNE, 1, 1, 10);
    }
    irq_set(IRQ_USB, interrupt);
    irq_enable(IRQ_USB);
}

static void switch_off(void)
{
    irq_disable(IRQ_USB);
    drop();
    configured = late = on = false;
    USB(LINK) |= ALONE;
    reg_change(TRANSCEIVER, 0, 1 << 8);
    reg_change(TRANSCEIVER, 0, 1 << 15);
    since = now_ms();
}

static bool talk(void)                                      /* one conversation; false = nobody wants one */
{
    u32 state = irq_off();
    bool wanted = configured, reset = fresh;
    if (wanted) { ours = beginnings; fresh = false; }
    irq_restore(state);
    if (!wanted || !device->work) return false;
    device->work(reset);
    return true;
}

static void run(void *none)
{
    u32 in = now_ms();                                      /* since then the cable is in */
    (void)none;
    while (!stopping) {
        if (!power_charger()) in = now_ms();
        if (now_ms() - in < SETTLE || now_ms() - since <= REST) { sem_wait(&event, LOOK); continue; }
        switch_on();
        while (!gone()) if (!talk()) sem_wait(&event, LOOK);
        switch_off();
        in = now_ms();
    }
    sem_post(&ended);
}

/* ---------------------------------------------------------------- for everybody */

bool usb_started(void) { return device; }

int usb_begin(const struct usb_device *d, void *memory)
{
    sem_init(&event, 0);
    sem_init(&asked, 0);
    sem_init(&ended, 0);
    stopping = false;
    lent = memory;
    device = d;
    if (thread_start("usb", run, 0, PRIO_USB, 3072)) return 0;
    device = 0;
    mem_free(memory);
    return E_NO_MEMORY;
}

void usb_stop(void)
{
    if (!device) return;
    stopping = true;
    sem_post(&event);
    sem_wait(&ended, FOREVER);
    device = 0;
    mem_free(lent);
}

bool usb_computer(void)
{
    static const struct usb_device nobody;                  /* has nothing to say, it only listens */
    bool yes = false;
    if (device || usb_begin(&nobody, 0) < 0) return false;
    while (power_charger() && !(yes = sem_wait(&asked, LOOK)) && !(on && now_ms() - since > FOR_COMPUTER)) { }
    usb_stop();
    return yes;
}

void usb_get_info(struct usb_info *i)
{
    const struct usb_device *d = device;
    memset(i, 0, sizeof *i);
    if (!d || !d->info) return;
    d->info(i);
    if (configured) i->high_speed = usb_packet() == 512;
    else i->state = USB_ALONE;
}
