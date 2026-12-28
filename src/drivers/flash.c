/* VeedPack: the flash chip that contains the firmware. Registers and commands: docs/hardware/flash.md
 *
 * Normally the controller shows the chip as memory, that is the "window". It is not there while a command is sent and while the chip
 * erases or writes. So all work is cut into steps with one such command each. After every step the window is back and others get
 * their turn. */
#include "drv.h"

#define PAGE 256                                            /* the chip writes at most so much at once */
#define LARGE 0x10000                                       /* the larger unit for erasing */
#define LINE 32                                             /* the controller fetches so many bytes at once */
#define PIECE 0x8000                                        /* after so much reading others get their turn */
#define WORTH_IT 512                                        /* from here on DMA is better than the processor */

/* ---- registers ---- */
#define FLASH_AT 0xC0010000
#define FLASH(o) REG(FLASH_AT + (o))
enum { CONTROL = 0x00, COMMAND = 0x04, KIND = 0x08, PLACE = 0x0C, PLACE_HIGH = 0x10, ANSWER = 0x18, SEND = 0x1C, RECEIVE = 0x20, TIMING = 0x24, PORT = 0x2C, DATA = 0x30 };
enum { READY = 1 << 0, SINGLE = 1 << 8, FROM_RAM = 1 << 10, FETCHED = 1 << 13, EMPTY = 1 << 14, SENT = 1 << 15 };       /* CONTROL; neither SINGLE nor FROM_RAM = window */
enum { ALONE = 1 << 9 };                                    /* COMMAND: nothing follows */
enum { NO_PLACE = 1 << 12, NO_DATA = 1 << 13, NO_MODE = 1 << 14 };                  /* KIND */
#define DIVIDER 0xD000005C                                  /* bits 13:9 = n: clock of the chip = 2 x SYSCLK / (n + 1) */

#define WINDOW 0xB0000000                                   /* for the processor, past the cache */
#define WINDOW_DMA 0x30000000                               /* the cache does not exist for DMA */

/* ---- commands of the chip ---- */
enum { WRITE_PAGE = 0x02, READ = 0x03, STATUS = 0x05, ALLOW = 0x06, ERASE = 0x20, ID = 0x9F, ERASE_LARGE = 0xD8 };
enum { BUSY = 1 << 0, PROTECTED = 0x1F << 2 };              /* STATUS */
#define KNOWN_ID 0x176085                                   /* PUYA P25D64SH */

/* ---- time limits, ms ---- */
enum { FOR_CONTROLLER = 100, FOR_PAGE = 20, FOR_BLOCK = 1000, FOR_LARGE = 3000 };

static struct mutex lock;
static volatile bool usable;                                /* the window shows the chip */
static bool known;                                          /* only a chip that we know is changed */
static u8 ALIGN(LINE) page[PAGE], buffer[FLASH_BLOCK];

/* ---------------------------------------------------------------- one command */

static int controller(u32 bits, bool set) { return reg_wait(FLASH_AT + CONTROL, bits, set ? 0 : bits, FOR_CONTROLLER) ? 0 : E_TIMEOUT; }

static void window(void)                                    /* the state that the boot ROM leaves behind */
{
    controller(READY, true);
    FLASH(CONTROL) = FETCHED | READY;
    FLASH(KIND) = NO_MODE;
    FLASH(SEND) = 0;
    FLASH(RECEIVE) = LINE;
    FLASH(PORT) = 1;
    FLASH(COMMAND) = READ;
}

static int start(u32 command, u32 kind, u32 control, u32 at, u32 send, u32 receive)
{
    int r = controller(READY, true);
    if (r) return r;
    FLASH(CONTROL) |= SENT;                                 /* clears this flag */
    FLASH(PLACE) = at & 0xFFFF;
    FLASH(PLACE_HIGH) = at >> 16;
    if (send) FLASH(DATA) = (u32)page;
    FLASH(PORT) = 1;
    FLASH(SEND) = send;
    FLASH(RECEIVE) = receive;
    FLASH(KIND) = NO_MODE | kind;
    FLASH(CONTROL) = control;
    FLASH(COMMAND) = command;                               /* now it starts */
    return 0;
}

static int ask(u32 command, u32 *answer)                    /* the first four bytes that the chip answers */
{
    int r = start(command, NO_PLACE, SINGLE, 0, 0, 4);
    if (!r) r = controller(READY, true);
    if (!r) r = controller(EMPTY, false);
    if (r) return r;
    FLASH(ANSWER) = 0;
    *answer = FLASH(ANSWER);
    return 0;
}

static int send_page(u32 at)
{
    int r;
    cache_flush();
    r = start(WRITE_PAGE, 0, FROM_RAM, at, PAGE, 0);
    if (r) return r;
    sleep_ms(1);                                            /* sending takes 0.1 ms, and then the chip is busy for longer than that */
    return controller(FETCHED, true);
}

/* ---------------------------------------------------------------- one step */

static int chip_ready(u32 limit_ms, u32 *status)            /* E_BUSY = it is still at work after this time */
{
    u32 begin = now_ms(), t;
    int r;
    for (;;) {
        t = now_ms() - begin;
        if ((r = ask(STATUS, status))) return r;
        if (!(*status & BUSY)) return 0;
        if (t > limit_ms) return E_BUSY;
        sleep_ms(1);
    }
}

