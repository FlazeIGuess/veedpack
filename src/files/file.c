/* VeedPack: open files. See fat.h */
#include "fat.h"

static u32 clusters(const struct volume *v, u32 bytes) { return bytes ? ((bytes - 1) >> (9 + v->shift)) + 1 : 0; }

static u32 claimed(const struct file *f)
{
    u32 i, n = 0;
    for (i = 0; i < f->pieces; i++) n += f->piece[i].count;
    return n;
}

u32 file_unsaved(const struct volume *v)
{
    const struct file *f;
    u32 n = 0;
    for (f = v->files; f; f = f->next) if (clusters(v, f->size) > f->linked) n += clusters(v, f->size) - f->linked;
    return n;
}

/* the cluster with the position `index` in the file */
static s32 cluster_at(struct file *f, u32 index)
{
    struct piece *r = &f->run;
    u32 mark = 0, steps = 0, turn = 1;
    if (index >= f->linked) {
        const struct piece *p;
        index -= f->linked;
        for (p = f->piece; p < f->piece + f->pieces; index -= p->count, p++) if (index < p->count) return p->start + index;
        return E_BAD_DATA;
    }
    if (!r->count || index < f->run_index) {                /* chains only lead forward */
        f->run_index = 0;
        r->start = f->first;
        r->count = 1;
    }
    while (index - f->run_index >= r->count) {
        u32 last = r->start + r->count - 1;
        s32 next = fat_next(f->v, last);
        if (next < 0) return next;
        if (!next || (u32)next == mark) return E_BAD_DATA;  /* shorter than the file, or it runs in a circle */
        if (++steps == turn) { mark = next; turn *= 2; }
        if ((u32)next == last + 1) { r->count++; continue; }
        f->run_index += r->count;
        r->start = next;
        r->count = 1;
    }
    return r->start + index - f->run_index;
}

/* 0 = the file has no cluster yet */
static s32 last_cluster(struct file *f)
{
    const struct piece *p = f->piece + f->pieces - 1;
    if (f->pieces) return p->start + p->count - 1;
    return f->linked ? cluster_at(f, f->linked - 1) : 0;
}

/* ---- room for new data ---- */

/* Puts the first `count` claimed clusters into the FAT, behind the chain that is there already. */
static int link(struct file *f, u32 count)
{
    struct volume *v = f->v;
    s32 tail = f->linked ? cluster_at(f, f->linked - 1) : 0;
    u32 first = f->piece[0].start, last = 0, left = count, c, n;
    const struct piece *p;
    int e = tail < 0 ? tail : vol_change(v);
    for (p = f->piece; left && !e; p++)
        for (c = p->start; c < p->start + p->count && left && !e; c++, left--) {
            if (last) e = fat_set(v, last, c);
            last = c;
        }
    if (!e) e = fat_set(v, last, FAT_END);
    if (!e && tail) {                                       /* the old chain must never point to something that is not on the medium yet */
        bool one_write = count <= f->piece[0].count && fat_sector(v, tail) == fat_sector(v, first) && fat_sector(v, tail) == fat_sector(v, last);
        if (!one_write) e = fat_save(v);
        if (!one_write && !e) e = vol_settle(v);
        if (!e) e = fat_set(v, tail, first);
    }
    if (!e) e = fat_save(v);
    if (e) return e;
    if (!tail) f->first = first;
    f->linked += count;
    for (left = count; left; left -= n) {
        n = MIN(left, f->piece[0].count);
        f->piece[0].start += n;
        f->piece[0].count -= n;
        if (!f->piece[0].count) memmove(f->piece, f->piece + 1, --f->pieces * sizeof *f->piece);
    }
    return 0;
}

/* shortens the chain to `keep` clusters: necessary when room was found for a part of the data only */
static int cut(struct file *f, u32 keep)
{
    struct volume *v = f->v;
    s32 last = keep ? cluster_at(f, keep - 1) : 0, rest = last > 0 ? fat_next(v, last) : (s32)f->first;
    int e = last < 0 ? last : rest < 0 ? rest : vol_change(v);
    if (!e && keep) {
        e = fat_set(v, last, FAT_END);
        if (!e) e = fat_save(v);
        if (!e) e = vol_settle(v);
    }
    if (e) return e;
    if (!keep) f->first = 0;
    f->linked = keep;
    f->run.count = 0;
    f->buf_at = NOWHERE;                                    /* perhaps it was one of the sectors behind the end */
    return fat_give_back(v, rest);
}

