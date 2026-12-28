/* VeedPack: recording films: motion JPEG with sound in an AVI file. The same pictures without a file: webcam */
#ifndef VEEDPACK_FILM_H
#define VEEDPACK_FILM_H
#include "media.h"

#define FILM_RATE 25                                        /* pictures per second in the file. When fewer come, the one before stays longer, so picture and sound stay together */

struct film_plan {
    bool screen;                                            /* false: the pictures of the sensor, camera_start has to be done; true: what is handed in with film_screen */
    u32 w, h;                                               /* of these pictures */
    u32 to_w, to_h;                                         /* in the file; to_w a multiple of 16. With another shape the middle of the pictures is used. Larger than they are only if a computer insists on its size (webcam, multiples of 32) */
    u32 zoom;                                               /* percent, 0 = 100: only this part of the middle */
    bool sound;
    bool cable;                                             /* the pictures go to the computer instead of into a file, webcam_start has been done. What it does not take in time is left out, so that it never sees old ones */
    u32 minutes;                                            /* 0: one file until the end. Else a new one after so many minutes, and when the card is full the oldest films of this camera are deleted, except protected ones */
};
int film_start(const struct film_plan *p);                  /* E_NOT_THERE = no card. cable: the film ends with E_NOT_THERE when nobody is watching any more */
void film_screen(const u16 *picture);                       /* RGB565, w x h; takes about 10 ms */

struct film_state { u32 ms, kb, lost, quality; int error; };        /* since the start; lost: pictures that are missing; error: it has ended by itself, E_FULL = the card is full */
void film_get_state(struct film_state *s);
int film_stop(void);                                        /* everything is on the card when it returns. The error that has ended the film, or 0 */
#endif
