/* VeedPack SDK: everything that a program on the memory card can use.
 *
 *     #include "veedpack.h"
 *     void program(void)                       it ends when this function returns
 *     {
 *         while (!(key(20) & KEY_CLICK)) { u16 *p = picture(); text(p, 20, 100, "Hello", LARGE, WHITE); show(p); }
 *     }
 *
 *     python tools/program.py hello.c -n "Hello"          makes HELLO.VPP; copy it into the folder VEEDPACK of the card
 *
 * There is no other library. Integers only: the processor has no floating point. A program that crashes restarts the camera, nothing more happens. */
#ifndef VEEDPACK_SDK_H
#define VEEDPACK_SDK_H
#ifndef VEEDPACK_FIRMWARE                                   /* the firmware itself has all this already */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef uint8_t u8;   typedef int8_t s8;
typedef uint16_t u16; typedef int16_t s16;
typedef uint32_t u32; typedef int32_t s32;
typedef uint64_t u64; typedef int64_t s64;

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))

/* Results: 0 or a positive number = fine, negative = one of these */
enum { E_TIMEOUT = -1, E_NO_MEMORY = -2, E_HARDWARE = -3, E_NOT_THERE = -4, E_BAD_DATA = -5, E_FULL = -6, E_BUSY = -7 };

/* Screen: 320 x 240 dots, 16 bits each */
#define W 320
#define H 240
#define RGB(r, g, b) ((u16)(((r) & 0xF8) << 8 | ((g) & 0xFC) << 3 | (b) >> 3))
enum { BLACK = 0, WHITE = 0xFFFF, AMBER = 0xFE08, ORANGE = 0xFBC5, RED = 0xDA05, EMBER = 0x7A04 };             /* the colours of VeedPack */
enum { SMALL, MEDIUM, LARGE, NUMBERS };                     /* fonts. NUMBERS: only digits, point and colon */

/* Keys: what key() returns is event | key */
enum key { KEY_OK = 1, KEY_PROJECTOR = 2, KEY_LEFT = 4, KEY_RIGHT = 8, KEY_POWER = 16, KEY_SHUTTER = 32 };
enum key_event { KEY_PRESS = 0x100, KEY_CLICK = 0x200, KEY_HOLD = 0x400, KEY_REPEAT = 0x800, KEY_UP = 0x1000 };
#define GONE 0xFFFFFFFF

enum { FILE_READ = 1, FILE_WRITE = 2, FILE_CREATE = 4, FILE_EMPTY = 8, FILE_APPEND = 16 };
struct date { u16 year; u8 month, day, weekday, hour, minute, second; };           /* weekday 0 = Monday */
struct entry { char name[256]; u32 size; bool folder, read_only; struct date changed; };
struct file; struct folder; struct thread;
struct sem { s32 count; void *w; };                         /* all 0 = ready to use */
enum { SIGNAL_NONE, SIGNAL_KEY, SIGNAL_SHUTTER, SIGNAL_START, SIGNAL_STOP, SIGNAL_DONE, SIGNAL_ALARM };

#endif

