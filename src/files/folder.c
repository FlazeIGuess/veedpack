/* VeedPack: folders. An entry has 32 bytes: the short name and what belongs to it. In front of it stand the parts of the long name, the last part
   first. See fat.h */
#include "fat.h"

enum { FREE = 0xE5 };                                       /* first byte of an entry that is not in use; 0 = this one and all behind it are free */
enum { HIGHEST_NUMBER = 999999 };                           /* X~999999.JPG */

/* ---- ways through a folder ---- */

static struct place first_place(const struct volume *v, u32 folder)
{
    struct place p = { folder ? folder : v->wide ? v->root : 0, 0, 0 };
    return p;
}

/* to the next entry; 1 = done, 0 = the folder ends here and p stays */
static int forward(struct volume *v, struct place *p)
{
    u32 next = p->index + 1;
    if (next >= (p->cluster ? FOLDER_LIMIT : v->root_entries)) return 0;
    if (p->cluster && !(next & ((PER_SECTOR << v->shift) - 1))) {
        s32 c = fat_next(v, p->cluster);
        if (c <= 0) return c;
        if ((u32)c == p->mark) return E_BAD_DATA;           /* the chain runs in a circle */
        if (!(next & (next - 1))) p->mark = c;
        p->cluster = c;
    }
    p->index = next;
    return 1;
}

/* result: offset of the entry in v->sec */
static int load(struct volume *v, const struct place *p)
{
    u32 sector = p->index / PER_SECTOR;
    int e = vol_load(v, p->cluster ? vol_sector(v, p->cluster) + (sector & ((1 << v->shift) - 1)) : v->root + sector);
    return e ? e : (int)(p->index % PER_SECTOR * ENTRY);
}

/* one part of a long name; *expect: number of the part that has to come next, the parts count down to 1 */
static bool long_part(struct volume *v, const u8 *e, u32 *expect, u32 *sum)
{
    u32 n = e[0] & 0x3F, i;
    if (e[0] & 0x40 && n <= 20) {
        *expect = n;
        *sum = e[13];
        v->name[n * 13] = 0;
    }
    if (!n || n != *expect || e[13] != *sum) { *expect = 0; return false; }
    for (i = 0; i < 13; i++) v->name[(n - 1) * 13 + i] = get16(e + (i < 5 ? 1 : i < 11 ? 4 : 6) + 2 * i);
    --*expect;
    return true;
}

/* the first of `need` free entries side by side in v->sec, -1 = none. The entries from old to old_end are about to become free */
static int gap(const u8 *sec, u32 need, u32 old, u32 old_end)
{
    u32 i, n = 0;
    bool end = false;
    for (i = 0; i < PER_SECTOR; i++) {
        u32 c = sec[i * ENTRY];
        if (!c) end = true;
        n = end || c == FREE || (i >= old && i < old_end) ? n + 1 : 0;
        if (n == need) return i + 1 - need;
    }
    return -1;
}

static void start_walk(const struct volume *v, u32 folder, u32 need, struct walk *w)
{
    memset(w, 0, sizeof *w);
    w->at = first_place(v, folder);
    w->need = need;
    w->room.index = NOWHERE;
}

/* on to the next file or folder; 1 = found, 0 = there are no more. Its long name is in v->name */
static int next_entry(struct volume *v, struct walk *w)
{
    u32 expect = 0, sum = 0;
    w->count = 0;
    for (;;) {
        const u8 *e;
        int r = w->passed ? forward(v, &w->at) : 1;
        if (r <= 0) return r;
        w->passed = false;
        r = load(v, &w->at);
        if (r < 0) return r;
        e = v->sec + r;
        if (!r && w->need && w->room.index == NOWHERE) {
            r = gap(v->sec, w->need, 0, 0);
            if (r >= 0) {
                w->room = w->at;
                w->room.index += r;
            }
        }
        if (!e[0]) return 0;
        w->passed = true;
        if (e[0] != FREE && (e[11] & 0x3F) == LONG_NAME) {
            if (e[0] & 0x40) { w->start = w->at; w->count = 0; }
            if (long_part(v, e, &expect, &sum)) w->count++;
            else w->count = 0;
        } else if (e[0] == FREE || e[0] == '.' || e[11] & LABEL) {
            w->count = expect = 0;
        } else {
            if (!w->count || expect || sum != name_sum(e)) {        /* no long name, or one that belonged to something else */
                w->start = w->at;
                w->count = 0;
                v->name[0] = 0;
            }
            w->count++;
            return 1;
        }
    }
}