static int step(u32 command, u32 at, u32 limit_ms)
{
    u32 status = 0;
    int r, end;
    if (!known) return E_HARDWARE;
    usable = false;
    r = chip_ready(FOR_PAGE, &status);
    if (!r && status & PROTECTED) r = E_HARDWARE;
    if (!r) r = start(ALLOW | ALONE, 0, SINGLE, 0, 0, 0);
    if (!r) r = command == WRITE_PAGE ? send_page(at) : start(command, NO_DATA, SINGLE, at, 0, 0);
    end = chip_ready(r ? 0 : limit_ms, &status);
    window();
    usable = !end;
    if (!r) r = end;
    if (r) log_line("flash: command %x at %x: error %d, status %x", command, at, r, status);
    return r;
}

static int look(void)                                       /* the window. After a step that has failed the chip may still be at work */
{
    u32 status;
    int r;
    if (usable) return 0;
    r = chip_ready(0, &status);
    window();
    usable = !r;
    return r;
}

/* ---------------------------------------------------------------- reading */

static int inside(u32 at, u32 bytes) { return at <= FLASH_SIZE && bytes <= FLASH_SIZE - at ? 0 : E_BAD_DATA; }

static void copy_lines(void *to, u32 at, u32 bytes)         /* everything is a multiple of LINE */
{
    static bool no_dma;
    if (bytes >= WORTH_IT && !no_dma) {
        if (!dma_copy(to, (const void *)(WINDOW_DMA + at), bytes)) return;
        log_line("flash: reading with DMA does not work");
        no_dma = true;
    }
    memcpy(to, (const void *)(WINDOW + at), bytes);
    if (bytes >= WORTH_IT) sleep_ms(1);                     /* this has kept the processor busy, now the others */
}

int flash_read(u32 at, void *to, u32 bytes)
{
    u8 *out = to;
    u32 skip, n;
    int r = inside(at, bytes);
    for (; bytes && !r; at += n, out += n, bytes -= n) {
        skip = at % LINE;
        n = MIN(bytes, sizeof buffer - skip);
        mutex_lock(&lock);
        r = look();
        if (!r && !skip && !((u32)out % LINE) && bytes >= LINE) {
            n = MIN(bytes, PIECE) & ~(LINE - 1);
            copy_lines(out, at, n);
        } else if (!r) {
            copy_lines(buffer, at - skip, (skip + n + LINE - 1) & ~(LINE - 1));
            memcpy(out, buffer + skip, n);
        }
        mutex_unlock(&lock);
    }
    return r;
}

int flash_peek(u32 at, void *to, u32 bytes)
{
    int r = inside(at, bytes);
    if (r) return r;
    if (!usable) return E_BUSY;
    memcpy(to, (const void *)(WINDOW + at), bytes);
    return 0;
}

/* ---------------------------------------------------------------- changing */

int flash_init(void)
{
    u32 id = 0, status;
    int r;
    mutex_lock(&lock);
    controller(READY, true);
    FLASH(TIMING) = 0x700;
    window();                                               /* a known state, whatever was there before */
    reg_change(DIVIDER, 31 << 9, 11 << 9);
    r = chip_ready(FOR_LARGE, &status);                     /* when the chip erases, a restart of the camera does not stop it */
    if (!r) r = ask(ID, &id);
    window();
    usable = true;                                          /* even if nothing has answered: the boot ROM has just read this program there */
    known = (id & 0xFFFFFF) == KNOWN_ID;
    mutex_unlock(&lock);
    if (!known) log_line("flash: unknown chip, id %x, error %d", id, r);
    return known ? 0 : E_HARDWARE;
}

int flash_erase(u32 at, u32 bytes)
{
    u32 n;
    int r = (at | bytes) % FLASH_BLOCK ? E_BAD_DATA : inside(at, bytes);
    for (; bytes && !r; at += n, bytes -= n) {
        bool large = !(at % LARGE) && bytes >= LARGE;
        n = large ? LARGE : FLASH_BLOCK;
        mutex_lock(&lock);
        r = step(large ? ERASE_LARGE : ERASE, at, large ? FOR_LARGE : FOR_BLOCK);
        mutex_unlock(&lock);
    }
    return r;
}

static int write_page(u32 at, const void *from, u32 bytes)  /* or a part of it */
{
    u32 skip = at % PAGE, i, all = 0xFFFFFFFF;
    int r;
    memset(page, 0xFF, PAGE);
    memcpy(page + skip, from, bytes);
    for (i = 0; i < PAGE; i += 4) all &= *(u32 *)(page + i);
    r = all == 0xFFFFFFFF ? look() : step(WRITE_PAGE, at - skip, FOR_PAGE);         /* nothing to do for a page that stays empty */
    if (r) return r;
    copy_lines(buffer, at - skip, PAGE);
    return memcmp(buffer + skip, page + skip, bytes) ? E_BAD_DATA : 0;
}

int flash_write(u32 at, const void *from, u32 bytes)
{
    const u8 *in = from;
    u32 n;
    int r = inside(at, bytes);
    for (; bytes && !r; at += n, in += n, bytes -= n) {
        n = MIN(bytes, PAGE - at % PAGE);
        mutex_lock(&lock);
        r = write_page(at, in, n);
        mutex_unlock(&lock);
    }
    return r;
}
