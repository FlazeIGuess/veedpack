/* VeedPack: everything that can be heard: one stream (music, the sound of a film) and one signal (key, shutter, alarm) at the same time */
#ifndef VEEDPACK_AUDIO_H
#define VEEDPACK_AUDIO_H
#include "../drivers/drv.h"

enum audio_signal { SIGNAL_NONE, SIGNAL_KEY, SIGNAL_SHUTTER, SIGNAL_START, SIGNAL_STOP, SIGNAL_DONE, SIGNAL_ALARM, SIGNALS };
void audio_signal(enum audio_signal s);                     /* returns at once; the signal before ends. ALARM repeats itself and gets louder until another one comes, NONE for example */
int audio_stream(u32 rate, void (*fill)(s16 *to));          /* like speaker_start. fill = 0: the stream is over */
u32 audio_played(void);                                     /* samples of the stream that have been heard */
void audio_volume(u32 volume);                              /* 0 ... 10 */
void audio_rest(void);                                      /* call it from time to time: switches the speaker off when there is nothing to hear any more */
#endif
