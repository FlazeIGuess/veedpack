/* VeedPack: films. AVI files with pictures in JPEG and sound in PCM, 16 bits, one channel. Every player on a computer can open them */
#ifndef VEEDPACK_AVI_H
#define VEEDPACK_AVI_H
#include "../files/files.h"

struct avi;

/* ---- recording ---- */
struct avi_plan { u32 width, height, rate, reserve; };      /* rate: samples per second, 0 = no sound; reserve: bytes of the file that are reserved in advance */
int avi_create(struct avi **out, const char *path, const struct avi_plan *plan);
int avi_add_picture(struct avi *a, const void *jpeg, u32 bytes);
int avi_add_sound(struct avi *a, const s16 *samples, u32 count);
int avi_sync(struct avi *a);                                /* from time to time: a power failure loses only what comes after it */
u32 avi_size(const struct avi *a);                          /* bytes so far; a file must not grow beyond AVI_LIMIT */
int avi_finish(struct avi *a, u32 ms);                      /* writes the index and closes the file. ms = the real duration: the number of pictures per second follows from it */
int avi_repair(const char *path);                           /* a film that was not finished (power failure) gets its index and its length; 0 = it is fine now, also if it already was before */
#define AVI_LIMIT 0x7F000000u

/* ---- playing ---- */
struct avi_info { u32 width, height, pictures, ms, us_per_picture, rate, channels, bits; };                 /* rate = 0: no sound */
enum avi_kind { AVI_END, AVI_PICTURE, AVI_SOUND };
int avi_open(struct avi **out, const char *path, struct avi_info *info);           /* E_BAD_DATA = not a film that we can play */
enum avi_kind avi_next(struct avi *a, u32 *bytes);          /* goes to the next piece; the pieces come in the order of the file. bytes = 0 with AVI_PICTURE: the picture before stays */
int avi_take(struct avi *a, void *to, u32 room);            /* reads the piece; number of bytes. Who does not want it just calls avi_next again */
int avi_jump(struct avi *a, u32 ms);                        /* to the picture at this time; returns its time in ms */
u32 avi_time(const struct avi *a);                          /* ms of the last picture that avi_next has returned */
void avi_close(struct avi *a);
#endif
