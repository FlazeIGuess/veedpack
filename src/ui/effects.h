/* VeedPack: effects of the live picture. What the user has chosen is in the settings */
#ifndef VEEDPACK_EFFECTS_H
#define VEEDPACK_EFFECTS_H
#include "gfx.h"
#include "../services/settings.h"

enum { FX_OFF, FX_AURA, FX_TUNNEL, FX_CORRIDOR, FX_GHOST, FX_RAINBOW, FX_THERMAL, FX_NEON, FX_KALEIDO, FX_WAVES, FX_PIXEL, FX_GLITCH, FX_COUNT };
enum { MO_OFF, MO_SWAY, MO_SWING, MO_BREATHE, MO_SPIN, MO_COUNT };
enum { PIC_NORMAL, PIC_BRIGHT, PIC_CONTRAST, PIC_MONO, PIC_NEGATIVE, PIC_COUNT };
enum { STRENGTHS = 3, DELAYS = 5, SOUNDS = 4 };
extern const char *const effect_names[], *const strength_names[], *const motion_names[], *const delay_names[], *const sound_names[], *const picture_names[];

void effects(u16 *pic, u32 t, u32 level, u32 beat);         /* changes the picture; t in 1/100 s; level and beat 0 ... 255 from the microphone */
void effects_end(void);                                     /* gives all memory back */

#define EVEN 0xF7DEF7DE                                     /* all colour bits except the lowest of each channel */
#define AVG(a, b) (((a) & (b)) + ((((a) ^ (b)) & EVEN) >> 1))                       /* mean of two pairs of dots */
#define AVG_UP(a, b) (((a) | (b)) - ((((a) ^ (b)) & EVEN) >> 1))                    /* the same, rounded up */

/* delay.c, only for effects.c */
void delay(u16 *pic, u32 t, u32 which);
void delay_end(void);
#endif
