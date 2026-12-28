/* VeedPack: the memory card. Controller, commands and their order: docs/hardware/card.md. The rest is the usual protocol of SD cards.
 *
 * Nothing tells us that a card is put in or pulled out: card_present() asks it from time to time. And because it can be gone at any
 * moment, every wait has a time limit, and after every error the controller and the card are brought back into order. */
#include "drv.h"

/* ---- registers ---- */
#define CARD_AT 0xC0260000
#define CARD(o) REG(CARD_AT + (o))
enum { SEND = 0x00, RECEIVE = 0x04, COMMAND = 0x08, ARGUMENT = 0x0C, ANSWER = 0x10, STATUS = 0x14, CONTROL = 0x18, INTERRUPTS = 0x1C, LIMIT = 0x24, LIMIT_TIME = 0x28 };
enum { STOP = 1 << 6, START = 1 << 7, WITH_DATA = 1 << 8, CLOCKS = 1 << 11 };       /* COMMAND */
enum { WORKING = 1 << 0, CARD_BUSY = 1 << 1, FINISHED = 1 << 2, ANSWERED = 1 << 6, WORD_IN = 1 << 7, WORD_OUT = 1 << 8, BAD_DATA = 1 << 10, FAILED = 1 << 4 | 1 << 5 | 1 << 9 };    /* STATUS */
enum { ALWAYS = 1 << 9, ON = 1 << 11 };                     /* CONTROL. Bits 7:0 = divider, from bit 16 on the length of a block */
enum { START_SPEED = 179, NORMAL_SPEED = 2, HIGH_SPEED = 1 };                       /* divider n: 72 MHz / (n + 1) = 400 kHz, 24 MHz, 36 MHz */

#define PIN_USE 0xC0000108                                  /* bits 24:23 = 2: these pins belong to the controller */
#define PIN_STRENGTH 0xC0000070
enum { PIN_COMMAND = 0x3A, PIN_CLOCK = 0x3B, PIN_DATA = 0x3D };

/* ---- commands: number, kind of the answer, direction of the data, as COMMAND wants it ---- */
enum {
    CMD0 = 0x0000,                                          /* everything from the beginning */
    CMD2 = 0x2002, CMD3 = 0x6003,                           /* name of the card (CID); address for the next commands */
    CMD6 = 0x1106,                                          /* high speed */
    CMD7 = 0x7007, CMD7_NOBODY = 0x0007,                    /* select this card, none */
    CMD8 = 0x1008,                                          /* only newer cards answer */
    CMD9 = 0x2009,                                          /* size and speed (CSD) */
    CMD12 = 0x100C, CMD13 = 0x100D,                         /* end of several blocks; state of the card */
    CMD16 = 0x1010,                                         /* length of a block */
    CMD17 = 0x1111, CMD18 = 0x1512,                         /* read one block, several */
    CMD24 = 0x1318, CMD25 = 0x1719,                         /* write one block, several */
    CMD55 = 0x1037, ACMD41 = 0x3029, ACMD51 = 0x1133,       /* CMD55 goes before every ACMD. Get ready; abilities (SCR) */
};
#define CARD_ERRORS 0xE4380000                              /* in the answers of the card: wrong place, write protected, broken inside */

/* ---- time limits, ms ---- */
enum { FOR_ANSWER = 3, FOR_STOP = 10, FOR_START = 1000, FOR_READING = 300, FOR_WRITING = 1000, FOR_BUSY = 2500 };

#define BLOCK 512
#define LARGEST 128                                         /* blocks in one DMA transfer */

static struct mutex lock;
static u8 ALIGN(32) buffer[8 * BLOCK];                      /* for places in the RAM that are not aligned well enough for DMA */
static u32 divider, address, sectors, name[4];
static bool by_bytes;                                       /* old cards count places in bytes and not in blocks */
static bool present;                                        /* the last answer of card_present() */
static bool ready;                                          /* the card has been started and has answered so far */
static bool lost;                                           /* it has gone and card_present() has not told it yet */

/* ---------------------------------------------------------------- controller */

static int wait(u32 bits, u32 before, u32 limit_ms)         /* like reg_wait, but an error ends it, too */
{
    bool came = reg_wait(CARD_AT + STATUS, bits | FAILED, before, limit_ms);
    return CARD(STATUS) & FAILED ? E_HARDWARE : came ? 0 : E_TIMEOUT;
}

static int free_now(void) { return reg_wait(CARD_AT + STATUS, WORKING, WORKING, FOR_ANSWER) ? 0 : E_TIMEOUT; }

