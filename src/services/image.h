/* VeedPack: the layout of the flash chip, checking, saving and installing firmware. See docs/design.md */
#ifndef VEEDPACK_IMAGE_H
#define VEEDPACK_IMAGE_H
#include "../files/files.h"

enum { RECOVERY_SIZE = 0x20000, SLOT_A = 0x20000, SLOT_B = 0x210000, SLOT_SIZE = 0x1F0000, SETTINGS_AT = 0x410000, STORE_AT = 0x420000 };
#define IMAGE_AT 0x1000                                     /* the program begins here inside of a slot */
#define IMAGE_MAGIC "VPSYSTEM"
#define RECOVERY_HEAD 0x100                                 /* the chip begins with the header for the boot ROM, then comes our own head, then the program of the recovery */
#define RECOVERY_AT 0x200
#define RECOVERY_MAGIC "VPRECOVR"

struct image_head {                                         /* 64 bytes that belong to a program */
    char magic[8];
    u32 format;                                             /* 1 */
    u32 bytes, crc;                                         /* of the program */
    u32 number;                                             /* in a slot: raised with every installation, the higher one is started. Of the recovery: which one it is */
    char version[28];
    u32 needs_recovery;                                     /* in a slot: number of the oldest recovery it works with */
    u32 reserved;
    u32 head_crc;                                           /* over everything before */
};

int slot_head(u32 slot, struct image_head *h);              /* 0 = the head is fine; the program is not checked */
int slot_check(u32 slot, struct image_head *h);             /* 0 = complete and undamaged */
u32 slot_newest(struct image_head *h);                      /* SLOT_A, SLOT_B or 0 = there is none */

/* What is in the chip now? Settings and photos are written only if it is ours: the program can also have been started over USB while the
 * original is still in there, or the original has just been put back. Then not one byte of it may change. */
enum chip_kind { CHIP_EMPTY, CHIP_VEEDPACK, CHIP_FOREIGN };                         /* EMPTY: nothing that would start */
enum chip_kind chip_look(void);

/* A firmware file. The file for the first installation is an image that begins at offset 0 of the chip; the same file is used for updates. */
enum image_kind { IMAGE_NONE, IMAGE_VEEDPACK, IMAGE_FOREIGN, IMAGE_COPY };          /* FOREIGN: another firmware for this camera, for example the saved original. COPY: a whole chip with VeedPack */
struct image_file { enum image_kind kind; struct image_head head; u32 bytes; };
int image_look(struct file *f, struct image_file *out);     /* reads only the heads; E_BAD_DATA = the boot ROM would not start it */

typedef void (*progress)(const char *what, u32 done, u32 all);
int image_install(struct file *f, const struct image_file *i, progress p);          /* our own firmware into the free slot, the running one stays untouched. The recovery only if it is too old */
int image_replace_all(struct file *f, const struct image_file *i, progress p);      /* the chip is exactly the file afterwards, and the rest is empty */
int chip_save(const char *path, progress p);                /* the whole chip into a file of 8 MB, and compares it */
int chip_compare(const char *path, progress p);             /* 0 = this file is an exact copy of the chip */
#endif