/* What the camera offers. New versions only add something at the end, so old programs keep running. */
struct veedpack {
    u32 bytes;                                              /* of this structure, as large as the installed version knows it */
    /* time and memory */
    u32 (*now_ms)(void);                                    /* since the start of the camera */
    void (*sleep_ms)(u32 ms);
    void (*date_now)(struct date *d);
    void *(*mem_alloc)(u32 bytes);                          /* aligned to 32 bytes, not cleared; 0 = not enough. Give everything back before the program ends */
    void (*mem_free)(void *p);
    u32 (*mem_available)(void);
    int (*fmt)(char *out, u32 size, const char *f, ...);    /* %d %u %x %c %s %%, width, leading zeros */
    u32 (*rnd)(void);
    /* screen */
    u16 *(*picture)(void);                                  /* a black one to draw in */
    void (*show)(u16 *pic);                                 /* puts it on the screen; at most 48 per second */
    s32 (*text)(u16 *pic, s32 x, s32 y, const char *s, u32 font, u32 color);        /* UTF-8; returns the x behind it. pic = 0: only measures */
    void (*box)(u16 *pic, s32 x, s32 y, s32 w, s32 h, u32 color);
    void (*frame)(u16 *pic, s32 x, s32 y, s32 w, s32 h, s32 thick, u32 color);
    void (*shade)(u16 *pic, s32 x, s32 y, s32 w, s32 h, u32 halvings);
    void (*feed)(u16 *pic, const u16 *src, u32 angle, s32 scale, s32 x, s32 y);     /* video feedback: src seen from farther away (scale > 65536), turned (65536 = once around) around x, y, darker and redder */
    int (*draw_photo)(u16 *pic, const char *path, u32 zoom, u32 x, u32 y);          /* a JPEG file; zoom in percent, 100 = all of it; x, y = what is in the middle, 0 ... 1000 */
    void (*note)(const char *title, const char *a, const char *b);                  /* a page that waits for a key */
    void (*lamp_set)(bool on);                              /* the projector */
    bool (*lamp_get)(void);
    /* keys */
    u32 (*key)(u32 wait_ms);                                /* event | key, 0 = nothing happened, GONE = the program has to end at once */
    u32 (*keys_down)(void);                                 /* sum of the keys that are down now */
    void (*busy)(void);                                     /* call it as long as the camera must not switch itself off */
    void (*wake)(void);                                     /* the screen stays on, too */
    /* sound */
    void (*signal)(u32 s);                                  /* SIGNAL_KEY ... */
    int (*sound)(u32 rate, void (*fill)(s16 *to));          /* 8000 ... 48000 samples per second, 16 bits, one channel; fill writes the next 256 and must not wait for anything. fill = 0: the end. Do that before the program ends */
    /* files: "C:/FOLDER/NAME.TXT" on the card */
    int (*file_open)(struct file **out, const char *path, u32 mode);
    int (*file_read)(struct file *f, void *to, u32 bytes);
    int (*file_write)(struct file *f, const void *from, u32 bytes);
    int (*file_seek)(struct file *f, u32 position);
    u32 (*file_tell)(const struct file *f);
    u32 (*file_size)(const struct file *f);
    int (*file_close)(struct file *f);
    int (*file_remove)(const char *path);
    int (*folder_make)(const char *path);
    int (*folder_open)(struct folder **out, const char *path);
    int (*folder_next)(struct folder *f, struct entry *e);  /* 1 = there was one, 0 = end */
    void (*folder_close)(struct folder *f);
    /* camera */
    int (*camera_start)(u32 width);                         /* 960 */
    void (*camera_stop)(void);                              /* also before the program ends */
    u16 *(*camera_picture)(u32 wait_ms);                    /* the newest one, 320 x 240; you may draw in it and show it */
    /* threads */
    struct thread *(*thread_start)(const char *name, void (*run)(void *), void *arg, u32 prio, u32 stack_bytes);                                                /* prio: 4 = like the program, 5 = before it. All have to end before the program */
    bool (*sem_wait)(struct sem *s, u32 timeout_ms);
    void (*sem_post)(struct sem *s);
};

#ifndef VEEDPACK_FIRMWARE                                   /* only for programs */
extern const struct veedpack *veedpack;
void program(void);
#define now_ms veedpack->now_ms
#define sleep_ms veedpack->sleep_ms
#define date_now veedpack->date_now
#define mem_alloc veedpack->mem_alloc
#define mem_free veedpack->mem_free
#define mem_available veedpack->mem_available
#define fmt veedpack->fmt
#define rnd veedpack->rnd
#define picture veedpack->picture
#define show veedpack->show
#define text veedpack->text
#define box veedpack->box
#define frame veedpack->frame
#define shade veedpack->shade
#define feed veedpack->feed
#define draw_photo veedpack->draw_photo
#define note veedpack->note
#define lamp_set veedpack->lamp_set
#define lamp_get veedpack->lamp_get
#define key veedpack->key
#define keys_down veedpack->keys_down
#define busy veedpack->busy
#define wake veedpack->wake
#define play_signal veedpack->signal
#define play_sound veedpack->sound
#define file_open veedpack->file_open
#define file_read veedpack->file_read
#define file_write veedpack->file_write
#define file_seek veedpack->file_seek
#define file_tell veedpack->file_tell
#define file_size veedpack->file_size
#define file_close veedpack->file_close
#define file_remove veedpack->file_remove
#define folder_make veedpack->folder_make
#define folder_open veedpack->folder_open
#define folder_next veedpack->folder_next
#define folder_close veedpack->folder_close
#define camera_start veedpack->camera_start
#define camera_stop veedpack->camera_stop
#define camera_picture veedpack->camera_picture
#define thread_start veedpack->thread_start
#define sem_wait veedpack->sem_wait
#define sem_post veedpack->sem_post
/* these are linked into every program */
void *memcpy(void *to, const void *from, size_t n);
void *memmove(void *to, const void *from, size_t n);
void *memset(void *to, int value, size_t n);
int memcmp(const void *a, const void *b, size_t n);
size_t strlen(const char *s);
int strcmp(const char *a, const char *b);
#endif
#endif
