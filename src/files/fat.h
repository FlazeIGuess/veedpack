/* VeedPack: inside of the file system. Only the files of this folder use this.
 *
 * volume.c  mounting, FAT, free space        folder.c  folders and what stands in them
 * names.c   long and short names             file.c    open files
 * format.c  a new file system
 *
 * The order of the writes decides what a power failure can do. The rules:
 * 1. Clusters for an open file are only claimed in memory (struct file, piece). They get their chain in the FAT when the file is saved:
 *    first the new chain, then its connection to the old one, then the size in the folder.
 * 2. Clusters are given back after the last thing that pointed to them has disappeared from the medium.
 * 3. A name and its long entries stand in one sector, so that they appear and disappear at once.
 *
 * What files.h leaves open:
 * E_BUSY      also: somebody else writes to this file, or reads it and we want to write; the new name exists already; the folder is not empty
 * E_BAD_DATA  also: a path or name that is not allowed, a folder instead of a file, a file that was opened for something else
 * E_FULL      also: the main folder of FAT16 is full, a file would get larger than 4 GB
 * file_reserve counts from the end of the file. Without a piece that is large enough it takes the largest ones that there are.
 * A gap behind the end of a file is filled with 0 by the next file_write, not by file_seek.
 * Only whole sectors from or to an address that can be divided by 4 go directly between the disk and the caller.
 */
#ifndef VEEDPACK_FAT_H
#define VEEDPACK_FAT_H
#include "files.h"

enum { SECTOR = 512, WINDOW = 4, ENTRY = 32, PER_SECTOR = SECTOR / ENTRY, PIECES = 8, TRANSFER = 256, NAME_UNITS = 255, FOLDER_LIMIT = 65536 };
enum { READ_ONLY = 1, LABEL = 8, FOLDER = 16, ARCHIVE = 32, LONG_NAME = 15 };                   /* attributes, byte 11 of an entry */
#define NOWHERE 0xFFFFFFFFu
#define FAT_END 0x0FFFFFFFu

struct piece { u32 start, count; };                         /* clusters side by side */

struct volume {                                             /* a mounted drive. The buffers come first: mem_alloc aligns to 32 bytes */
    union { u8 b[WINDOW * SECTOR]; u16 h[WINDOW * SECTOR / 2]; u32 w[WINDOW * SECTOR / 4]; } fat;           /* a few sectors of the FAT */
    u8 sec[SECTOR];                                         /* one sector of a folder */
    u16 wanted[NAME_UNITS + 1];                             /* the name that we look for or want to create, ends with 0 */
    u16 name[260 + 1];                                      /* the long name of the entry that was read last; empty = it has none */
    struct disk disk;
    u32 sec_at;                                             /* which sector is in sec */
    u32 window;                                             /* the first sector in fat, counted from the start of the FAT */
    u32 dirty_from, dirty_to;                               /* changed sectors in fat; from >= to: none */
    int failed;                                             /* error of a write to FAT or folders: from then on nothing is changed any more */
    bool wide;                                              /* FAT32 */
    bool info_number;                                       /* there is a number of free clusters in the FSInfo sector, not "unknown" */
    bool changed;                                           /* something was written since the last number. A card that is only read stays as it is */
    bool label_known;
    u8 copies;                                              /* of the FAT */
    u32 shift;                                              /* a cluster has 1 << shift sectors */
    u32 fat_start, fat_sectors, data_start;
    u32 root;                                               /* main folder. FAT32: first cluster, FAT16: first sector */
    u32 root_entries;                                       /* FAT16 */
    u32 info_at;                                            /* FSInfo sector, 0 = none */
    u32 end;                                                /* clusters have the numbers 2 to end - 1 */
    u32 free, counted;                                      /* free clusters among those below `counted` */
    u32 hint;                                               /* here the search for free clusters begins */
    u32 serial;
    char label[12];
    struct file *files;                                     /* the open ones */
    struct folder *folders;
};

struct place { u32 cluster, index, mark; };                 /* an entry: index counts from the start of the folder; cluster 0 = main folder of FAT16; mark finds loops */

struct walk {                                               /* a way through a folder */
    struct place at;                                        /* where we are */
    struct place start;                                     /* found something: the first of the `count` entries that belong to it, `at` is the last one */
    struct place room;                                      /* a gap with `need` free entries in one sector; index NOWHERE = none so far */
    u32 count, need;
    bool passed;                                            /* the entry `at` is done; at the end: false = it carries the end mark, true = the folder has no entry behind it */
};

struct file {
    u8 buf[SECTOR];                                         /* for everything that is not a whole sector */
    struct file *next;
    enum drive d;
    struct volume *v;                                       /* 0 = the drive has been unmounted */
    u32 buf_at;                                             /* sector of the disk that is in buf */
    bool buf_dirty, changed;
    u8 mode, pieces;
    u32 pos, size;
    u32 entry_at, entry_offset;                             /* sector and byte of the entry in the folder */
    u32 first, linked;                                      /* the chain in the FAT: first cluster, number of clusters */
    struct piece run;                                       /* the part of this chain that was used last, clusters side by side */
    u32 run_index;                                          /* its position in the file, counted in clusters */
    struct piece piece[PIECES];                             /* claimed clusters that follow the chain, not in the FAT yet */
};