u8 *folder_entry(struct volume *v, const struct walk *w) { return v->sec + w->at.index % PER_SECTOR * ENTRY; }

int folder_find(struct volume *v, u32 folder, u32 need, const struct walk *except, struct walk *w)
{
    int r;
    start_walk(v, folder, need, w);
    while ((r = next_entry(v, w)) > 0) {
        u16 plain[13];
        name_from_short(folder_entry(v, w), plain);
        if (!(v->name[0] && name_same(v->wanted, v->name)) && !name_same(v->wanted, plain)) continue;
        if (!except || except->at.cluster != w->at.cluster || except->at.index != w->at.index) return 1;
    }
    return r;
}

int folder_path(struct volume *v, const char *path, u32 taboo, u32 *folder)
{
    struct walk w;
    int r = name_from_path(v, &path);
    *folder = 0;
    while (r > 0 && *path) {
        s32 c;
        r = folder_find(v, *folder, 0, 0, &w);
        if (r < 0) return r;
        if (!r || !(folder_entry(v, &w)[11] & FOLDER)) return E_NOT_THERE;
        c = folder_cluster(v, folder_entry(v, &w));
        if (c <= 0 || (u32)c == taboo) return E_BAD_DATA;
        *folder = c;
        r = name_from_path(v, &path);
    }
    return r > 0 ? 1 : r;
}

/* something that has to exist and is not the main folder; 1 = found */
static int find_path(struct volume *v, const char *path, u32 *folder, struct walk *w)
{
    int r = folder_path(v, path, 0, folder);
    if (r <= 0) return r ? r : E_BAD_DATA;
    r = folder_find(v, *folder, 0, 0, w);
    return r ? r : E_NOT_THERE;
}

/* ---- contents of an entry ---- */

s32 folder_cluster(struct volume *v, const u8 *e)
{
    u32 c = get16(e + 26) | (v->wide ? get16(e + 20) << 16 : 0);
    if (!c) return 0;
    return vol_linked(v, c) ? (s32)c : E_BAD_DATA;
}

void folder_set_cluster(u8 *e, u32 cluster)
{
    put16(e + 26, cluster);
    put16(e + 20, cluster >> 16);
}

void folder_stamp(u8 *e)
{
    struct date d;
    u32 day = 1 << 5 | 1, time = 0;                         /* 1.1.1980 if the clock has never been set */
    rtc_get(&d);
    if (d.year >= 1980 && d.year < 2108) {
        day = (d.year - 1980) << 9 | d.month << 5 | d.day;
        time = d.hour << 11 | d.minute << 5 | d.second >> 1;
    }
    put16(e + 22, time);
    put16(e + 24, day);
    put16(e + 18, day);                                     /* last access */
}

void folder_new_entry(u8 *e, u32 attributes)
{
    memset(e, 0, ENTRY);
    e[11] = attributes;
    folder_stamp(e);
    memcpy(e + 14, e + 22, 4);                              /* created = changed */
}

static void read_date(const u8 *e, struct date *d)
{
    static const u8 shift[12] = { 0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4 };                         /* of the weekday in every month */
    u32 day = get16(e + 24), time = get16(e + 22), y;
    d->year = 1980 + (day >> 9);
    d->month = MIN(MAX(day >> 5 & 15, 1), 12);
    d->day = MAX(day & 31, 1);
    d->hour = MIN(time >> 11, 23);
    d->minute = MIN(time >> 5 & 63, 59);
    d->second = MIN((time & 31) * 2, 59);
    y = d->year - (d->month < 3);
    d->weekday = (y + y / 4 - y / 100 + y / 400 + shift[d->month - 1] + d->day + 6) % 7;
}

