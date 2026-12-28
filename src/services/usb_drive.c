/* VeedPack: the camera as a drive: USB mass storage, "bulk only", with the commands of SCSI
 *
 * The computer sends an order of 31 bytes: a command, and how many bytes it expects to go in which direction. Then the data go, then the
 * camera reports with 13 bytes whether it was good and how many of the expected bytes were missing.
 *
 * The command says, too, how many data there are. When the two do not agree (the standard counts thirteen cases):
 *
 *   more than expected or in the other direction   nothing is done, "phase error"
 *   less than expected                             the rest is filled up: zeros for the computer, and what comes from it is thrown away.
 *                                                  A stall would be shorter, but the unit may contain a packet already, and later that
 *                                                  one would be taken for an order. Only if there is nothing at all for the computer, it gets a stall
 *
 * There are two buffers: one is on the cable while the other one is at the card. Windows never wants more than 64 KB at once, so there would not
 * be anything to do at the same time. Therefore, as long as the computer reads one piece after the other, the next one is read in advance: at
 * first a small one, because perhaps nobody wants it, then larger and larger ones. */
#include "../drivers/usb_unit.h"

#define BLOCK 512
#define PIECE 128                                           /* blocks in each buffer */
enum { SECOND = 1000,                                       /* ms */
       IDLE = 500,                                          /* then everything is written that the disk still has in memory */
       ON_ITS_WAY = 100 };                                  /* data that belong to an order do not need so long */

static struct { u32 signature, tag, length; u8 flags, drive, size, command[16]; } order;
#define ORDER_BYTES 31
#define ORDER_SIGNATURE 0x43425355
#define REPORT_BYTES 13
#define REPORT_SIGNATURE 0x53425355
enum { GOOD = 0, REFUSED = -1, PHASE_ERROR = -2, OVER = -3 };                       /* results. OVER: nobody listens any more; the others go to the computer */

enum { NO_MEDIUM = 0x023A00, NOT_READABLE = 0x031100, NOT_WRITTEN = 0x030C00, NO_COMMAND = 0x052000, OUTSIDE = 0x052100,                 /* why something was refused: */
       WRONG_FIELD = 0x052400, CHANGED = 0x062800, PROTECTED = 0x072700 };          /* key, code, more about it */

static const struct disk *disk;
static bool read_only;
static u8 *buffer[2], *packet;                              /* packet: room for one, orders and short answers */
static u32 full, have, have_at;                             /* buffer[full] contains so many blocks of the disk, from there on */
static u32 expected, row;                                   /* the computer goes on here if it reads one piece after the other. It has read so many blocks like this */
static u32 why;                                             /* for REQUEST SENSE */
static u32 left, missing;                                   /* bytes that are expected: have not gone yet; were of no use so far */
static bool present;                                        /* the medium, at the last look */
static u32 looked;                                          /* ms */
static enum { CLEAN, DIRTY, STUCK } memory;                 /* of the disk. STUCK: it could not be written, only an order tries it again */
static volatile bool ejected, working;                      /* for info() */
static volatile u32 worked, blocks_read, blocks_written;

/* ---------------------------------------------------------------- medium */

static int refuse(u32 reason)
{
    why = reason;
    return REFUSED;
}

static int trouble(int r, u32 reason)                       /* the disk has reported an error */
{
    have = 0;
    if (r != E_NOT_THERE) return refuse(reason);
    present = false;
    return refuse(NO_MEDIUM);
}

static int flush(void)
{
    int r;
    if (memory == CLEAN) return GOOD;
    r = disk->flush();
    memory = r < 0 ? STUCK : CLEAN;
    return r < 0 ? trouble(r, NOT_WRITTEN) : GOOD;
}

static int ready(u32 trust_ms)                              /* a medium is in the drive. The last look counts for so long */
{
    int r;
    if (ejected) return refuse(NO_MEDIUM);
    if (present && now_ms() - looked <= trust_ms) return GOOD;
    r = disk->sectors ? disk->read(0, packet, 1) : E_NOT_THERE;
    looked = now_ms();
    if (r == E_NOT_THERE) return trouble(r, NO_MEDIUM);
    if (present) return GOOD;
    present = true;
    return refuse(CHANGED);                                 /* the computer has to hear it once, or it goes on with what it knows about the last one */
}