static void stop(void)                                      /* whatever the controller is waiting for */
{
    CARD(COMMAND) = STOP;
    reg_wait(CARD_AT + COMMAND, STOP, STOP, FOR_STOP);
}

static int set_length(u32 bytes)                            /* of a block; and the speed */
{
    int r = free_now();
    if (!r) CARD(CONTROL) = bytes << 16 | ON | ALWAYS | divider;
    return r;
}

static void controller_on(void)
{
    dma_stop(DMA_FOR_CARD);                                 /* a program before this one may have been interrupted: it would take the first words */
    pin_setup(PIN_CLOCK, PIN_IN);
    pin_setup(PIN_COMMAND, PIN_IN_UP);
    pin_setup(PIN_DATA, PIN_IN_UP);
    reg_change(PIN_STRENGTH, 1 << 10 | 1 << 11 | 1 << 13, 0);
    reg_change(PIN_USE, 3 << 23, 2 << 23);
    CARD(STATUS) = 0xFFFF;
    if (CARD(STATUS) & WORKING && CARD(CONTROL) & ON) stop();
    divider = START_SPEED;
    CARD(INTERRUPTS) = 0;
    CARD(CONTROL) = BLOCK << 16 | ALWAYS | divider;
    CARD(ARGUMENT) = 0;
    CARD(COMMAND) = 0;
    CARD(STATUS) = 0xFFFF;
    CARD(LIMIT) = 3;                                        /* 100 ms, but nobody knows what it is good for */
    CARD(LIMIT_TIME) = 219;
    CARD(CONTROL) |= ON;
}

/* The answer has one word, that of CMD2 and CMD9 four. Commands with data are different: their answer is left where it is, and the data
 * have to be fetched or sent afterwards. */
static int send(u32 command, u32 argument, u32 *answer)
{
    u32 kind = command >> 12 & 7, words = kind == 2 ? 4 : kind != 0, i, word;
    int r = free_now();
    if (!r) {
        CARD(STATUS) = 0xFFFF;                              /* clears the errors of the last command */
        CARD(ARGUMENT) = argument;
        CARD(COMMAND) = command | START;
        if (command & WITH_DATA) r = wait(FINISHED | WORKING, WORKING, FOR_READING);
        else for (i = 0; i < words && !(r = wait(ANSWERED, 0, FOR_ANSWER)); i++) {
            word = CARD(ANSWER);
            if (answer) answer[i] = word;
        }
    }
    if (!r && CARD(STATUS) & FAILED) r = E_HARDWARE;
    if (r && CARD(STATUS) & WORKING) stop();                /* without a card it may wait for the answer for ever */
    return r;
}

static int clocks(void)                                     /* 74 clocks without a command */
{
    int r = free_now();
    if (r) return r;
    CARD(STATUS) = 0xFFFF;
    CARD(COMMAND) = CLOCKS;
    return wait(FINISHED | WORKING, WORKING, FOR_ANSWER);
}

static int not_busy(u32 limit_ms)                           /* after writing the card needs time for itself. It shows that only while the clock runs */
{
    u32 start = now_us(), t;
    do {
        t = now_us() - start;
        if (!clocks() && !(CARD(STATUS) & CARD_BUSY)) return 0;
        if (t > 50) sleep_ms(1);
    } while (t <= limit_ms * 1000);
    return E_TIMEOUT;
}

static int settle(u32 errors)                               /* until the card waits for orders again. It must not have any of these errors to report */
{
    u32 word, state, begin = now_ms();
    int r;
    for (;;) {
        r = not_busy(FOR_BUSY);
        if (!r) r = send(CMD13, address, &word);
        if (r) return r;
        state = word >> 9 & 15;
        if (state == 4 && !(word & errors)) return 0;
        if (state != 7 || word & errors || now_ms() - begin > FOR_BUSY) return E_HARDWARE;
        sleep_ms(1);                                        /* 7 = it is still writing, even if nobody has seen it on the data line */
    }
}

/* ---------------------------------------------------------------- start of a card */

static int receive(u32 command, u32 argument, u32 *to, u32 bytes)       /* a short table */
{
    u32 i;
    int r = send(command, argument, 0);
    for (i = 0; i < bytes / 4 && !r; i++) if (!(r = wait(WORD_IN, 0, FOR_READING))) to[i] = CARD(RECEIVE);
    if (!r) r = free_now();
    if (r) stop();
    return !r && CARD(STATUS) & BAD_DATA ? E_BAD_DATA : r;
}

