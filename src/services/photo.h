/* VeedPack: taking photos */
#ifndef VEEDPACK_PHOTO_H
#define VEEDPACK_PHOTO_H
#include "media.h"

/* Writes a picture (4:2:0 in lines, width a multiple of 16, height even) as a JPEG file with date and time, in the size that it really has.
   path: MEDIA_PATH bytes for the name of the new file */
int photo_save(const u8 *picture, u32 w, u32 h, char *path);
#endif
