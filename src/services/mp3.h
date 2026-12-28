/* VeedPack: decoder for MP3 (MPEG-1, MPEG-2 and MPEG-2.5, layer III). It does not know files: it gets bytes and gives samples */
#ifndef VEEDPACK_MP3_H
#define VEEDPACK_MP3_H
#include "../kernel/kernel.h"

#define MP3_SAMPLES 1152                                    /* the most that one frame gives, for each channel */
#define MP3_FRAME_BYTES 1441                                /* the most that one frame takes. Offer at least twice as much, so that the next head can be seen, too */

struct mp3;
struct mp3_info { u32 rate, channels, samples, kbit; };     /* samples for each channel; kbit per second of this frame */

struct mp3 *mp3_new(void);                                  /* 0 = no memory */
void mp3_free(struct mp3 *m);
void mp3_reset(struct mp3 *m);                              /* after a jump inside of the file */

/* Decodes one frame. Returns how many bytes of the input are used up, then *info tells what is in out: with two channels left and right alternate; samples = 0: these bytes were no sound
 * (tags, rubbish, the first frames after a jump). 0 = there is no complete frame in the input, more bytes are needed. Never fails: damaged files give silence or noise, but no crash and no endless loop. */
u32 mp3_decode(struct mp3 *m, const u8 *in, u32 bytes, s16 *out, struct mp3_info *info);

/* Length and place: looks at the beginning of a file (at least the first 4 KB behind the ID3v2 tag). *skip = bytes before the first frame; returns the length in ms, 0 = unknown */
u32 mp3_length(const u8 *in, u32 bytes, u32 file_bytes, u32 *skip);
#endif
