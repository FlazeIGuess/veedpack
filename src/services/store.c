/* VeedPack: the internal store, a drive in the last 4 MB of the flash chip for photos without a card
 *
 * The chip can only erase blocks of 4 KB = 8 sectors. A block in which something from before stays is written twice: first a copy of the new content
 * and a note where it belongs, then the block itself. If the power fails, the copy is put in its place at the next start. So the worst that can happen is
 * that the file is missing that was being written. */
#include "storage.h"
#include "image.h"

#define SECTOR 512
#define PER_BLOCK (FLASH_BLOCK / SECTOR)
#define BLOCKS ((FLASH_SIZE - STORE_AT) / FLASH_BLOCK - 2)  /* the last two: the copy and the notes */
#define COPY (STORE_AT + BLOCKS * FLASH_BLOCK)
#define NOTES (COPY + FLASH_BLOCK)
#define ALWAYS_COPY 16                                      /* so many blocks at the beginning contain the tables of the file system */
#define NONE 0xFFFFFFFF
#define MAGIC 0x504F4356                                    /* "VCOP" */

struct note { u32 magic, block, crc, open; };               /* open: 0xFFFFFFFF until the block is in its place, then 0 */
#define NOTE_COUNT (FLASH_BLOCK / sizeof(struct note))

static struct mutex lock;
static u32 *content, *before;                               /* one block each */
static u32 holds = NONE, written, note;                     /* the block that waits in `content`, its sectors that are new, the next free note */

/* ---------------------------------------------------------------- the copy */

static int copy_make(u32 block)
{
    struct note n = { MAGIC, block, crc32(block, content, FLASH_BLOCK), NONE };
    int r;
    if (note >= NOTE_COUNT) { if ((r = flash_erase(NOTES, FLASH_BLOCK)) < 0) return r; note = 0; }
    if ((r = flash_erase(COPY, FLASH_BLOCK)) < 0 || (r = flash_write(COPY, content, FLASH_BLOCK)) < 0) return r;
    return flash_write(NOTES + note * sizeof n, &n, sizeof n);
}

static int copy_done(void)
{
    static const u32 closed;
    int r = flash_write(NOTES + note * sizeof(struct note) + offsetof(struct note, open), &closed, 4);
    note++;
    return r;
}

static int repair(void)                                     /* after the start: finds the place for the next note, finishes what a power failure has interrupted */
{
    struct note n;
    u32 i, *c = (u32 *)&n;
    int r;
    for (note = 0; note < NOTE_COUNT; note++) {
        if ((r = flash_read(NOTES + note * sizeof n, &n, sizeof n)) < 0) return r;
        for (i = 0; i < 4 && c[i] == NONE; i++) ;
        if (i == 4) return 0;
        if (n.magic != MAGIC || n.block >= BLOCKS) { note = NOTE_COUNT; return 0; }                  /* something else was here before */
        if (!n.open) continue;
        if ((r = flash_read(COPY, content, FLASH_BLOCK)) < 0) return r;
        if (crc32(n.block, content, FLASH_BLOCK) != n.crc) continue;                                 /* the copy itself was interrupted, so the block is still untouched */
        log_line("internal store: block %u repaired", n.block);
        if ((r = flash_erase(STORE_AT + n.block * FLASH_BLOCK, FLASH_BLOCK)) < 0 || (r = flash_write(STORE_AT + n.block * FLASH_BLOCK, content, FLASH_BLOCK)) < 0 || (r = copy_done()) < 0) return r;
        note--;
    }
    return 0;
}

/* ---------------------------------------------------------------- the drive */

static bool blank(const u32 *p) { u32 i; for (i = 0; i < SECTOR / 4; i++) if (p[i] != NONE) return false; return true; }