static int reachable(u32 at, u32 count)
{
    int r = ready(FOREVER);
    return r < 0 ? r : at > disk->sectors || count > disk->sectors - at ? refuse(OUTSIDE) : GOOD;
}

/* ---------------------------------------------------------------- many data */

static bool agreed(bool to_computer, u32 count)
{
    return !count || (count <= order.length / BLOCK && to_computer == order.flags >> 7);
}

static void passed(u32 count, volatile u32 *sum)
{
    missing -= count * BLOCK;
    *sum += count;
    looked = worked = now_ms();
}

static int fetch(u32 at, u32 count)                         /* into the buffer that is not on the cable */
{
    int r = disk->read(at, buffer[full ^= 1], count);
    have_at = at;
    have = r < 0 ? 0 : count;
    return r;
}

static int read(u32 at, u32 count)
{
    u32 n, next;
    int r = 0;
    row = at == expected ? row + count : 0;
    expected = at + count;
    for (; count; left -= n * BLOCK, passed(n, &blocks_read)) {
        if (r >= 0 && at - have_at >= have) r = fetch(at, MIN(count, PIECE));
        if (r < 0) return trouble(r, NOT_READABLE);
        n = MIN(count, have_at + have - at);
        bulk_move(true, buffer[full] + (at - have_at) * BLOCK, n * BLOCK);
        at += n;
        count -= n;
        next = count ? count : MIN(row, disk->sectors - at);
        if (next && at == have_at + have) r = fetch(at, MIN(next, PIECE));          /* if it goes wrong in advance, nobody has asked for it yet */
        if (bulk_wait(FOREVER) < 0) return OVER;
    }
    return GOOD;
}

static int write(u32 at, u32 count)
{
    u32 n = MIN(count, PIECE), next, b = 0;
    int r;
    if (!count) return GOOD;
    have = 0;
    bulk_move(false, buffer[0], n * BLOCK);
    for (;; at += n, n = next, b ^= 1) {
        if (bulk_wait(FOREVER) < 0) return OVER;
        left -= n * BLOCK;
        count -= n;
        next = MIN(count, PIECE);
        if (next) bulk_move(false, buffer[b ^ 1], next * BLOCK);
        r = disk->write(at, buffer[b], n);
        memory = DIRTY;
        if (r < 0) break;
        passed(n, &blocks_written);
        if (!next) return GOOD;
    }
    if (next && bulk_wait(FOREVER) < 0) return OVER;
    left -= next * BLOCK;
    return trouble(r, NOT_WRITTEN);
}

static int verify(u32 at, u32 count)                        /* only whether the medium can be read */
{
    u32 n;
    int r;
    have = 0;
    for (; count; at += n, count -= n) {
        n = MIN(count, PIECE);
        if (!usb_pause(0)) return OVER;
        if ((r = disk->read(at, buffer[0], n)) < 0) return trouble(r, NOT_READABLE);
    }
    return GOOD;
}

/* ---------------------------------------------------------------- short answers */

static u32 number(const u8 *p, u32 bytes)                   /* the highest byte comes first */
{
    u32 n = 0;
    while (bytes--) n = n << 8 | *p++;
    return n;
}

static void put(u8 *p, u32 n)
{
    u32 i;
    for (i = 0; i < 4; i++) p[i] = n >> (24 - 8 * i);
}

