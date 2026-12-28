/* VeedPack: drives. Mounting, the FAT, free space. See fat.h */
#include "fat.h"

static struct { struct mutex lock; struct volume *v; } drives[DRIVES];

struct volume *vol_lock(enum drive d)
{
    mutex_lock(&drives[d].lock);
    return drives[d].v;
}

void vol_unlock(enum drive d) { mutex_unlock(&drives[d].lock); }

int vol_drive(const char **path)
{
    const char *p = *path;
    u32 d = (p[0] | 0x20) - 'c';
    if (d >= DRIVES || p[1] != ':') return E_NOT_THERE;
    *path = p + 2;
    return d;
}

/* ---- sectors outside of files ---- */

int vol_load(struct volume *v, u32 sector)
{
    int e;
    if (v->sec_at == sector) return 0;
    v->sec_at = NOWHERE;
    e = v->disk.read(sector, v->sec, 1);
    if (!e) v->sec_at = sector;
    return e;
}

/* After a failed write nobody knows what is on the medium. Going on could turn a small damage into a large one, so the drive is only read
   until it is mounted again. */
static int put(struct volume *v, u32 sector, const void *from, u32 count)
{
    if (!v->failed) v->failed = v->disk.write(sector, from, count);
    return v->failed;
}

int vol_store(struct volume *v)
{
    int e = put(v, v->sec_at, v->sec, 1);
    if (e) v->sec_at = NOWHERE;
    return e;
}

int vol_settle(struct volume *v)
{
    if (!v->failed) v->failed = v->disk.flush();
    return v->failed;
}

int vol_wipe(struct volume *v, u32 sector, u32 count)
{
    int e = count ? fat_save(v) : 0;
    if (!count) return 0;
    v->window = NOWHERE;
    memset(v->fat.b, 0, sizeof v->fat);
    while (count && !e) {
        u32 n = MIN(count, WINDOW);
        e = put(v, sector, v->fat.b, n);
        sector += n;
        count -= n;
    }
    return e;
}

/* ---- FSInfo: the number of free clusters, so that nobody has to count them ---- */

static int write_info(struct volume *v, u32 free)
{
    int e = vol_load(v, v->info_at);
    if (e) return e;
    put32(v->sec + 488, free);
    put32(v->sec + 492, v->hint);
    return vol_store(v);
}

/* After a power failure the number would be wrong. So the sector says "unknown" from the first change to the next drive_sync. */
int vol_change(struct volume *v)
{
    int e = v->failed;
    v->changed = true;
    if (e || !v->info_number) return e;
    v->info_number = false;
    e = write_info(v, NOWHERE);
    return e ? e : vol_settle(v);
}

/* ---- FAT ---- */

static void count_again(struct volume *v) { v->free = 0; v->counted = 2; }

int fat_save(struct volume *v)
{
    u32 n, count = v->dirty_to - v->dirty_from, at = v->fat_start + v->window + v->dirty_from;
    int e = 0;
    if (v->dirty_from >= v->dirty_to) return 0;
    for (n = 0; n < v->copies && !e; n++) e = put(v, at + n * v->fat_sectors, v->fat.b + v->dirty_from * SECTOR, count);
    if (e) v->window = NOWHERE;
    v->dirty_from = WINDOW;
    v->dirty_to = 0;
    return e;
}

static int load_fat(struct volume *v, u32 sector)
{
    u32 from = sector & ~(WINDOW - 1u), n;
    int e;
    if (from == v->window) return 0;
    e = fat_save(v);
    if (e) return e;
    v->window = NOWHERE;
    for (n = 0; n < v->copies; n++) {                       /* the second copy helps if a sector of the first one has become unreadable */
        e = v->disk.read(v->fat_start + n * v->fat_sectors + from, v->fat.b, MIN(WINDOW, v->fat_sectors - from));
        if (!e) { v->window = from; break; }
    }
    return e;
}

static u32 window_mask(const struct volume *v) { return WINDOW * (v->wide ? 128 : 256) - 1; }        /* cluster & mask = position in v->fat */

static s32 fat_get(struct volume *v, u32 cluster)
{
    int e = load_fat(v, fat_sector(v, cluster));
    if (e) return e;
    cluster &= window_mask(v);
    return v->wide ? v->fat.w[cluster] & FAT_END : v->fat.h[cluster];
}

s32 fat_next(struct volume *v, u32 cluster)
{
    s32 next = vol_has(v, cluster) ? fat_get(v, cluster) : E_BAD_DATA;
    if (next < 0 || vol_linked(v, next)) return next;
    return (u32)next >= (v->wide ? 0x0FFFFFF8u : 0xFFF8u) ? 0 : E_BAD_DATA;
}

