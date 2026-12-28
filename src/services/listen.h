/* VeedPack: what the microphone hears or the speaker plays, as two numbers for the effects */
#ifndef VEEDPACK_LISTEN_H
#define VEEDPACK_LISTEN_H
#include "../drivers/drv.h"

#define LISTEN_RATE 16000
int listen_start(void (*also)(const s16 *samples));         /* switches the microphone on; also: somebody who wants the samples, too (a film that is being recorded), or 0. Again with another one = changes it */
void listen_stop(void);
void listen_feed(const s16 *samples);                      /* the same with sound that is being played: SOUND_PIECE samples */
void listen(u32 *level, u32 *beat);                         /* 0 ... 255 each. level: loudness compared with the last seconds; beat: jumps up with every low, loud hit and fades. Both 0 when nobody listens */
#endif
