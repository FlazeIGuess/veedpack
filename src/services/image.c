/* VeedPack: checking, saving and installing firmware
 *
 * Three rules keep the camera alive:
 * 1. Our own update never touches the slot that is running.
 * 2. Nothing is erased before the whole file has been read once.
 * 3. When the recovery is replaced, the block with the header for the boot ROM is erased first and written last. If the power fails in between, the
 *    ROM finds no header and waits for help over USB instead of starting half a program. */
#include "image.h"

#define PIECE 0x10000                                       /* one block of the fast erase command */
#define ROM_MAGIC 0x49495053                                /* "SPII", see docs/hardware/flash.md */

/* ---------------------------------------------------------------- what is there? */

static bool head_good(const struct image_head *h, const char *magic, u32 room)
{
    return !memcmp(h->magic, magic, sizeof h->magic) && h->format == 1 && h->bytes && h->bytes <= room && h->head_crc == crc32(0, h, sizeof *h - 4);
}

static bool recovery_head_good(const struct image_head *h) { return head_good(h, RECOVERY_MAGIC, RECOVERY_SIZE - RECOVERY_AT); }

int slot_head(u32 slot, struct image_head *h)
{
    int r = flash_read(slot, h, sizeof *h);
    return r < 0 ? r : head_good(h, IMAGE_MAGIC, SLOT_SIZE - IMAGE_AT) ? 0 : E_BAD_DATA;
}

int slot_check(u32 slot, struct image_head *h)
{
    u32 at, n, crc = 0;
    u8 *buffer;
    int r = slot_head(slot, h);
    if (r < 0) return r;
    if (!(buffer = mem_alloc(PIECE))) return E_NO_MEMORY;
    for (at = 0; at < h->bytes && r >= 0; at += n) {
        n = MIN(h->bytes - at, PIECE);
        if ((r = flash_read(slot + IMAGE_AT + at, buffer, n)) >= 0) crc = crc32(crc, buffer, n);
    }
    mem_free(buffer);
    return r < 0 ? r : crc == h->crc ? 0 : E_BAD_DATA;
}

static u32 newest(const struct image_head *a, const struct image_head *b, bool good_a, bool good_b)
{
    if (good_b && (!good_a || (s32)(b->number - a->number) > 0)) return SLOT_B;
    return good_a ? SLOT_A : 0;
}

u32 slot_newest(struct image_head *h)
{
    struct image_head b;
    bool good_a = slot_check(SLOT_A, h) == 0;
    u32 slot = newest(h, &b, good_a, slot_check(SLOT_B, &b) == 0);
    if (slot == SLOT_B) *h = b;
    return slot;
}

/* For a new version. The one that is running stays: that is not the newest one if the recovery has gone back to the version before. */
static u32 slot_free(u32 *number)                           /* number: higher than all others */
{
    struct image_head a, b;
    bool good_a = slot_check(SLOT_A, &a) == 0, good_b = slot_check(SLOT_B, &b) == 0;
    u32 last = newest(&a, &b, good_a, good_b), running = SURVIVOR->magic == SURVIVOR_MAGIC ? SURVIVOR->slot : 0;
    *number = last ? (last == SLOT_A ? a.number : b.number) + 1 : 1;
    if (!good_a) return SLOT_A;
    if (!good_b) return SLOT_B;
    if (running != SLOT_A && running != SLOT_B) running = last;
    return running == SLOT_A ? SLOT_B : SLOT_A;
}

static bool would_start(const u32 rom[8], u32 bytes)        /* the header for the boot ROM: magic, place of the program, ..., [4] its length, [5] check */
{
    u32 at = rom[1] & (FLASH_SIZE - 1), length = rom[4] & 0x7FFFFFFF;
    return rom[0] == ROM_MAGIC && rom[5] == (rom[1] ^ ROM_MAGIC) && length <= bytes && at <= bytes - length;
}

enum chip_kind chip_look(void)
{
    struct image_head h;
    u32 rom[8];
    if (slot_head(SLOT_A, &h) == 0 || slot_head(SLOT_B, &h) == 0) return CHIP_VEEDPACK;
    if (flash_read(RECOVERY_HEAD, &h, sizeof h) >= 0 && recovery_head_good(&h)) return CHIP_VEEDPACK;
    return flash_read(0, rom, sizeof rom) >= 0 && would_start(rom, FLASH_SIZE) ? CHIP_FOREIGN : CHIP_EMPTY;
}

/* ---------------------------------------------------------------- files */

static int read_all(struct file *f, u32 at, void *to, u32 bytes)
{
    int r = file_seek(f, at);
    if (r >= 0) r = file_read(f, to, bytes);
    return r < 0 ? r : (u32)r == bytes ? 0 : E_BAD_DATA;
}