static void describe(struct volume *v, const u8 *e, struct entry *out)
{
    u16 plain[13];
    if (!v->name[0] || !name_to_utf8(v->name, out->name, sizeof out->name)) {
        name_from_short(e, plain);
        name_to_utf8(plain, out->name, sizeof out->name);
    }
    out->folder = e[11] & FOLDER;
    out->read_only = e[11] & READ_ONLY;
    out->size = out->folder ? 0 : get32(e + 28);
    read_date(e, &out->changed);
}

/* ---- new names ---- */

u32 folder_need(const u16 *name)
{
    u8 plain[11];
    u32 n = 0;
    if (name_make_short(name, plain) == SHORT_EXACT) return 1;
    while (name[n]) n++;
    return 1 + (n + 12) / 13;
}

/* The short name for v->wanted. If it needs a number: the lowest one that is free, or above 255 the one behind the highest, so that one way
   through the folder is always enough. */
static int short_name(struct volume *v, u32 folder, u8 *entry)
{
    struct walk w;
    u32 used[8] = { 1 }, most = 0, i;
    u8 plain[11], other[11];
    int r;
    if (name_make_short(v->wanted, plain) != SHORT_NUMBER) { memcpy(entry, plain, 11); return 0; }
    start_walk(v, folder, 0, &w);
    while ((r = next_entry(v, &w)) > 0) {
        const u8 *e = folder_entry(v, &w);
        i = name_get_number(e);
        if (!i || i > HIGHEST_NUMBER) continue;
        name_number(plain, i, other);
        if (memcmp(other, e, 11)) continue;
        most = MAX(most, i);
        if (i < 256) used[i / 32] |= 1u << i % 32;
    }
    if (r < 0) return r;
    for (i = 0; i < 256 && used[i / 32] >> i % 32 & 1; i++) { }
    if (i == 256) i = most + 1;
    if (i > HIGHEST_NUMBER) return E_FULL;
    name_number(plain, i, entry);
    return 0;
}

/* part i of the `need` entries for v->wanted; the last one is the entry itself */
static void make_part(const struct volume *v, u8 *to, u32 i, u32 need, const u8 *entry)
{
    u32 part = need - 1 - i, k, c = 1;
    const u16 *name;
    if (!part) { memcpy(to, entry, ENTRY); return; }
    memset(to, 0, ENTRY);
    to[0] = part | (i ? 0 : 0x40);
    to[11] = LONG_NAME;
    to[13] = name_sum(entry);
    name = v->wanted + (part - 1) * 13;
    for (k = 0; k < 13; k++) {
        c = c && c != 0xFFFF ? name[k] : 0xFFFF;            /* the name, a 0, then only 0xFFFF */
        put16(to + (k < 5 ? 1 : k < 11 ? 4 : 6) + 2 * k, c);
    }
}

/* The sector behind that of p has to begin with the end mark. Nobody promises that it does so already. */
static int mark_next_sector(struct volume *v, struct place p)
{
    int r;
    p.index |= PER_SECTOR - 1;
    r = forward(v, &p);
    if (r <= 0) return r;
    r = load(v, &p);
    if (r < 0 || !v->sec[r]) return MIN(r, 0);
    v->sec[r] = 0;
    r = vol_store(v);
    return r ? r : vol_settle(v);
}

/* Writes the parts from `from` to `to` of a new name to the place p, all in one sector. hidden: the sector is behind the end mark, so what stands
   there is rubbish that must not come back to life; old: something in the same sector that disappears with it */
static int put_parts(struct volume *v, struct place p, u32 from, u32 to, u32 need, const u8 *entry, bool hidden, const struct walk *old)
{
    u32 at = p.index % PER_SECTOR, behind = at + to - from, end, i;
    int r = load(v, &p);
    if (r < 0) return r;
    for (end = 0; !hidden && end < PER_SECTOR && v->sec[end * ENTRY]; end++) { }
    if (end < behind && behind == PER_SECTOR && to == need) {       /* the end mark was in this sector and is about to disappear */
        r = mark_next_sector(v, p);
        if (!r) r = load(v, &p);
        if (r < 0) return r;
    }
    if (hidden) memset(v->sec, 0, SECTOR);
    if (old) for (i = 0; i < old->count; i++) v->sec[(old->start.index + i) % PER_SECTOR * ENTRY] = FREE;
    for (i = from; i < to; i++) make_part(v, v->sec + (at + i - from) * ENTRY, i, need, entry);
    if (end < behind && behind < PER_SECTOR) v->sec[behind * ENTRY] = 0;
    return vol_store(v);
}