int fat_set(struct volume *v, u32 cluster, u32 value)
{
    u32 sector = fat_sector(v, cluster), i = cluster & window_mask(v), old;
    int e = vol_has(v, cluster) ? load_fat(v, sector) : E_BAD_DATA;
    if (e) return e;
    if (v->wide) {
        old = v->fat.w[i] & FAT_END;
        v->fat.w[i] = (v->fat.w[i] & ~FAT_END) | value;     /* the upper 4 bits do not belong to us */
    } else {
        old = v->fat.h[i];
        v->fat.h[i] = value;
    }
    sector %= WINDOW;
    v->dirty_from = MIN(v->dirty_from, sector);
    v->dirty_to = MAX(v->dirty_to, sector + 1);
    if (cluster < v->counted) {
        v->free += !value - !old;
        if (v->free > v->end - 2) count_again(v);           /* below 0 or too many: the number from the FSInfo sector was wrong */
    }
    return 0;
}

int fat_give_back(struct volume *v, u32 cluster)
{
    while (vol_linked(v, cluster)) {                        /* a loop ends where it began: that cluster is free by now */
        s32 next = fat_get(v, cluster);
        int e = next < 0 ? next : fat_set(v, cluster, 0);
        if (e) return e;
        cluster = next;
    }
    return fat_save(v);
}

/* ---- free space ---- */

/* the first cluster from c on that is free (or in use, free = false); `to` if there is none before */
static s32 scan(struct volume *v, u32 c, u32 to, bool free)
{
    while (c < to) {
        u32 i = c & window_mask(v), stop = MIN(to, (c | window_mask(v)) + 1);
        int e = load_fat(v, fat_sector(v, c));
        if (e) return e;
        if (v->wide) { for (; c < stop; c++, i++) if (!(v->fat.w[i] << 4) == free) return c; }
        else for (; c < stop; c++, i++) if (!v->fat.h[i] == free) return c;
    }
    return c;
}

/* Is cluster c claimed by an open file? Then the result is the first one behind this claim, otherwise c. *limit comes down to the next claim. */
static u32 skip_claim(const struct volume *v, u32 c, u32 *limit)
{
    const struct file *f;
    const struct piece *p;
    for (f = v->files; f; f = f->next)
        for (p = f->piece; p < f->piece + f->pieces; p++) {
            if (c - p->start < p->count) return p->start + p->count;
            if (p->start > c && p->start < *limit) *limit = p->start;
        }
    return c;
}

int fat_find(struct volume *v, u32 from, u32 to, u32 most, struct piece *p)
{
    u32 limit, behind = from;
    s32 c;
    do {
        c = scan(v, behind, to, true);
        if (c < 0) return c;
        if ((u32)c >= to) return 0;
        limit = MIN(to, c + most);
        behind = skip_claim(v, c, &limit);
    } while (behind != (u32)c);
    p->start = c;
    c = scan(v, c, limit, false);
    if (c < 0) return c;
    p->count = c - p->start;
    return 1;
}

int fat_search(struct volume *v, u32 most, struct piece *p)
{
    int e = fat_find(v, v->hint, v->end, most, p);
    if (!e) e = fat_find(v, 2, v->hint, most, p);
    if (e <= 0) return e ? e : E_FULL;
    v->hint = p->start + p->count < v->end ? p->start + p->count : 2;
    return 0;
}

/* goes on with counting the free clusters; 1 = there is more to do */
static int count_some(struct volume *v)
{
    u32 to = MIN(v->end, v->counted + 16384);
    while (v->counted < to) {
        s32 a = scan(v, v->counted, to, true), b = a < 0 ? a : scan(v, a, to, false);
        if (b < 0) return b;
        v->free += b - a;
        v->counted = b;
    }
    return v->counted < v->end;
}

/* ---- mounting ---- */

/* Everything in a boot sector may be wrong. After this all numbers fit together and nothing lies outside of the disk. */
static int read_boot(struct volume *v, u32 start)
{
    const u8 *b = v->sec;
    u32 reserved, total, first, clusters, active;
    int e = start < v->disk.sectors ? vol_load(v, start) : E_BAD_DATA;
    if (e) return e;
    if (get16(b + 510) != 0xAA55 || get16(b + 11) != SECTOR || !b[13] || b[13] & (b[13] - 1)) return E_BAD_DATA;
    for (v->shift = 0; b[13] >> v->shift != 1; ) v->shift++;
    reserved = get16(b + 14);
    v->copies = b[16];
    v->root_entries = get16(b + 17);
    total = get16(b + 19) ? get16(b + 19) : get32(b + 32);
    v->fat_sectors = get16(b + 22);
    v->wide = !v->fat_sectors;
    if (v->wide) v->fat_sectors = get32(b + 36);
    if (!reserved || v->copies < 1 || v->copies > 2 || !v->fat_sectors || v->fat_sectors > 1 << 22) return E_BAD_DATA;
    if (v->wide != !v->root_entries || v->root_entries % PER_SECTOR) return E_BAD_DATA;

    first = reserved + v->copies * v->fat_sectors;
    v->root = start + first;
    first += v->root_entries / PER_SECTOR;
    if (first >= total || first >= v->disk.sectors - start) return E_BAD_DATA;
    clusters = (total - first) >> v->shift;
    if (!v->wide && (clusters < 4085 || clusters >= 65525)) return E_BAD_DATA;       /* FAT12 or nonsense */
    clusters = MIN(clusters, (v->disk.sectors - start - first) >> v->shift);
    v->end = MIN(clusters + 2, v->fat_sectors << (v->wide ? 7 : 8));
    if (v->end < 3 || v->end > 0x0FFFFFF7) return E_BAD_DATA;
    v->fat_start = start + reserved;
    v->data_start = start + first;
    v->info_at = 0;
    if (v->wide) {
        v->root = get32(b + 44) & FAT_END;
        if (get16(b + 42) || !vol_has(v, v->root)) return E_BAD_DATA;
        active = get16(b + 40);
        if (active & 0x80) {                                /* only one copy of the FAT is in use */
            if ((active & 15) >= v->copies) return E_BAD_DATA;
            v->fat_start += (active & 15) * v->fat_sectors;
            v->copies = 1;
        }
        if (get16(b + 48) && get16(b + 48) < reserved) v->info_at = start + get16(b + 48);
    }
    b += v->wide ? 67 : 39;                                 /* serial number, behind it the name */
    v->serial = get32(b);
    memcpy(v->label, b + 4, 11);
    return 0;
}