/* only the first `keep` of the claimed clusters stay claimed */
static void release(struct file *f, u32 keep)
{
    u32 i;
    for (i = 0; i < f->pieces && keep; i++) {
        f->piece[i].count = MIN(f->piece[i].count, keep);
        keep -= f->piece[i].count;
    }
    f->pieces = i;
}

/* claims `want` more clusters, if possible right behind the last one */
static int grow(struct file *f, u32 want)
{
    struct volume *v = f->v;
    while (want) {
        struct piece p;
        s32 last = last_cluster(f);
        int e = last < 0 ? last : 0;
        if (last > 0) e = fat_find(v, last + 1, MIN((u32)last + 2, v->end), 1, &p);             /* is the next one free? */
        if (e > 0) e = fat_find(v, last + 1, v->end, want, &p);
        if (!e) e = fat_search(v, want, &p);
        if (e < 0) return e;
        want -= p.count;
        if (f->pieces && p.start == (u32)last + 1) { f->piece[f->pieces - 1].count += p.count; continue; }
        if (f->pieces == PIECES) {
            e = link(f, claimed(f));
            if (e) return e;
        }
        f->piece[f->pieces++] = p;
    }
    return 0;
}

/* claims `want` clusters in one piece, or else in the largest pieces that exist */
static int claim_best(struct file *f, u32 want)
{
    struct volume *v = f->v;
    struct piece best[PIECES], p;
    u32 from = v->hint, at, total, n, i;
    int e;
    for (;;) {                                              /* first behind the hint, that is faster on a full card; then everywhere */
        total = n = 0;
        for (at = from; (e = fat_find(v, at, v->end, want, &p)) > 0; at = p.start + p.count) {
            if (p.count == want) {
                f->piece[0] = p;
                f->pieces = 1;
                v->hint = p.start + want < v->end ? p.start + want : 2;
                return 0;
            }
            total += p.count;
            if (n < PIECES) n++;
            else if (best[n - 1].count >= p.count) continue;
            for (i = n - 1; i && best[i - 1].count < p.count; i--) best[i] = best[i - 1];
            best[i] = p;
        }
        if (e < 0) return e;
        if (from == 2) break;
        from = 2;
    }
    if (total < want) return E_FULL;
    for (i = 0; i < n; i++) f->piece[i] = best[i];
    f->pieces = n;
    release(f, want);                                       /* more than PIECES pieces: the rest is searched when it is needed */
    return 0;
}

/* ---- data ---- */

static int save_buf(struct file *f)
{
    int e = f->buf_dirty ? f->v->disk.write(f->buf_at, f->buf, 1) : 0;
    if (!e) f->buf_dirty = false;
    return e;
}

/* fresh: the old content of the sector is not needed */
static int load_buf(struct file *f, u32 sector, bool fresh)
{
    int e;
    if (f->buf_at == sector) return 0;
    e = save_buf(f);
    if (e) return e;
    f->buf_at = NOWHERE;
    if (fresh) memset(f->buf, 0, SECTOR);
    else e = f->v->disk.read(sector, f->buf, 1);
    if (!e) f->buf_at = sector;
    return e;
}

/* where the position is on the disk. Result: number of sectors that lie side by side from there on, at most `most` */
static int locate(struct file *f, u32 most, u32 *sector)
{
    u32 shift = f->v->shift, index = f->pos >> (9 + shift), inside = f->pos / SECTOR & ((1 << shift) - 1), n = (1 << shift) - inside;
    s32 c = cluster_at(f, index);
    if (c < 0) return c;
    *sector = vol_sector(f->v, c) + inside;
    while (n < most && cluster_at(f, ++index) == ++c) n += 1 << shift;
    return MIN(n, most);
}