static int answer(const u8 *c, u8 *to)                      /* all commands without many data. Returns the length of the answer */
{
    u32 room = c[4], n = 0, head;
    int r;
    memset(to, 0, 64);
    switch (c[0]) {
    case 0x00: return ready(SECOND);                        /* TEST UNIT READY: asked again and again, so somebody who changes the medium is noticed */
    case 0x03:                                              /* REQUEST SENSE */
        to[0] = 0x70; to[2] = why >> 16; to[7] = 10; to[12] = why >> 8; to[13] = why;
        why = 0;
        n = 18;
        break;
    case 0x12:                                              /* INQUIRY */
        room = number(c + 3, 2);
        if (!(c[1] & 1) && !c[2]) { memcpy(to, "\x00\x80\x02\x02\x1F\0\0\0" USB_MAKER "Drive           " VERSION, 36); n = 36; }          /* a medium that can be changed; SCSI-2 */
        else if (c[1] & 1 && c[2] == 0x00) { memcpy(to, "\0\0\0\x02\x00\x80", 6); n = 6; }                                                /* list of the pages */
        else if (c[1] & 1 && c[2] == 0x80) { usb_serial((char *)to + 4); to[1] = 0x80; to[3] = 12; n = 16; }
        else return refuse(WRONG_FIELD);
        break;
    case 0x1A: case 0x5A:                                   /* MODE SENSE (6), (10) */
        if ((c[2] & 63) != 8 && (c[2] & 63) != 63) return refuse(WRONG_FIELD);
        head = c[0] == 0x1A ? 4 : 8;
        n = head + 20;
        if (head == 4) to[0] = n - 1; else { to[1] = n - 2; room = number(c + 7, 2); }
        to[head == 4 ? 2 : 3] = read_only ? 0x80 : 0;
        to[head] = 8; to[head + 1] = 18;                    /* the page about caches: there is one for writing, so the computer sends SYNCHRONIZE CACHE */
        to[head + 2] = c[2] >> 6 == 1 ? 0 : 4;              /* 1: which bits can be changed? None */
        break;
    case 0x1B:                                              /* START STOP UNIT */
        if (!(c[4] & 1) && (r = flush()) < 0) return r;
        if (!(c[4] & 2)) break;
        ejected = !(c[4] & 1);
        if (ejected) present = false;
        break;
    case 0x1E: break;                                       /* PREVENT ALLOW: nobody can prevent anything here */
    case 0x23:                                              /* READ FORMAT CAPACITIES */
        if ((r = ready(FOREVER)) < 0) return r;
        to[3] = 8;
        put(to + 4, disk->sectors);
        put(to + 8, 2 << 24 | BLOCK);                       /* 2 = formatted */
        room = number(c + 7, 2);
        n = 12;
        break;
    case 0x25:                                              /* READ CAPACITY */
        if ((r = ready(FOREVER)) < 0) return r;
        put(to, disk->sectors - 1);
        put(to + 4, BLOCK);
        room = n = 8;
        break;
    case 0x35: return flush();                              /* SYNCHRONIZE CACHE */
    default: return refuse(NO_COMMAND);
    }
    return MIN(n, room);
}

/* ---------------------------------------------------------------- orders */

static int execute(void)
{
    const u8 *c = order.command;
    u32 at = number(c + 2, 4), count = c[0] >> 5 == 5 ? number(c + 6, 4) : number(c + 7, 2);
    int r;
    if (c[0] != 0x03) why = 0;
    switch (c[0]) {
    case 0x28: case 0xA8:                                   /* READ (10), (12) */
        if ((r = reachable(at, count)) < 0) return r;
        return agreed(true, count) ? read(at, count) : PHASE_ERROR;
    case 0x2A: case 0xAA:                                   /* WRITE (10), (12) */
        if ((r = reachable(at, count)) < 0) return r;
        if (read_only) return refuse(PROTECTED);
        return agreed(false, count) ? write(at, count) : PHASE_ERROR;
    case 0x2F:                                              /* VERIFY */
        if (c[1] & 6) return refuse(WRONG_FIELD);           /* comparing with data from the computer */
        return (r = reachable(at, count)) < 0 ? r : verify(at, count);
    }
    if ((r = answer(c, packet)) <= 0) return r;
    if ((u32)r > order.length || !(order.flags & 0x80)) return PHASE_ERROR;
    bulk_send(packet, r);                                   /* a short packet ends the data */
    if (bulk_wait(FOREVER) < 0) return OVER;
    missing -= r;
    left = r % usb_packet() ? 0 : left - r;
    return GOOD;
}