struct folder {
    struct folder *next;
    enum drive d;
    struct volume *v;
    u32 first;                                              /* cluster, 0 = main folder */
    struct walk walk;
};

static inline u32 get16(const u8 *p) { return p[0] | p[1] << 8; }
static inline u32 get32(const u8 *p) { return get16(p) | get16(p + 2) << 16; }
static inline void put16(u8 *p, u32 x) { p[0] = x; p[1] = x >> 8; }
static inline void put32(u8 *p, u32 x) { put16(p, x); put16(p + 2, x >> 16); }

/* volume.c: everything needs the lock of the drive. The FAT functions leave v->sec alone, the others leave v->fat alone if nothing else is said */
struct volume *vol_lock(enum drive d);                      /* 0 = not mounted; vol_unlock is needed in any case */
void vol_unlock(enum drive d);
int vol_drive(const char **path);                           /* "C:/..." -> number of the drive; path moves behind the colon */
int vol_load(struct volume *v, u32 sector);                 /* -> v->sec */
int vol_store(struct volume *v);                            /* v->sec -> disk */
int vol_change(struct volume *v);                           /* before the first change of an operation; may use v->sec */
int vol_settle(struct volume *v);                           /* everything written so far reaches the medium before anything that follows */
int vol_wipe(struct volume *v, u32 sector, u32 count);      /* zeros; uses v->fat */
s32 fat_next(struct volume *v, u32 cluster);                /* 0 = end of the chain */
int fat_set(struct volume *v, u32 cluster, u32 value);
int fat_save(struct volume *v);
int fat_give_back(struct volume *v, u32 cluster);           /* the whole chain */
int fat_find(struct volume *v, u32 from, u32 to, u32 most, struct piece *p);                /* free clusters side by side: 1 = found, 0 = none */
int fat_search(struct volume *v, u32 most, struct piece *p);        /* the same in the whole FAT, E_FULL = none */
static inline u32 vol_sector(const struct volume *v, u32 cluster) { return v->data_start + ((cluster - 2) << v->shift); }
static inline u32 fat_sector(const struct volume *v, u32 cluster) { return cluster >> (v->wide ? 7 : 8); }  /* the one in which the cluster stands */
static inline bool vol_has(const struct volume *v, u32 cluster) { return cluster >= 2 && cluster < v->end; }
/* May an entry or another cluster point to it? The main folder is the most important thing on a card, and nothing leads to its beginning. */
static inline bool vol_linked(const struct volume *v, u32 cluster) { return vol_has(v, cluster) && !(v->wide && cluster == v->root); }

/* names.c */
int name_from_path(struct volume *v, const char **path);    /* next part of the path -> v->wanted; its length, 0 = there is none */
bool name_same(const u16 *a, const u16 *b);                 /* without regard to upper and lower case */
bool name_allowed(const u16 *name);                         /* for something new */
bool name_to_utf8(const u16 *name, char *out, u32 size);    /* false = does not fit or cannot be used in a path */
u8 name_sum(const u8 *short_name);                          /* stands in every long entry */
void name_from_short(const u8 *entry, u16 *out);            /* at most 13 units with the 0 at the end */
enum { SHORT_EXACT, SHORT_OTHER_CASE, SHORT_NUMBER };       /* the short name is enough; a long one is needed, too; the short one also needs a number */
int name_make_short(const u16 *name, u8 *out);
void name_number(const u8 *plain, u32 n, u8 *out);          /* VACATION.JPG, 1 -> VACATI~1.JPG */
u32 name_get_number(const u8 *short_name);                  /* 0 = has none */

/* folder.c. `folder` is always the first cluster, 0 = main folder */
int folder_path(struct volume *v, const char *path, u32 taboo, u32 *folder);                /* 1: the last name is in v->wanted and `folder` is where it belongs; 0: the path is the main folder. Does not go through the folder taboo */
u32 folder_need(const u16 *name);                           /* number of entries for a new name */
int folder_find(struct volume *v, u32 folder, u32 need, const struct walk *except, struct walk *w);         /* v->wanted; 1 = found, 0 = does not exist */
u8 *folder_entry(struct volume *v, const struct walk *w);   /* what was found, in v->sec */
int folder_create(struct volume *v, u32 folder, struct walk *w, u8 *entry);                 /* v->wanted; after folder_find with need; the short name is put into the entry */
s32 folder_cluster(struct volume *v, const u8 *entry);      /* first cluster, 0 = none, E_BAD_DATA = impossible */
void folder_set_cluster(u8 *entry, u32 cluster);
void folder_stamp(u8 *entry);                               /* changed now */
void folder_new_entry(u8 *entry, u32 attributes);           /* without a name */
void folder_label(struct volume *v);                        /* -> v->label */

/* file.c */
int file_save(struct file *f);                              /* file_sync while the lock is held */
u32 file_unsaved(const struct volume *v);                   /* clusters with content that are not in the FAT yet */
#endif