/* A new cluster behind the last one of the folder: first its content (parts of a new name, zeros), then the folder gets longer.
   p moves from the last entry to the first new one. 1 = done */
static int add_cluster(struct volume *v, struct place *p, u32 need, const u8 *entry)
{
    struct piece c;
    u32 i;
    int e = p->cluster && p->index + 1 < FOLDER_LIMIT ? fat_search(v, 1, &c) : E_FULL;
    if (e) return e;
    memset(v->sec, 0, SECTOR);
    for (i = 0; i < need; i++) make_part(v, v->sec + i * ENTRY, i, need, entry);
    v->sec_at = vol_sector(v, c.start);
    e = vol_store(v);
    if (!e) e = vol_wipe(v, vol_sector(v, c.start) + 1, (1 << v->shift) - 1);
    if (!e) e = vol_settle(v);
    if (!e) e = fat_set(v, c.start, FAT_END);
    if (!e && fat_sector(v, c.start) != fat_sector(v, p->cluster)) {
        e = fat_save(v);
        if (!e) e = vol_settle(v);
    }
    if (!e) e = fat_set(v, p->cluster, c.start);
    if (!e) e = fat_save(v);
    if (e) return e;
    p->cluster = c.start;
    p->index++;
    return 1;
}

/* the first entry of the next sector; 1 = done */
static int next_sector(struct volume *v, struct place *p)
{
    int r;
    p->index |= PER_SECTOR - 1;
    r = forward(v, p);
    return r ? r : add_cluster(v, p, 0, 0);
}

/* If no sector had a gap that is large enough, the new name begins in the sector behind the last one. With `entry` the name is written at once if
   the folder needs a new cluster for it. 1 = written, 0 = there is room now */
static int make_room(struct volume *v, struct walk *w, const u8 *entry)
{
    struct place p = w->at;
    int r;
    if (w->room.index != NOWHERE) return 0;
    p.index |= PER_SECTOR - 1;
    r = forward(v, &p);
    if (!r && entry && w->need <= PER_SECTOR) {
        r = add_cluster(v, &p, w->need, entry);
        w->room = p;
        return r;
    }
    if (!r) r = add_cluster(v, &p, 0, 0);
    w->room = p;
    if (r > 0 && w->need > PER_SECTOR) r = next_sector(v, &p);
    return MIN(r, 0);
}

/* Writes the name into the room. w->at becomes the place of the entry. */
static int put_name(struct volume *v, struct walk *w, const u8 *entry, bool written)
{
    struct place end = w->at, p = w->room;
    bool new_sector = p.index > end.index && !w->passed;    /* then the end mark is still in front of the new name and hides it */
    int e = 0;
    w->at = p;
    w->at.index += w->need - 1;
    if (w->need > PER_SECTOR) {                             /* it stays invisible until both sectors are there, whichever comes first */
        e = next_sector(v, &p);
        if (e < 0) return e;
        w->at = p;
        w->at.index += w->need - PER_SECTOR - 1;
        e = put_parts(v, p, PER_SECTOR, w->need, w->need, entry, new_sector, 0);
    }
    if (!e && !written) e = put_parts(v, w->room, 0, MIN(w->need, PER_SECTOR), w->need, entry, new_sector, 0);
    if (e || !new_sector) return e;
    e = vol_settle(v);
    if (!e) e = MIN(load(v, &end), 0);
    if (e) return e;
    do v->sec[end.index % PER_SECTOR * ENTRY] = FREE; while (++end.index % PER_SECTOR);
    return vol_store(v);
}