/* Moves data and the position. Whole sectors go directly between the disk and the memory of the caller. */
static int transfer(struct file *f, u8 *data, u32 bytes, bool write)
{
    struct disk *disk = &f->v->disk;
    while (bytes) {
        u32 offset = f->pos % SECTOR, sector, n;
        bool direct = !offset && bytes >= SECTOR && !((u32)data & 3);
        int r = locate(f, direct ? MIN(bytes / SECTOR, TRANSFER) : 1, &sector);
        if (r < 0) return r;
        if (direct) {
            n = r * SECTOR;
            if (write && f->buf_at - sector < (u32)r) { f->buf_at = NOWHERE; f->buf_dirty = false; }
            r = save_buf(f);
            if (!r) r = write ? disk->write(sector, data, n / SECTOR) : disk->read(sector, data, n / SECTOR);
        } else {
            n = MIN(SECTOR - offset, bytes);
            r = load_buf(f, sector, write && (n == SECTOR || f->pos - offset >= f->size));
            if (!r && write) { memcpy(f->buf + offset, data, n); f->buf_dirty = true; }
            else if (!r) memcpy(data, f->buf + offset, n);
        }
        if (r) return r;
        data += n;
        f->pos += n;
        bytes -= n;
    }
    return 0;
}

/* zeros from the end of the file to its position */
static int fill_gap(struct file *f)
{
    u32 to = f->pos, room = 32768;
    u8 *zeros;
    int e = 0;
    while (!(zeros = mem_alloc(room))) {
        room /= 2;
        if (room < SECTOR) return E_NO_MEMORY;
    }
    memset(zeros, 0, room);
    f->pos = f->size;
    while (f->pos < to && !e) {
        u32 n = MIN(to - f->pos, f->pos % SECTOR ? SECTOR - f->pos % SECTOR : room);
        e = transfer(f, zeros, n, true);
        if (!e) f->size = f->pos;
    }
    mem_free(zeros);
    return e;
}

static int write_file(struct file *f, const void *from, u32 bytes)
{
    struct volume *v = f->v;
    u32 pos = f->pos, size = f->size, end = pos + bytes, need, have = f->linked + claimed(f);
    int e = v->failed;
    if (e || !bytes) return e;
    if (end < pos) return E_FULL;                           /* a file ends at 4 GB */
    need = clusters(v, MAX(end, size));
    f->changed = true;
    if (need > have) {
        e = grow(f, need - have);
        if (e) {
            release(f, have > f->linked ? have - f->linked : 0);
            return e;
        }
    }
    if (pos > size) e = fill_gap(f);
    if (!e) e = transfer(f, (u8 *)from, bytes, true);
    f->pos = e ? pos : end;                                 /* all or nothing */
    f->size = e ? size : MAX(size, end);
    return e ? e : (int)bytes;
}

/* ---- interface ---- */

/* the lock is taken in any case */
static int enter(struct file *f, u32 mode)
{
    vol_lock(f->d);
    return !f->v ? E_NOT_THERE : (f->mode & mode) == mode ? 0 : E_BAD_DATA;
}

static int leave(struct file *f, int result)
{
    vol_unlock(f->d);
    return result;
}

int file_read(struct file *f, void *to, u32 bytes)
{
    int e = enter(f, FILE_READ);
    u32 pos = f->pos;
    if (e) return leave(f, e);
    bytes = pos < f->size ? MIN(bytes, f->size - pos) : 0;
    e = transfer(f, to, bytes, false);
    if (e) f->pos = pos;
    return leave(f, e ? e : (int)bytes);
}

int file_write(struct file *f, const void *from, u32 bytes)
{
    int e = enter(f, FILE_WRITE);
    return leave(f, e ? e : write_file(f, from, bytes));
}

int file_seek(struct file *f, u32 position)
{
    int e = enter(f, 0);
    if (!e && position > f->size && !(f->mode & FILE_WRITE)) e = E_BAD_DATA;
    if (!e) f->pos = position;
    return leave(f, e);
}

u32 file_tell(const struct file *f) { return f->pos; }
u32 file_size(const struct file *f) { return f->size; }

int file_save(struct file *f)
{
    struct volume *v = f->v;
    u32 need = clusters(v, f->size);
    int e = v->failed;
    if (!f->changed) return 0;
    if (!e) e = save_buf(f);
    if (!e && need > f->linked) e = link(f, need - f->linked);
    if (!e && need < f->linked) e = cut(f, need);
    if (!e) e = vol_settle(v);                              /* data and chain have to be there before the size says so */
    if (!e) e = vol_load(v, f->entry_at);
    if (e) return e;
    folder_set_cluster(v->sec + f->entry_offset, f->first);
    put32(v->sec + f->entry_offset + 28, f->size);
    folder_stamp(v->sec + f->entry_offset);
    v->sec[f->entry_offset + 11] |= ARCHIVE;
    e = vol_store(v);
    if (!e) e = vol_settle(v);
    if (!e) f->changed = false;
    return e;
}