int image_look(struct file *f, struct image_file *out)
{
    struct image_head recovery;
    u32 rom[8];
    int r;
    out->kind = IMAGE_NONE;
    out->bytes = file_size(f);
    if (out->bytes < 2 * FLASH_BLOCK || out->bytes > FLASH_SIZE) return E_BAD_DATA;
    if ((r = read_all(f, 0, rom, sizeof rom)) < 0 || (r = read_all(f, RECOVERY_HEAD, &recovery, sizeof recovery)) < 0) return r;
    if (!would_start(rom, out->bytes)) return E_BAD_DATA;
    if (memcmp(recovery.magic, RECOVERY_MAGIC, sizeof recovery.magic)) { out->kind = IMAGE_FOREIGN; return 0; }
    if (!recovery_head_good(&recovery)) return E_BAD_DATA;  /* our own, but damaged */
    if (out->bytes == FLASH_SIZE) { out->kind = IMAGE_COPY; return 0; }
    if (out->bytes < SLOT_A + IMAGE_AT || (r = read_all(f, SLOT_A, &out->head, sizeof out->head)) < 0) return E_BAD_DATA;
    if (!head_good(&out->head, IMAGE_MAGIC, SLOT_SIZE - IMAGE_AT) || out->bytes < SLOT_A + IMAGE_AT + out->head.bytes) return E_BAD_DATA;
    out->kind = IMAGE_VEEDPACK;
    return 0;
}

/* Reads a part of the file. This is done before anything is erased: a card that cannot be read to the end must not cost a camera that works */
static int file_crc(struct file *f, u32 from, u32 bytes, u8 *buffer, u32 *crc, progress p)
{
    u32 at, n;
    int r = 0;
    for (*crc = at = 0; at < bytes && r >= 0; at += n) {
        p("Checking", at, bytes);
        n = MIN(bytes - at, PIECE);
        if ((r = read_all(f, from + at, buffer, n)) >= 0) *crc = crc32(*crc, buffer, n);
    }
    return r;
}

static int own_file_good(struct file *f, const struct image_file *i, const u8 *start, u8 *buffer, progress p)              /* start: the first RECOVERY_SIZE bytes of the file */
{
    const struct image_head *h = (const struct image_head *)(start + RECOVERY_HEAD);
    u32 crc;
    int r;
    if (!recovery_head_good(h) || crc32(0, start + RECOVERY_AT, h->bytes) != h->crc) return E_BAD_DATA;
    r = file_crc(f, SLOT_A + IMAGE_AT, i->head.bytes, buffer, &crc, p);
    return r < 0 ? r : crc == i->head.crc ? 0 : E_BAD_DATA;
}

/* ---------------------------------------------------------------- writing */

/* writes a piece and compares it; a chip that is worn out or a loose contact shows here and not at the next start */
static int put(u32 at, const u8 *data, u32 bytes)
{
    u8 *back = mem_alloc(FLASH_BLOCK);
    u32 tries, i, n;
    int r = E_NO_MEMORY;
    for (tries = 0; back && tries < 3; tries++) {
        if ((r = flash_erase(at, (bytes + FLASH_BLOCK - 1) & ~(FLASH_BLOCK - 1))) >= 0) r = flash_write(at, data, bytes);
        for (i = 0; i < bytes && r >= 0; i += n) {
            n = MIN(bytes - i, FLASH_BLOCK);
            if ((r = flash_read(at + i, back, n)) >= 0 && memcmp(back, data + i, n)) r = E_HARDWARE;
        }
        if (r >= 0) break;
    }
    mem_free(back);
    return r;
}

static int erase_rest(u32 at, u32 end)                      /* behind a short image: nothing old stays there */
{
    u32 n;
    int r = 0;
    for (at = (at + FLASH_BLOCK - 1) & ~(FLASH_BLOCK - 1); at < end && r >= 0; at += n) {
        n = MIN(end - at, PIECE - at % PIECE);
        r = flash_erase(at, n);
    }
    return r;
}

static int put_start(const u8 *start, u32 bytes)            /* rule 3. It takes about two seconds */
{
    int r = flash_erase(0, FLASH_BLOCK);
    if (r >= 0) r = put(FLASH_BLOCK, start + FLASH_BLOCK, bytes - FLASH_BLOCK);
    if (r >= 0) r = erase_rest(bytes, RECOVERY_SIZE);
    if (r >= 0) r = put(0, start, FLASH_BLOCK);
    return r;
}

static bool recovery_too_old(u32 needed)
{
    struct image_head h;
    return flash_read(RECOVERY_HEAD, &h, sizeof h) < 0 || !recovery_head_good(&h) || h.number < needed;
}

