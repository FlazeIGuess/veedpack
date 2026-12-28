/* VeedPack: pins. Registers: docs/hardware/system.md, chapter "Pins" */
#include "drv.h"

#define PORT(pin, o) (0xC0000000 + ((pin) >> 4) * 0x20 + (o))
enum { LEVEL = 0x00, OUTPUT = 0x04, DIRECTION = 0x08, ATTRIBUTE = 0x0C };           /* of a port, one bit per pin */

static void change(u32 pin, u32 what, bool on)
{
    u32 bit = 1u << (pin & 15);
    reg_change(PORT(pin, what), bit, on ? bit : 0);
}

void pin_write(u32 pin, u32 value) { change(pin, OUTPUT, value); }
u32 pin_read(u32 pin) { return REG(PORT(pin, LEVEL)) >> (pin & 15) & 1; }

/* What a pin does follows from direction, attribute and output value together. In this order nothing is ever driven by mistake. */
void pin_setup(u32 pin, enum pin_mode mode)
{
    if (mode != PIN_OUT) change(pin, DIRECTION, false);
    if (mode == PIN_IN_UP || mode == PIN_IN_DOWN) change(pin, OUTPUT, mode == PIN_IN_UP);
    change(pin, ATTRIBUTE, mode == PIN_OUT || mode == PIN_IN);          /* an input with attribute 0 has a pull resistor */
    if (mode == PIN_OUT) change(pin, DIRECTION, true);
}