static int wake_up(void)                                    /* until the card is ready and has got an address. E_NOT_THERE = nobody answers */
{
    u32 word, begin = now_ms();
    bool newer;
    int r;
    controller_on();
    clocks();
    send(CMD0, 0, 0);
    clocks();
    send(CMD0, 0, 0);
    clocks();
    newer = !send(CMD8, 0x1AA, &word) && (word & 0xFFF) == 0x1AA;
    for (;;) {
        if (send(CMD55, 0, 0)) return newer ? E_HARDWARE : E_NOT_THERE;
        if ((r = send(ACMD41, 1 << 21 | (u32)newer << 30, &word))) return r;
        if (word >> 31) break;
        if (now_ms() - begin > FOR_START) return E_TIMEOUT;
        sleep_ms(2);
    }
    by_bytes = !(word >> 30 & 1);
    r = send(CMD2, 0, name);
    if (!r) r = send(CMD3, 0, &word);
    address = word & 0xFFFF0000;
    return r;
}

static int make_fast(bool *high)                            /* only cards of version 2 or later know CMD6 */
{
    u32 table[16];
    int r;
    if (!*high) return 0;
    r = set_length(8);
    if (!r) r = send(CMD55, address, 0);
    if (!r) r = receive(ACMD51, 0, table, 8);
    if (r || (table[0] & 15) < 2) *high = false;
    if (r || !*high) return r;
    r = set_length(64);
    if (!r) r = receive(CMD6, 0x00FFFF01, table, 64);       /* first the question ... */
    if (r || !(table[3] >> 9 & 1)) *high = false;
    return *high ? receive(CMD6, 0x80FFFF01, table, 64) : r;                        /* ... then the order */
}

static u32 blocks_of(const u32 *csd)
{
    if (csd[0] >> 30) return (((csd[1] & 0x3F) << 16 | csd[2] >> 16) + 1) * 1024;
    return (((csd[1] & 0x3FF) << 2 | csd[2] >> 30) + 1) << ((csd[2] >> 15 & 7) + 2 + (csd[1] >> 16 & 15) - 9);
}

static int start(bool high)
{
    u32 csd[4];
    int r;
    ready = false;
    r = wake_up();
    if (!r) r = send(CMD7, address, 0);
    if (!r) r = make_fast(&high);
    if (!r) r = send(CMD7_NOBODY, 0, 0);
    sleep_ms(1);
    if (!r) r = send(CMD9, address, csd);
    if (r) return r;
    sectors = blocks_of(csd);
    divider = high && (csd[0] & 0xFF) == 0x5A ? HIGH_SPEED : NORMAL_SPEED;          /* 0x5A = 50 MHz, it really has changed */
    r = set_length(BLOCK);
    if (!r) r = send(CMD7, address, 0);
    if (!r && by_bytes) r = send(CMD16, BLOCK, 0);
    ready = !r;
    return r;
}

/* ---------------------------------------------------------------- reading and writing */

static int end_of_reading(bool many)
{
    int r = 0;
    if (many) delay_us(2);                                  /* the checksum comes after the last word */
    else r = free_now();
    if (CARD(STATUS) & BAD_DATA) r = E_BAD_DATA;
    if (many) stop();
    if (many && !r) r = send(CMD12, 0, 0);
    return r;
}

static int end_of_writing(bool many)                        /* then everything is really on the card */
{
    u32 word = 0;
    int r = wait(WORD_OUT, 0, FOR_WRITING);
    if (many) delay_us(50);                                 /* the last words may still be on their way, nobody has measured it */
    else reg_wait(CARD_AT + STATUS, WORKING, WORKING, FOR_WRITING);
    if (CARD(STATUS) & BAD_DATA) r = E_BAD_DATA;
    if (many) stop();
    if (many && !r) r = send(CMD12, 0, &word);
    if (!r && word & CARD_ERRORS) r = E_HARDWARE;
    return r ? r : settle(CARD_ERRORS);
}

