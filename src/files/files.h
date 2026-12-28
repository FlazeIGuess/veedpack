/* VeedPack: files on the memory card and in the internal store. FAT16 and FAT32 with long names. */
#ifndef VEEDPACK_FILES_H
#define VEEDPACK_FILES_H
#include "../drivers/drv.h"

enum drive { DRIVE_CARD, DRIVE_STORE, DRIVES };             /* C: and D: */

struct disk {                                               /* what a driver has to offer; sectors of 512 bytes; the functions return 0 or an error */
    u32 sectors;
    int (*read)(u32 sector, void *to, u32 count);
    int (*write)(u32 sector, const void *from, u32 count);
    int (*flush)(void);                                     /* afterwards everything is really on the medium */
};

/* All functions may be called from several threads. Negative results are the errors of kernel.h. */
int drive_mount(enum drive d, const struct disk *disk);     /* E_BAD_DATA = no file system that we know */
void drive_unmount(enum drive d, bool gone);                /* gone: the medium has been pulled out, nothing can be written any more; open files answer E_NOT_THERE from now on */
bool drive_ready(enum drive d);
int drive_sync(enum drive d);                               /* writes everything that is still in memory */
int drive_format(enum drive d, const struct disk *disk, const char *label);         /* the drive must not be mounted; makes what the SD standard recommends for this size */
struct drive_info { u32 total_kb, free_kb, cluster_bytes, serial; char label[12]; };
int drive_get_info(enum drive d, struct drive_info *out);

struct file;
enum { FILE_READ = 1, FILE_WRITE = 2, FILE_CREATE = 4, FILE_EMPTY = 8, FILE_APPEND = 16 };   /* CREATE: if it does not exist; EMPTY: cuts it to 0 bytes; APPEND: starts at the end */
int file_open(struct file **out, const char *path, u32 mode);                       /* "C:/DCIM/100VEED/VP000001.JPG", UTF-8; / and \ are the same, upper and lower case too */
int file_read(struct file *f, void *to, u32 bytes);         /* number of bytes; less than asked only at the end of the file */
int file_write(struct file *f, const void *from, u32 bytes);        /* number of bytes, all of them or an error (E_FULL) */
int file_seek(struct file *f, u32 position);                /* behind the end only for files that may be written: the gap is filled with 0 */
u32 file_tell(const struct file *f);
u32 file_size(const struct file *f);
int file_reserve(struct file *f, u32 bytes);                /* takes room in advance, in one piece if possible, so that a long recording never has to search; file_close gives back the unused rest */
int file_sync(struct file *f);                              /* after this a power failure does not lose what has been written so far */
int file_close(struct file *f);
int file_remove(const char *path);                          /* files and empty folders */
int file_rename(const char *from, const char *to);          /* within one drive, also into another folder */
int file_protect(const char *path, bool on);                /* sets or clears "read only". A protected file cannot be opened for writing, emptied, renamed over or removed: E_BUSY */
int folder_make(const char *path);                          /* 0 also if it exists already */

struct entry { char name[256]; u32 size; bool folder, read_only; struct date changed; };
struct folder;
int folder_open(struct folder **out, const char *path);
int folder_next(struct folder *f, struct entry *e);         /* 1 = there was one, 0 = end */
void folder_close(struct folder *f);
int file_info(const char *path, struct entry *e);           /* E_NOT_THERE = does not exist */
#endif
