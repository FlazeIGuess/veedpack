/* VeedPack: playing films: reads ahead, plays the sound and says when each picture is due */
#ifndef VEEDPACK_REEL_H
#define VEEDPACK_REEL_H
#include "avi.h"

int reel_open(const char *path, struct avi_info *info);     /* repairs a film that has no end because of a power failure. It begins to play at once */
void reel_close(void);
void reel_pause(bool on);
void reel_jump(u32 ms);
u32 reel_ms(void);                                          /* what is being heard now */

enum reel_next { REEL_WAIT, REEL_PICTURE, REEL_END };
enum reel_next reel_next(const u8 **jpeg, u32 *bytes);      /* PICTURE: this one is due now; it stays valid until the next one is delivered. When the program is too slow, pictures are left out */

int film_first_picture(const char *path, u8 *to, u32 room, struct avi_info *info);          /* a JPEG file; its length */
#endif
