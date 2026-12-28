/* VeedPack: a new, empty file system, as the SD standard recommends it for the size of the card. See fat.h */
#include "fat.h"

struct plan {
    bool wide;                                              /* FAT32 */
    u32 start, sectors;                                     /* partition */
    u32 reserved, copies, fat_sectors, root_sectors, data;  /* data: first cluster, counted from the start of the partition */
    u32 shift, clusters;
    u32 serial;
    u8 label[11];
};

static u32 round_up(u32 x, u32 unit) { return (x + unit - 1) / unit * unit; }

/* Large cards write fastest in blocks of 4 MB, so the partition and the clusters begin at such borders. That costs too much on small ones: below 8 MB
   we are in the store inside of the camera, which has blocks of 4 KB and writes them slowly. There the main folder fits into one of them, and one FAT is
   enough, because the store keeps a copy of what it is writing. */
static bool make_plan(struct plan *l, u32 sectors, int shift)
{
    bool small = sectors < 16384;
    u32 align = small ? 8 : sectors < 1 << 19 ? 64 : 8192, least = l->wide ? 65525 + 16 : 4085 + 16;
    if (shift < 0 || shift > 7) return false;
    l->shift = shift;
    l->start = align;
    l->sectors = sectors - align;
    l->root_sectors = l->wide ? 0 : small ? 7 : 32;
    l->fat_sectors = ((l->sectors >> shift) + 2) / (l->wide ? 128 : 256) + 1;
    l->reserved = l->wide ? 32 : 1;
    l->copies = small ? 1 : 2;
    l->data = round_up(align + l->reserved + l->copies * l->fat_sectors + l->root_sectors, align) - align;
    l->reserved = l->data - l->copies * l->fat_sectors - l->root_sectors;
    if (l->data >= l->sectors) return false;
    l->clusters = (l->sectors - l->data) >> shift;
    if (l->clusters < least) return make_plan(l, sectors, shift - 1);
    return l->wide || l->clusters < 65525 - 16 || make_plan(l, sectors, shift + 1);
}

static void put_place(u8 *to, u32 sector)                   /* cylinder, head, sector: nobody uses them any more */
{
    u32 track = sector / 63, cylinder = track / 255, s = sector % 63 + 1, h = track % 255;
    if (cylinder > 1023) { cylinder = 1023; h = 254; s = 63; }
    to[0] = h;
    to[1] = s | (cylinder >> 8) << 6;
    to[2] = cylinder;
}

static void make_table(const struct plan *l, u8 *s)
{
    u8 *p = s + 446;
    memset(s, 0, SECTOR);
    put_place(p + 1, l->start);
    p[4] = l->wide ? 0x0C : l->sectors < 65536 ? 0x04 : 0x06;
    put_place(p + 5, l->start + l->sectors - 1);
    put32(p + 8, l->start);
    put32(p + 12, l->sectors);
    put32(s + 440, l->serial);
    put16(s + 510, 0xAA55);
}

static void make_boot(const struct plan *l, u8 *s)
{
    u8 *b = s + (l->wide ? 64 : 36);
    memcpy(s, l->wide ? "\xEB\x58\x90" : "\xEB\x3C\x90", 3);
    memcpy(s + 3, "MSWIN4.1", 8);                           /* the FAT specification recommends this: some old systems look at it */
    put16(s + 11, SECTOR);
    s[13] = 1 << l->shift;
    put16(s + 14, l->reserved);
    s[16] = l->copies;
    put16(s + 17, l->root_sectors * PER_SECTOR);
    if (!l->wide && l->sectors < 65536) put16(s + 19, l->sectors);
    else put32(s + 32, l->sectors);
    s[21] = 0xF8;
    put16(s + 24, 63);
    put16(s + 26, 255);
    put32(s + 28, l->start);
    if (l->wide) {
        put32(s + 36, l->fat_sectors);
        s[44] = 2;                                          /* cluster of the main folder */
        s[48] = 1;                                          /* FSInfo */
        s[50] = 6;                                          /* copy of the boot sector */
    } else put16(s + 22, l->fat_sectors);
    b[0] = 0x80;
    b[2] = 0x29;                                            /* the next three are there */
    put32(b + 3, l->serial);
    memcpy(b + 7, l->label[0] == ' ' ? (const u8 *)"NO NAME    " : l->label, 11);
    memcpy(b + 18, l->wide ? "FAT32   " : "FAT16   ", 8);
    memcpy(b + 26, "\xF4\xEB\xFD", 3);                      /* a PC that starts from the card stops here */
    put16(s + 510, 0xAA55);
}

/* the content of sector n of the partition */
static void make_sector(const struct plan *l, u32 n, u8 *s)
{
    u32 root = l->data - l->root_sectors;
    memset(s, 0, SECTOR);
    if (!n || (l->wide && n == 6)) make_boot(l, s);
    else if (l->wide && (n == 1 || n == 7)) {
        put32(s, 0x41615252);
        put32(s + 484, 0x61417272);
        put32(s + 488, l->clusters - 1);
        put32(s + 492, 3);
        put16(s + 510, 0xAA55);
    } else if (n == l->reserved || (l->copies > 1 && n == l->reserved + l->fat_sectors)) {
        put32(s, l->wide ? 0x0FFFFFF8 : 0xFFFFFFF8);
        if (l->wide) { put32(s + 4, FAT_END); put32(s + 8, FAT_END); }
    } else if (n == root && l->label[0] != ' ') {
        folder_new_entry(s, LABEL);
        memcpy(s, l->label, 11);
    }
}

/* The old partition table goes first and the new one comes last: a card that was interrupted in between has no file system instead of a broken one. */
static int format(const struct disk *disk, const struct plan *l, u8 *buffer, u32 room)
{
    u32 n, i, count, end = l->data + (l->wide ? 1 << l->shift : 0);
    int e;
    memset(buffer, 0, room * SECTOR);
    e = disk->write(0, buffer, MIN(room, l->start));
    if (!e) e = disk->flush();
    for (n = 0; n < end && !e; n += count) {
        count = MIN(room, end - n);
        for (i = 0; i < count; i++) make_sector(l, n + i, buffer + i * SECTOR);
        e = disk->write(l->start + n, buffer, count);
    }
    if (!e) e = disk->flush();
    make_table(l, buffer);
    if (!e) e = disk->write(0, buffer, 1);
    return e ? e : disk->flush();
}

int drive_format(enum drive d, const struct disk *disk, const char *label)
{
    struct plan l;
    struct volume *v;
    u32 room = 64, i;
    u8 stamp[ENTRY], *buffer;
    int e;
    l.wide = disk->sectors > 1 << 22;                       /* 2 GB */
    if (disk->sectors < 4096 || !make_plan(&l, disk->sectors, disk->sectors > 1 << 26 ? 7 : disk->sectors > 1 << 21 ? 6 : 5)) return E_BAD_DATA;
    folder_new_entry(stamp, 0);
    l.serial = get32(stamp + 22);
    for (i = 0; i < 11; i++) {
        u32 c = label && *label ? (u8)*label++ : ' ';
        l.label[i] = c - 'a' < 26 ? c - 32 : c < ' ' || c > '~' || c == '"' || c == '*' || c == '/' || c == '?' || c == '\\' || c == '|' ? '_' : c;
    }
    while (!(buffer = mem_alloc(room * SECTOR))) if (!(room /= 2)) return E_NO_MEMORY;
    v = vol_lock(d);
    e = v ? E_BUSY : format(disk, &l, buffer, room);
    vol_unlock(d);
    mem_free(buffer);
    return e;
}