static int put_away(void)                                   /* writes the block that is waiting */
{
    u32 at = STORE_AT + holds * FLASH_BLOCK, i;
    bool erase = false, change = false, keeps = holds < ALWAYS_COPY;
    int r;
    if (holds == NONE) return 0;
    if ((r = flash_read(at, before, FLASH_BLOCK)) < 0) return r;
    for (i = 0; i < PER_BLOCK; i++) {
        if (written >> i & 1) continue;
        memcpy(content + i * SECTOR / 4, before + i * SECTOR / 4, SECTOR);
        if (!blank(before + i * SECTOR / 4)) keeps = true;
    }
    for (i = 0; i < FLASH_BLOCK / 4; i++) {
        change |= content[i] != before[i];
        erase |= (content[i] & before[i]) != content[i];    /* writing can only turn 1 into 0 */
    }
    if (change) {
        if (erase && keeps && (r = copy_make(holds)) < 0) return r;
        if (erase && (r = flash_erase(at, FLASH_BLOCK)) < 0) return r;
        if ((r = flash_write(at, content, FLASH_BLOCK)) < 0) return r;
        if (erase && keeps && (r = copy_done()) < 0) return r;
    }
    holds = NONE;
    return 0;
}

static int store_read(u32 sector, void *to, u32 count)
{
    u8 *t = to;
    int r = 0;
    mutex_lock(&lock);
    while (count && r >= 0) {
        u32 block = sector / PER_BLOCK, i = sector % PER_BLOCK, n = MIN(count, PER_BLOCK - i), k;
        r = flash_read(STORE_AT + sector * SECTOR, t, n * SECTOR);
        for (k = 0; k < n && block == holds; k++) if (written >> (i + k) & 1) memcpy(t + k * SECTOR, content + (i + k) * SECTOR / 4, SECTOR);
        sector += n; t += n * SECTOR; count -= n;
    }
    mutex_unlock(&lock);
    return MIN(r, 0);
}

static int store_write(u32 sector, const void *from, u32 count)
{
    const u8 *f = from;
    int r = 0;
    mutex_lock(&lock);
    while (count) {
        u32 block = sector / PER_BLOCK, i = sector % PER_BLOCK, n = MIN(count, PER_BLOCK - i);
        if (block != holds) { if ((r = put_away()) < 0) break; holds = block; written = 0; }
        memcpy(content + i * SECTOR / 4, f, n * SECTOR);
        written |= ((1 << n) - 1) << i;
        sector += n; f += n * SECTOR; count -= n;
    }
    mutex_unlock(&lock);
    return MIN(r, 0);
}

static int store_flush(void)
{
    int r;
    mutex_lock(&lock);
    r = put_away();
    mutex_unlock(&lock);
    return MIN(r, 0);
}

const struct disk storage_internal_disk = { BLOCKS * PER_BLOCK, store_read, store_write, store_flush };

static bool prepare(void)
{
    if (chip_look() != CHIP_VEEDPACK) return false;         /* there are other things at this place */
    if (content) return true;
    if (!(content = mem_alloc(2 * FLASH_BLOCK))) return false;
    before = content + FLASH_BLOCK / 4;
    if (repair() >= 0) return true;
    mem_free(content);
    content = 0;
    return false;
}

bool storage_internal(void)
{
    bool ok;
    mutex_lock(&lock);
    ok = drive_ready(DRIVE_STORE);
    if (!ok && !storage_lent && prepare()) {
        int r = drive_mount(DRIVE_STORE, &storage_internal_disk);
        if (r == E_BAD_DATA) { drive_format(DRIVE_STORE, &storage_internal_disk, "VEEDPACK"); r = drive_mount(DRIVE_STORE, &storage_internal_disk); }
        ok = r >= 0;
    }
    mutex_unlock(&lock);
    return ok;
}

int storage_internal_format(void)
{
    int r = E_NO_MEMORY;
    mutex_lock(&lock);
    if (prepare()) {
        if (drive_ready(DRIVE_STORE)) drive_unmount(DRIVE_STORE, false);
        r = drive_format(DRIVE_STORE, &storage_internal_disk, "VEEDPACK");
        if (r >= 0) r = drive_mount(DRIVE_STORE, &storage_internal_disk);
    }
    mutex_unlock(&lock);
    return r;
}