int file_sync(struct file *f)
{
    int e = enter(f, 0);
    return leave(f, e ? e : file_save(f));
}

static int reserve(struct file *f, u32 bytes)
{
    u32 total = f->size + bytes < bytes ? 0xFFFFFFFF : f->size + bytes, need = clusters(f->v, total);
    int e;
    if (need <= f->linked + claimed(f)) return 0;
    e = file_save(f);                                       /* now no claimed cluster is in use */
    if (e) return e;
    release(f, 0);
    return claim_best(f, need - f->linked);
}

int file_reserve(struct file *f, u32 bytes)
{
    int e = enter(f, FILE_WRITE);
    return leave(f, e ? e : reserve(f, bytes));
}

/* 0 bytes: first the entry, then the clusters */
static int empty(struct file *f, u32 first)
{
    struct volume *v = f->v;
    int e = vol_change(v);
    if (!e) e = vol_load(v, f->entry_at);
    if (e) return e;
    folder_set_cluster(v->sec + f->entry_offset, 0);
    put32(v->sec + f->entry_offset + 28, 0);
    folder_stamp(v->sec + f->entry_offset);
    e = vol_store(v);
    if (!e) e = vol_settle(v);
    if (!e) e = fat_give_back(v, first);
    f->size = 0;
    return e;
}

static int open_file(struct volume *v, struct file *f, const char *path)
{
    struct walk w;
    struct file *g;
    u32 folder;
    s32 cluster;
    u8 *entry;
    int e = folder_path(v, path, 0, &folder);
    if (e <= 0) return e ? e : E_BAD_DATA;
    e = folder_find(v, folder, f->mode & FILE_CREATE ? folder_need(v->wanted) : 0, 0, &w);
    if (e < 0) return e;
    if (!e) {
        u8 fresh[ENTRY];
        if (!(f->mode & FILE_CREATE)) return E_NOT_THERE;
        if (!name_allowed(v->wanted)) return E_BAD_DATA;
        folder_new_entry(fresh, ARCHIVE);
        e = folder_create(v, folder, &w, fresh);
        if (!e) e = vol_settle(v);
        if (e) return e;
    }
    entry = folder_entry(v, &w);
    if (entry[11] & FOLDER) return E_BAD_DATA;
    if (entry[11] & READ_ONLY && f->mode & FILE_WRITE) return E_BUSY;
    f->entry_at = v->sec_at;
    f->entry_offset = entry - v->sec;
    for (g = v->files; g; g = g->next)                      /* many may read or one may write */
        if (g->entry_at == f->entry_at && g->entry_offset == f->entry_offset && (g->mode | f->mode) & FILE_WRITE) return E_BUSY;
    f->v = v;
    f->size = get32(entry + 28);
    cluster = folder_cluster(v, entry);
    if ((f->mode & FILE_EMPTY && f->size) || (f->mode & FILE_WRITE && !f->size && cluster)) {
        e = empty(f, cluster > 0 ? cluster : 0);
        if (e) return e;
    }
    if (f->size) {
        f->first = cluster;
        f->linked = clusters(v, f->size);
        if (cluster <= 0 || f->linked > v->end - 2) return E_BAD_DATA;
    }
    if (f->mode & FILE_APPEND) f->pos = f->size;
    f->next = v->files;
    v->files = f;
    return 0;
}

int file_open(struct file **out, const char *path, u32 mode)
{
    struct file *f;
    struct volume *v;
    int d = vol_drive(&path), e;
    if (d < 0) return d;
    f = mem_alloc(sizeof *f);
    if (!f) return E_NO_MEMORY;
    memset(f, 0, sizeof *f);
    f->d = d;
    f->mode = mode & (FILE_CREATE | FILE_EMPTY | FILE_APPEND) ? mode | FILE_WRITE : mode;
    f->buf_at = NOWHERE;
    v = vol_lock(d);
    e = v ? open_file(v, f, path) : E_NOT_THERE;
    vol_unlock(d);
    if (e) mem_free(f);
    else *out = f;
    return e;
}

int file_close(struct file *f)
{
    int e = enter(f, 0);
    if (!e) {
        struct file **p = &f->v->files;
        e = file_save(f);
        while (*p != f) p = &(*p)->next;
        *p = f->next;
    } else if (!f->changed) e = 0;                          /* the drive is gone, but nothing is missing */
    leave(f, e);
    mem_free(f);
    return e;
}