static bool settle(void)                                    /* the data that are expected and that the command does not have; false = over */
{
    bool in = order.flags & 0x80;
    u32 n;
    int r;
    if (!left) return true;
    if (in && left == order.length) { bulk_stall(false); left = 0; return true; }
    have = 0;
    if (in) memset(buffer[0], 0, MIN(left, PIECE * BLOCK));
    for (; left; left -= n) {
        n = left < BLOCK ? MIN(left, usb_packet()) : MIN(left & -BLOCK, PIECE * BLOCK);
        if (left >= BLOCK) bulk_move(in, buffer[0], n);
        else if (in) bulk_send(buffer[0], n);
        else bulk_listen(buffer[0]);
        r = bulk_wait(left >= BLOCK || in ? FOREVER : ON_ITS_WAY);
        if (r == E_TIMEOUT) r = bulk_take();
        if (r < 0) return false;
        if (left < BLOCK && !in && (u32)r < usb_packet()) n = left;                 /* the computer has ended it itself */
    }
    return true;
}

static bool report(int r)
{
    struct { u32 signature, tag, missing; u8 status; } s = { REPORT_SIGNATURE, order.tag, missing, -r };
    bulk_send(&s, REPORT_BYTES);                            /* after a stall it waits until the computer has ended that */
    return bulk_wait(FOREVER) >= 0;
}

static void work(bool reset)
{
    u32 old = left && !(order.flags & 0x80) ? 2 : 0;        /* the last conversation has ended in the middle of data from the computer: so many packets may still be in the unit */
    int n;
    if (reset) ejected = false;
    for (;;) {
        bulk_listen(packet);
        while ((n = bulk_wait(memory == DIRTY ? IDLE : FOREVER)) == E_TIMEOUT) flush();
        if (n < 0) break;
        if (old && (u32)n == usb_packet()) { old--; continue; }
        old = 0;
        memcpy(&order, packet, ORDER_BYTES);
        if (n != ORDER_BYTES || order.signature != ORDER_SIGNATURE || order.drive & 15 || !(order.size & 31) || (order.size & 31) > 16) {
            do bulk_stall(true); while (usb_pause(10));     /* as the standard wants it: until the computer asks for a new beginning */
            break;
        }
        left = missing = order.length;
        working = order.length >= BLOCK;
        n = execute();
        working = false;
        if (n == OVER || !settle() || !report(n)) break;
    }
    flush();
}

static int request(const struct usb_request *r, u8 *data)
{
    if (r->type == 0xA1 && r->number == 0xFE && !r->value && r->length == 1) { *data = 0; return 1; }           /* number of the last drive */
    if (r->type == 0x21 && r->number == 0xFF && !r->value && !r->length) { usb_again(); return USB_LATER; }     /* new beginning */
    return USB_REFUSED;
}

static void info(struct usb_info *i)
{
    i->state = ejected ? USB_EJECTED : working || now_ms() - worked < SECOND ? USB_AT_WORK : USB_THERE;
    i->read_kb = blocks_read / 2;
    i->written_kb = blocks_written / 2;
}

int usb_drive_start(const struct disk *d, bool protect)
{
    static const u8 configuration[] = {
        9, 2, 32, 0, 1, 1, 0, 0xC0, 50,                     /* one interface; a supply of its own, 100 mA for the battery */
        9, 4, 0, 0, 2, 8, 6, 0x50, 0,                       /* mass storage, SCSI, bulk only */
        7, 5, 0x81, 2, 0, 2, 0,                             /* to the computer, 512 bytes */
        7, 5, 0x02, 2, 0, 2, 0,                             /* from the computer */
    };
    static const struct usb_device drive = { USB_DRIVE, 0, 0, 0, false, USB_MAKER " Drive", configuration, request, work, info };
    u8 *m;
    if (usb_started()) return E_BUSY;
    if (!(m = mem_alloc((2 * PIECE + 1) * BLOCK))) return E_NO_MEMORY;
    buffer[0] = m;
    buffer[1] = m + PIECE * BLOCK;
    packet = m + 2 * PIECE * BLOCK;
    disk = d;
    read_only = protect;
    present = true;
    ejected = working = false;
    memory = CLEAN;
    why = blocks_read = blocks_written = left = have = 0;
    expected = FOREVER;                                     /* nowhere */
    looked = worked = now_ms() - 2 * SECOND;
    return usb_begin(&drive, m);
}