int folder_create(struct volume *v, u32 folder, struct walk *w, u8 *entry)
{
    int e = vol_change(v);
    if (!e) e = short_name(v, folder, entry);
    if (!e) e = make_room(v, w, entry);
    if (e >= 0) e = put_name(v, w, entry, e);
    if (!e) e = load(v, &w->at);                            /* for the caller: where it is */
    return MIN(e, 0);
}

/* The entry disappears together with its long name. If they stand in two sectors, the one with the entry is the first to go. */
static int erase(struct volume *v, const struct walk *w)
{
    u32 left = w->count, i;
    while (left) {
        struct place p = w->start;
        int r;
        for (i = 1; i < left; i++) {
            r = forward(v, &p);
            if (r <= 0) return r ? r : E_BAD_DATA;
        }
        r = load(v, &p);
        if (r < 0) return r;
        for (; left && r >= 0; left--, r -= ENTRY) v->sec[r] = FREE;
        r = vol_store(v);
        if (!r && left) r = vol_settle(v);
        if (r) return r;
    }
    return 0;
}

/* Is what stands in v->sec at this entry open somewhere? */
static bool in_use(const struct volume *v, const u8 *e, s32 cluster)
{
    const struct file *f;
    const struct folder *g;
    for (f = v->files; f; f = f->next) if (f->entry_at == v->sec_at && f->entry_offset == (u32)(e - v->sec)) return true;
    for (g = v->folders; g; g = g->next) if (cluster > 0 && g->first == (u32)cluster) return true;
    return false;
}

/* ---- what can be done with paths ---- */

static int make(struct volume *v, const char *path)
{
    static const char dots[23] = ".          ..         ";
    struct walk w;
    struct piece c;
    u32 folder;
    u8 entry[ENTRY];
    int e = folder_path(v, path, 0, &folder);
    if (e <= 0) return e;                                   /* the main folder is always there */
    e = folder_find(v, folder, folder_need(v->wanted), 0, &w);
    if (e < 0) return e;
    if (e) return folder_entry(v, &w)[11] & FOLDER ? 0 : E_BAD_DATA;
    if (!name_allowed(v->wanted)) return E_BAD_DATA;
    e = vol_change(v);
    if (!e) e = fat_search(v, 1, &c);
    if (e) return e;
    folder_new_entry(entry, FOLDER);
    memset(v->sec, 0, SECTOR);
    memcpy(v->sec, entry, ENTRY);
    memcpy(v->sec, dots, 11);
    folder_set_cluster(v->sec, c.start);
    memcpy(v->sec + ENTRY, entry, ENTRY);
    memcpy(v->sec + ENTRY, dots + 11, 11);
    folder_set_cluster(v->sec + ENTRY, folder);
    v->sec_at = vol_sector(v, c.start);
    e = vol_store(v);
    if (!e) e = vol_wipe(v, vol_sector(v, c.start) + 1, (1 << v->shift) - 1);
    if (!e) e = fat_set(v, c.start, FAT_END);
    if (!e) e = fat_save(v);
    if (!e) e = vol_settle(v);
    if (e) return e;
    folder_set_cluster(entry, c.start);
    e = folder_create(v, folder, &w, entry);
    if (e == E_FULL) fat_give_back(v, c.start);             /* after other errors nobody knows whether the name is on the medium: better a lost cluster */
    return e ? e : vol_settle(v);
}

static int remove(struct volume *v, const char *path)
{
    struct walk w;
    u32 folder;
    s32 cluster;
    u8 *entry;
    int e = find_path(v, path, &folder, &w);
    if (e < 0) return e;
    entry = folder_entry(v, &w);
    cluster = folder_cluster(v, entry);
    if (entry[11] & READ_ONLY || in_use(v, entry, cluster)) return E_BUSY;
    if (entry[11] & FOLDER && cluster > 0) {
        struct walk inside;
        start_walk(v, cluster, 0, &inside);
        e = next_entry(v, &inside);
        if (e) return e < 0 ? e : E_BUSY;                   /* it is not empty */
    }
    e = vol_change(v);
    if (!e) e = erase(v, &w);
    if (!e) e = vol_settle(v);
    if (!e && cluster > 0) e = fat_give_back(v, cluster);
    if (!e) e = vol_settle(v);
    return e;
}