int image_install(struct file *f, const struct image_file *i, progress p)
{
    struct image_head h = i->head;
    u32 slot, at, n, crc = 0;
    u8 *start, *buffer;
    int r;
    if (i->kind != IMAGE_VEEDPACK) return E_BAD_DATA;
    if (chip_look() != CHIP_VEEDPACK) return image_replace_all(f, i, p);
    start = mem_alloc(RECOVERY_SIZE);
    buffer = mem_alloc(PIECE);
    r = start && buffer ? read_all(f, 0, start, RECOVERY_SIZE) : E_NO_MEMORY;
    if (r >= 0) r = own_file_good(f, i, start, buffer, p);
    if (r >= 0) {
        slot = slot_free(&h.number);
        h.head_crc = crc32(0, &h, sizeof h - 4);
        r = flash_erase(slot, FLASH_BLOCK);                 /* from now on this slot counts as empty */
        for (at = 0; at < h.bytes && r >= 0; at += n) {
            p("Installing", at, h.bytes);
            n = MIN(h.bytes - at, PIECE);
            if ((r = read_all(f, SLOT_A + IMAGE_AT + at, buffer, n)) < 0) break;
            crc = crc32(crc, buffer, n);
            r = put(slot + IMAGE_AT + at, buffer, n);
        }
        if (r >= 0 && crc != h.crc) r = E_BAD_DATA;
        if (r >= 0 && recovery_too_old(h.needs_recovery)) r = put_start(start, RECOVERY_SIZE);
        if (r >= 0) r = put(slot, (const u8 *)&h, sizeof h);
        p("Installing", h.bytes, h.bytes);
    }
    mem_free(buffer);
    mem_free(start);
    return r;
}

int image_replace_all(struct file *f, const struct image_file *i, progress p)
{
    u32 at, n, first = MIN(i->bytes, RECOVERY_SIZE), wanted = 0, crc;
    u8 *start = mem_alloc(RECOVERY_SIZE), *buffer = mem_alloc(PIECE);
    int r = start && buffer ? read_all(f, 0, start, first) : E_NO_MEMORY;           /* the critical part is in memory before anything is changed */
    if (r >= 0 && i->kind == IMAGE_VEEDPACK) r = own_file_good(f, i, start, buffer, p);
    if (r >= 0) r = file_crc(f, 0, i->bytes, buffer, &wanted, p);
    if (r >= 0) crc = crc32(0, start, first);
    for (at = RECOVERY_SIZE; at < i->bytes && r >= 0; at += n) {
        p("Writing", at - RECOVERY_SIZE, i->bytes);
        n = MIN(i->bytes - at, PIECE);
        if ((r = read_all(f, at, buffer, n)) < 0) break;
        crc = crc32(crc, buffer, n);
        r = put(at, buffer, n);
    }
    if (r >= 0 && crc != wanted) r = E_BAD_DATA;            /* the card does not say the same twice. The recovery is still there */
    if (r >= 0) r = erase_rest(at, FLASH_SIZE);
    if (r >= 0) {
        p("Writing", i->bytes - first, i->bytes);
        r = put_start(start, first);
        p("Writing", i->bytes, i->bytes);
    }
    mem_free(buffer);
    mem_free(start);
    return r;
}

/* ---------------------------------------------------------------- a copy of everything */

static int compare(struct file *f, u8 *buffer, progress p)  /* buffer: two pieces */
{
    u8 *back = buffer + PIECE;
    u32 at;
    int r = file_size(f) == FLASH_SIZE ? 0 : E_HARDWARE;
    for (at = 0; at < FLASH_SIZE && r >= 0; at += PIECE) {
        p("Comparing", at, FLASH_SIZE);
        if ((r = flash_read(at, buffer, PIECE)) >= 0 && (r = read_all(f, at, back, PIECE)) >= 0 && memcmp(buffer, back, PIECE)) r = E_HARDWARE;
    }
    return r;
}

int chip_compare(const char *path, progress p)
{
    struct file *f;
    u8 *buffer = mem_alloc(2 * PIECE);
    int r = buffer ? file_open(&f, path, FILE_READ) : E_NO_MEMORY;
    if (r >= 0) {
        r = compare(f, buffer, p);
        file_close(f);
    }
    mem_free(buffer);
    return r;
}

int chip_save(const char *path, progress p)
{
    struct file *f;
    u8 *buffer = mem_alloc(2 * PIECE);
    u32 at;
    int r = buffer ? file_open(&f, path, FILE_READ | FILE_WRITE | FILE_CREATE | FILE_EMPTY) : E_NO_MEMORY, c;
    if (r < 0) { mem_free(buffer); return r; }
    r = file_reserve(f, FLASH_SIZE);
    for (at = 0; at < FLASH_SIZE && r >= 0; at += PIECE) {
        p("Saving", at, FLASH_SIZE);
        if ((r = flash_read(at, buffer, PIECE)) >= 0) r = file_write(f, buffer, PIECE);
    }
    if (r >= 0) r = compare(f, buffer, p);                  /* a copy with a mistake is worse than none: nobody would notice it before it is needed */
    c = file_close(f);
    if (r >= 0) r = c;
    if (r < 0) file_remove(path);
    mem_free(buffer);
    p("Comparing", FLASH_SIZE, FLASH_SIZE);
    return r;
}
