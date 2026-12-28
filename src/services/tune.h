/* VeedPack: playing music: MP3 and WAV files */
#ifndef VEEDPACK_TUNE_H
#define VEEDPACK_TUNE_H
#include "../files/files.h"

struct tune { char title[64], artist[64]; u32 ms, all_ms; bool playing, ended; };           /* title: from the file or its name; all_ms: 0 = unknown */
int tune_start(const char *path);                           /* ends the one before; E_BAD_DATA = no music that we know */
void tune_stop(void);
void tune_pause(bool on);
void tune_jump(u32 ms);
bool tune_get(struct tune *t);                              /* false = nothing has been started */
#endif
