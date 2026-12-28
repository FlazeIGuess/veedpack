/* VeedPack: analog converter. The keys and the battery share its line 1, see keys.c. Registers: docs/hardware/power.md */
#include "drv.h"

#define ADC(o) REG(0xC00D0000 + (o))                        /* from +0x40 on the registers belong to the microphone */
enum { CONTROL = 0x00, SINGLE = 0x04, RESULT = 0x08, AUTOMATIC = 0x0C, ANALOG = 0x18, SAMPLING = 0x1C };
enum { ON = 1 << 15, DIVIDER = 4 << 8 };                    /* CONTROL */
enum { ERRORS = 3 << 4, START = 1 << 6, READY = 1 << 7, OVER = 1 << 15 };           /* SINGLE; bits 2:0 = line - 1; ERRORS and OVER are cleared by writing 1 */

static void convert(void)
{
    ADC(SINGLE) |= OVER | ERRORS;
    ADC(SINGLE) |= START;
}

void adc_init(void)
{
    ADC(CONTROL) = 0;
    ADC(AUTOMATIC) = 0;
    ADC(SINGLE) = 0;                                        /* line 1 */
    ADC(CONTROL) = ON;
    ADC(ANALOG) = 0;
    ADC(SAMPLING) = 0x807;                                  /* unknown, works */
    ADC(CONTROL) = ON | DIVIDER;
    ADC(ANALOG) = 1;                                        /* line 1 is no digital input any more */
    convert();
}

/* No interrupt: a conversion is much shorter than the time between two calls, and whatever goes wrong is repaired by the next one */
u32 adc_look(void)
{
    u32 state = ADC(SINGLE), value = ADC(RESULT) >> 4 & 0xFFF;
    convert();
    return (state & (OVER | READY | ERRORS)) == (OVER | READY) ? value : 0;
}