/* The new name gets into the sector of the old one, if there is room: then one write changes everything and a power failure cannot lose the file.
   1 = done */
static int rename_here(struct volume *v, const struct walk *old, u32 need, const u8 *entry)
{
    struct place p = old->at;
    u32 from = old->start.index % PER_SECTOR;
    int r;
    if (old->start.index / PER_SECTOR != p.index / PER_SECTOR || need > PER_SECTOR) return 0;
    r = load(v, &p);
    if (r < 0) return r;
    r = gap(v->sec, need, from, from + old->count);
    if (r < 0) return 0;
    p.index = p.index / PER_SECTOR * PER_SECTOR + r;
    r = put_parts(v, p, 0, need, need, entry, false, old);
    return r ? r : 1;
}

static void set_parent(struct volume *v, u32 folder, u32 parent)
{
    if (vol_load(v, vol_sector(v, folder)) || memcmp(v->sec + ENTRY, "..         ", 11)) return;          /* no reason to stop half way */
    folder_set_cluster(v->sec + ENTRY, parent);
    vol_store(v);
}

/* Between two sectors there is a moment in which the file has either two names or none. Two names for the same clusters are dangerous: whoever
   removes one of them later destroys the other one. So the old one goes first, but only when everything is ready for the new one. */
static int rename_across(struct volume *v, const struct walk *old, struct walk *w, const u8 *entry, u32 moved, u32 parent)
{
    int e = make_room(v, w, 0);
    if (!e) e = erase(v, old);
    if (!e) e = vol_settle(v);
    if (!e && moved) {
        set_parent(v, moved, parent);
        e = vol_settle(v);
    }
    return e ? e : put_name(v, w, entry, false);
}

static int rename(struct volume *v, const char *from, const char *to)
{
    struct walk old, w;
    u32 folder, target;
    s32 cluster;
    u8 entry[ENTRY];
    int e = find_path(v, from, &folder, &old);
    if (e < 0) return e;
    memcpy(entry, folder_entry(v, &old), ENTRY);
    cluster = folder_cluster(v, entry);
    if (in_use(v, folder_entry(v, &old), cluster)) return E_BUSY;
    if (!(entry[11] & FOLDER)) cluster = 0;
    else if (cluster <= 0) return E_BAD_DATA;
    e = folder_path(v, to, cluster, &target);               /* a folder cannot move into itself */
    if (e <= 0) return e ? e : E_BAD_DATA;
    if (!name_allowed(v->wanted)) return E_BAD_DATA;
    e = folder_find(v, target, folder_need(v->wanted), &old, &w);
    if (e) return e < 0 ? e : E_BUSY;
    e = vol_change(v);
    if (!e) e = short_name(v, target, entry);
    if (e) return e;
    entry[12] = 0;                                          /* small letters now stand in the long name */
    e = folder == target ? rename_here(v, &old, w.need, entry) : 0;
    if (!e) e = rename_across(v, &old, &w, entry, folder == target ? 0 : cluster, target);
    return e < 0 ? e : vol_settle(v);
}

static int protect(struct volume *v, const char *path, bool on)
{
    struct walk w;
    u32 folder;
    u8 *entry;
    int e = find_path(v, path, &folder, &w);
    if (e < 0) return e;
    entry = folder_entry(v, &w);
    if (!(entry[11] & READ_ONLY) == !on) return 0;
    entry[11] ^= READ_ONLY;
    e = vol_store(v);
    return e ? e : vol_settle(v);
}

static int info(struct volume *v, const char *path, struct entry *out)
{
    struct walk w;
    u32 folder;
    int e = folder_path(v, path, 0, &folder);
    if (e < 0) return e;
    if (!e) {                                               /* the main folder has no entry anywhere */
        memset(out, 0, sizeof *out);
        out->folder = true;
        return 0;
    }
    e = folder_find(v, folder, 0, 0, &w);
    if (e <= 0) return e ? e : E_NOT_THERE;
    describe(v, folder_entry(v, &w), out);
    return 0;
}