static int move(bool write, u32 sector, u8 *data, u32 count)
{
    bool many = count > 1, direct = !((u32)data % 32);
    u32 n, i;
    int r = not_busy(FOR_BUSY);
    for (i = 0; !i || (i < 16 && CARD(STATUS) & WORD_IN); i++) (void)CARD(RECEIVE);                                 /* old words */
    if (!r) r = send(write ? many ? CMD25 : CMD24 : many ? CMD18 : CMD17, by_bytes ? sector * BLOCK : sector, 0);
    for (; count && !r; count -= n, data += n * BLOCK) {    /* between two pieces the controller stops the clock and the card waits */
        u8 *place = direct ? data : buffer;
        n = MIN(count, direct ? LARGEST : sizeof buffer / BLOCK);
        if (write && !direct) memcpy(buffer, data, n * BLOCK);
        if (write) dma_start(DMA_FOR_CARD, DMA_TO_UNIT | DMA_WORDS, CARD_AT + SEND, (u32)place, n * BLOCK / 4, REQUEST_CARD);
        else dma_start(DMA_FOR_CARD, DMA_FROM_UNIT | DMA_WORDS, (u32)place, CARD_AT + RECEIVE, n * BLOCK / 4, REQUEST_CARD);
        r = dma_wait(DMA_FOR_CARD, write ? FOR_WRITING : FOR_READING);
        if (!r && CARD(STATUS) & BAD_DATA) r = E_BAD_DATA;
        if (!r && !write && !direct) memcpy(data, buffer, n * BLOCK);
    }
    return r ? r : write ? end_of_writing(many) : end_of_reading(many);
}

static int calm_down(void)                                  /* after an error: the next command has to work again */
{
    u32 old[4];
    int r;
    stop();
    set_length(BLOCK);
    send(CMD12, 0, 0);                                      /* if there is nothing to end, the card does not answer */
    if (!not_busy(FOR_BUSY) && (!settle(0) || !settle(0))) return 0;
    memcpy(old, name, sizeof old);
    r = start(divider == HIGH_SPEED);
    if (!r && memcmp(old, name, sizeof old)) r = E_NOT_THERE;                       /* another card: nobody may write to it with the plans for the old one */
    if (r) { ready = false; lost = true; }
    return r;
}

static int transfer(bool write, u32 sector, u8 *data, u32 count)
{
    int r = 0;
    mutex_lock(&lock);
    if (!ready) r = E_NOT_THERE;
    else if (sector > sectors || count > sectors - sector) r = E_BAD_DATA;
    else if (count && (r = move(write, sector, data, count))) {
        log_line("card: %s %u + %u: error %d", write ? "writing" : "reading", sector, count, r);
        if (r == E_BAD_DATA) divider = NORMAL_SPEED;        /* the contacts may be too bad for the higher one */
        if (!calm_down() && (r = move(write, sector, data, count))) calm_down();    /* one more try */
        if (!ready) r = E_NOT_THERE;
    }
    mutex_unlock(&lock);
    return r;
}

/* ---------------------------------------------------------------- for everybody */

int card_read(u32 sector, void *to, u32 count) { return transfer(false, sector, to, count); }
int card_write(u32 sector, const void *from, u32 count) { return transfer(true, sector, (u8 *)from, count); }
int card_flush(void) { return ready ? 0 : E_NOT_THERE; }    /* card_write has already waited until the card has finished */
u32 card_sectors(void) { return ready ? sectors : 0; }

int card_start(void)
{
    u32 i, begin = now_ms();
    int r = E_NOT_THERE;
    mutex_lock(&lock);
    for (i = 0; i < 4 && r && now_ms() - begin < 2 * FOR_START; i++) {
        if (i) sleep_ms(50);
        r = start(i < 2);                                   /* a bad connection may still be good enough for the lower speed */
        if (r) continue;
        sleep_ms(100);                                      /* it may still be moving in the slot */
        r = move(false, 0, buffer, 1);
    }
    ready = !r;
    if (ready) present = true;
    lost = false;
    mutex_unlock(&lock);
    if (r) log_line("card: does not start, error %d", r);
    return r;
}

static bool somebody(void)                                  /* does a card answer that has not been started? */
{
    u32 word;
    controller_on();
    clocks();
    send(CMD0, 0, 0);
    clocks();
    return !send(CMD8, 0x1AA, &word) || !send(CMD55, 0, &word);
}

static bool lock_if_free(void)
{
    u32 state = irq_off();
    bool mine = !lock.owner || lock.owner == thread_self();
    if (mine) mutex_lock(&lock);
    irq_restore(state);
    return mine;
}

bool card_present(void)
{
    static bool asked;
    static u32 last;
    u32 now = now_ms();
    if (!lock_if_free()) return present;                    /* somebody is working with the card and will notice if it goes */
    if (lost) {                                             /* at least once the answer has to be no, even if the next card is already there */
        lost = present = false;
        last = now;
    } else if (!asked || now - last >= (ready ? 300 : 700)) {
        present = ready ? !settle(0) || !settle(0) : somebody();
        if (!present) ready = false;
        asked = true;
        last = now;
    }
    mutex_unlock(&lock);
    return present;
}