static void read_info(struct volume *v)
{
    const u8 *s = v->sec;
    s32 clean;
    count_again(v);
    v->hint = 2;
    if (v->info_at && (vol_load(v, v->info_at) || get32(s) != 0x41615252 || get32(s + 484) != 0x61417272 || get16(s + 510) != 0xAA55)) v->info_at = 0;
    if (!v->info_at) return;
    v->info_number = get32(s + 488) != NOWHERE;
    if (vol_has(v, get32(s + 492))) v->hint = get32(s + 492);
    clean = fat_get(v, 1);                                  /* this bit is 0 if a PC has not finished its work: then we count ourselves */
    if (clean > 0 && clean & 0x08000000 && get32(s + 488) - 1 < v->end - 2) {          /* 0 is suspicious, too */
        v->free = get32(s + 488);
        v->counted = v->end;
    }
}

static int mount(struct volume *v, const struct disk *disk)
{
    u32 i;
    int e;
    memset(v, 0, sizeof *v);
    v->disk = *disk;
    v->sec_at = v->window = NOWHERE;
    v->dirty_from = WINDOW;
    e = read_boot(v, 0);                                    /* a file system without a partition table */
    for (i = 0; i < 4 && e == E_BAD_DATA; i++) {
        const u8 *p = v->sec + 446 + 16 * i;
        e = vol_load(v, 0);
        if (e) return e;
        e = get16(v->sec + 510) == 0xAA55 && p[4] && get32(p + 8) ? read_boot(v, get32(p + 8)) : E_BAD_DATA;
    }
    if (!e) read_info(v);
    return e;
}

int drive_mount(enum drive d, const struct disk *disk)
{
    struct volume *v = vol_lock(d);
    int e = E_BUSY;
    if (!v) {
        v = mem_alloc(sizeof *v);
        e = v ? mount(v, disk) : E_NO_MEMORY;
        if (!e) drives[d].v = v;
        else mem_free(v);
    }
    vol_unlock(d);
    return e;
}

static int sync_all(struct volume *v)
{
    struct file *f;
    int e = 0, r;
    for (f = v->files; f; f = f->next) {
        r = file_save(f);
        if (!e) e = r;
    }
    if (v->changed && v->info_at && v->counted == v->end && !vol_settle(v) && !write_info(v, v->free)) {
        v->info_number = true;
        v->changed = false;
    }
    r = vol_settle(v);
    return e ? e : r;
}

int drive_sync(enum drive d)
{
    struct volume *v = vol_lock(d);
    int e = v ? sync_all(v) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

void drive_unmount(enum drive d, bool gone)
{
    struct volume *v = vol_lock(d);
    struct file *f;
    struct folder *g;
    if (v) {
        if (!gone) sync_all(v);
        for (f = v->files; f; f = f->next) f->v = 0;        /* their owners still have to close them */
        for (g = v->folders; g; g = g->next) g->v = 0;
        drives[d].v = 0;
        mem_free(v);
    }
    vol_unlock(d);
}

bool drive_ready(enum drive d) { return drives[d].v; }

int drive_get_info(enum drive d, struct drive_info *out)
{
    int e;
    do {                                                    /* counting takes a second on a large card: others may work in between */
        struct volume *v = vol_lock(d);
        e = v ? count_some(v) : E_NOT_THERE;
        if (!e) {
            u32 used = file_unsaved(v);
            folder_label(v);
            out->total_kb = (v->end - 2) << v->shift >> 1;
            out->free_kb = v->free > used ? (v->free - used) << v->shift >> 1 : 0;
            out->cluster_bytes = SECTOR << v->shift;
            out->serial = v->serial;
            memcpy(out->label, v->label, sizeof out->label);
        }
        vol_unlock(d);
    } while (e > 0);
    return e;
}