int folder_make(const char *path)
{
    int d = vol_drive(&path), e;
    struct volume *v;
    if (d < 0) return d;
    v = vol_lock(d);
    e = v ? make(v, path) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

int file_remove(const char *path)
{
    int d = vol_drive(&path), e;
    struct volume *v;
    if (d < 0) return d;
    v = vol_lock(d);
    e = v ? remove(v, path) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

int file_rename(const char *from, const char *to)
{
    int d = vol_drive(&from), e;
    struct volume *v;
    if (d < 0) return d;
    if (vol_drive(&to) != d) return E_BAD_DATA;
    v = vol_lock(d);
    e = v ? rename(v, from, to) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

int file_protect(const char *path, bool on)
{
    int d = vol_drive(&path), e;
    struct volume *v;
    if (d < 0) return d;
    v = vol_lock(d);
    e = v ? protect(v, path, on) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

int file_info(const char *path, struct entry *out)
{
    int d = vol_drive(&path), e;
    struct volume *v;
    if (d < 0) return d;
    v = vol_lock(d);
    e = v ? info(v, path, out) : E_NOT_THERE;
    vol_unlock(d);
    return e;
}

/* ---- lists ---- */

static int open_folder(struct volume *v, struct folder *f, const char *path)
{
    struct walk w;
    s32 cluster = 0;
    u32 folder;
    int e = folder_path(v, path, 0, &folder);
    if (e > 0) {
        e = folder_find(v, folder, 0, 0, &w);
        if (e < 0) return e;
        if (!e || !(folder_entry(v, &w)[11] & FOLDER)) return E_NOT_THERE;
        cluster = folder_cluster(v, folder_entry(v, &w));
        if (cluster <= 0) return E_BAD_DATA;
    }
    if (e < 0) return e;
    f->v = v;
    f->first = cluster;
    start_walk(v, cluster, 0, &f->walk);
    f->next = v->folders;
    v->folders = f;
    return 0;
}

int folder_open(struct folder **out, const char *path)
{
    struct folder *f;
    int d = vol_drive(&path), e;
    struct volume *v;
    if (d < 0) return d;
    f = mem_alloc(sizeof *f);
    if (!f) return E_NO_MEMORY;
    f->d = d;
    v = vol_lock(d);
    e = v ? open_folder(v, f, path) : E_NOT_THERE;
    vol_unlock(d);
    if (e) mem_free(f);
    else *out = f;
    return e;
}

int folder_next(struct folder *f, struct entry *out)
{
    int e;
    vol_lock(f->d);
    e = f->v ? next_entry(f->v, &f->walk) : E_NOT_THERE;
    if (e > 0) describe(f->v, folder_entry(f->v, &f->walk), out);
    vol_unlock(f->d);
    return e;
}

void folder_close(struct folder *f)
{
    vol_lock(f->d);
    if (f->v) {
        struct folder **p = &f->v->folders;
        while (*p != f) p = &(*p)->next;
        *p = f->next;
    }
    vol_unlock(f->d);
    mem_free(f);
}

/* The name of the drive stands in an entry of the main folder; the one in the boot sector is often out of date. */
void folder_label(struct volume *v)
{
    struct place p = first_place(v, 0);
    u32 i;
    int r = 1;
    if (v->label_known) return;
    while (r > 0) {
        const u8 *e;
        r = load(v, &p);
        if (r < 0) break;
        e = v->sec + r;
        if (e[0] && e[0] != FREE && (e[11] & (LABEL | FOLDER)) == LABEL && (e[11] & 0x3F) != LONG_NAME) { memcpy(v->label, e, 11); break; }
        r = e[0] ? forward(v, &p) : 0;
    }
    if (!memcmp(v->label, "NO NAME    ", 11)) memset(v->label, 0, 11);
    for (i = 0; i < 11; i++) if (v->label[i] && (v->label[i] < ' ' || v->label[i] > '~')) v->label[i] = '?';
    while (i && (v->label[i - 1] == ' ' || !v->label[i - 1])) v->label[--i] = 0;
    v->label_known = true;
}
