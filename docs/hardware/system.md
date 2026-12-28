# Base of the chip

[Memory map](#memory-map) · [State at the first instruction](#state-at-the-first-instruction) · [Start order](#start-order) · [Clock](#clock) · [System block](#system-block-0xd0000000) ·
[Watchdog](#watchdog) · [Exceptions and interrupts](#exceptions-and-interrupts) · [Timers](#timers) · [Cache](#cache) · [Pins](#pins) · [DMA](#dma) · [Bus priorities](#bus-priorities) ·
[Saving power](#saving-power) · [Still to be measured](#still-to-be-measured)

Power supply, keys, battery, always-on part and clock with alarm: [power.md](power.md). Boot ROM and RAM controller: [boot-rom.md](boot-rom.md). Header: [flash.md](flash.md).

## Memory map

| Address | Size | | |
|---|---|---|---|
| 0x00000000 | 8 MB | RAM, through the cache. Programs run here | *measured* |
| 0x20000000 | 8 MB | the same RAM once more, through the cache. The cache treats both views as different addresses, so use only one of them. The boot ROM copies the program to this one | *derived* |
| 0x30000000 | 8 MB | flash chip as readable window, through the cache | *measured* |
| 0x80000000 + one of these | | the same without the cache | *measured for the RAM (0x80000000) and for the flash chip (0xB0000000)* |
| 0xC0000000 ... | | units: pins, timers, clock, always-on part, serial ports, SPI, converter, sound, microphone, rotator, card, I²C | *measured* |
| 0xD0000000 ... | | units: system block, interrupts, bus and RAM controller, DMA, JPEG, display, image sensor, USB, scalers | *measured* |
| 0xF0000000 | 32 KB | boot ROM | *measured* |
| 0xF8000000 | at least 8 KB | RAM inside of the chip. The ROM uses it up to 0xF8000F8C; free as soon as our program runs | *measured: 8 KB read, no repetition* |
| 0xF8400000 | at least 32 bytes | second small RAM inside of the chip, see [State](#state-at-the-first-instruction) | *derived* |
| 0xF8500000 | | writes disappear here. Our drivers use it as a target for a scaler output that nobody needs, see [scaler.md](scaler.md) | *measured* |
| 0xF7000000 | | tags of the cache, only for tests | *derived* |
| 0xFF000000 | | cache controller | *measured* |

## State at the first instruction

The part that concerns the flash chip and the header is in [flash.md](flash.md#state-at-the-start-of-the-program). In addition:

| | | |
|---|---|---|
| **Watchdog** | **already on, time value 5.** The list in the header has written 0xD0000028 = 0x8005, before the program was copied. Feed it with the first instructions | *derived; the running camera reads 0x8005 = measured* |
| Power | bit 0 of 0xD0000064 = 1, set by the ROM directly after every reset: the camera stays on when POWER is released | *derived* |
| Processor | ARM state, address 0. Do not rely on mode and stack: set supervisor mode, IRQ and FIQ off, own stacks for all modes | *derived* |
| Clock | 144 MHz, RAM running | *measured* |
| Cache | off | *derived* |
| Interrupts | 0xD0100038 = 1, everything blocked | *derived* |
| DMA | channels 0 to 3 stopped (control = 0x200) | *derived* |
| Timer 5 (0xC00200A0) | used by the ROM for its waits, stopped | *derived* |
| Switched off by the ROM (0 written) | 0xD0500140 (display), 0xD0500240 (sensor input), 0xD0500244 (sensor clock), 0xD07023C0, 0xD04023C0 (JPEG), 0xD1300000, 0xD1400000 (scalers), 0xC0090000 (SPI), 0xC0250018, 0xC0260018 (card), 0xC0240010 (rotator), 0xC01B0000 | *derived* |
| 0xF840001E, one byte | copy of the low byte of 0xD0000068, taken directly after the reset: bit 0 = POWER key was pressed, bit 2 = USB/charger plugged in. **This tells why the camera has started**, see [power.md](power.md) | *derived* |
| 0xF840001C, one byte | where the program came from: 0 = flash chip through the header | *measured* |
| 0xF840001D, one byte | RAM: 5 = SDRAM, 7 = DDR (this camera) | *measured* |

## Start order

This order is known to work. *derived; all final values are measured on the running camera*

| Step | Register | Value | |
|---|---|---|---|
| 1 | | | supervisor mode, interrupts off, stacks |
| 2 | 0xD000002C | 0xA005 | feed the watchdog |
| 3 | 0xD0000088, 0xD000008C, 0xD0000028 | see [Watchdog](#watchdog) | time value 5 |
| 4 | 0xC0000114 | bit 0 = 0 | the pins of the debug port become normal pins |
| 5 | pins | | lamp 0x26 off, light 0x25 off, 0x24 to 0, then the rest, see [Pins](#pins) |
| 6 | 0xD0000010, 0xD0000014, 0xD00000E0 | 0x7FFF, 0xEFFF, 0x193E | all clock gates open |
| 7 | 0xD000000C, 0xD000005C | bit 12 = 0; bit 8 = 1 | meaning unknown, change only these bits |
| 8 | 0xD00000AC | bits 3:0 = 4 | voltage of the RAM; the header has already done it |
| 9 | 0xD0000050 | bits 5:4 = 1 | |
| 10 | 0xD0200080 ... | table | [Bus priorities](#bus-priorities) |
| 11 | 0xD0100000 ... | | [interrupt controller](#exceptions-and-interrupts) |
| 12 | 0xD0300000 ... | | [DMA](#dma) |
| 13 | 0xFF000000 ... | | [cache](#cache) on |
| 14 | 0xC0050000 ... | | bus to the always-on part, see [power.md](power.md) |
| 15 | 0xD0000050 | bits 3:0 = 0xC | clear bit 4 of register 0x03 of the [always-on part](power.md#always-on-part) before. Later, together with [pin 0x24](#on-this-board), 0xA |
| 16 | 0xD0000064 | bits 7:4 = 4 | bit 0 must stay 1! |
| 17 | 0xD0000008 | bits 15 and 8 = 1 | USB transceiver off until USB is wanted |
| 18 | 0xD0000064 | bits 10:8 = 1 | supply of the analog part |
| 19 | 0xD0000020 | bits 6:4 = 1 | |
| 20 | timer 0 | | [Timers](#timers) |
| 21 | 0xD000002C, then 0xD0000028 bit 15 | | feed the watchdog, switch it on (it is on already) |

Steps 1 to 5, 11, 13, 20 are needed for a first program that blinks. Steps 7 to 10, 15, 16, 19 look like fine tuning, but nobody has tried to leave them out (*guess*). Steps 14 and 18 come before keys and battery.

## Clock

One clock, SYSCLK, for processor, RAM and units. *derived; N = 0x1D and the timer values that fit to it measured*

**SYSCLK = 13.5 MHz + 4.5 MHz × N**, N = bits 5:0 of 0xD000005C.

| N | SYSCLK | |
|---|---|---|
| 9 | 54 MHz | after a reset |
| 29 = 0x1D | 144 MHz | normal operation, set by the ROM because of byte 0x1B of the header |

Our program gets 144 MHz and has no reason to change it. If it is ever necessary:

| Step | |
|---|---|
| 1 | wait until 0xD000003C is not 0 (0 = a change is going on; reads 2 normally) |
| 2 | clear bits 15 and 3 of 0xD000001C, wait some 10 cycles, wait until 0xD000003C is not 0 |
| 3 | write N into bits 5:0 of 0xD000005C |
| 4 | set bits 15 and 3 of 0xD000001C, wait some 10 cycles, wait until 0xD000003C is not 0 |

The timing of the RAM has to fit, see the table in [boot-rom.md](boot-rom.md#ram-controller); the ROM changes the clock before it starts the RAM. To change it from a program that runs in that RAM is not tested, except for this case:

**6 MHz for switching off:** 0xD0000018 = 0x1C, wait for 0xD000003C, bits 5:0 of 0xD000005C = 2, 0xD000001C = 0x8000 (bit 3 = 0), wait some 10 cycles, wait for 0xD000003C. The program keeps running in RAM. *derived*

Clock of the flash chip: bits 13:9 of the same register 0xD000005C, see [flash.md](flash.md#clock-and-pins).

## System block 0xD0000000

Clock gates, regulators, power, watchdog. "Live" is the value on the running camera with USB plugged in (*measured*). Change single bits only (read, change, write) and leave everything alone that is not named here.
Meanings are *derived* unless marked.

| Register | Live | Bits | |
|---|---|---|---|
| +0x00 | 0x15F9 | | never written, number of the chip? *guess* |
| +0x04 | 0x30 | | never written |
| +0x08 | 0x19, on the USB page 0 | 4 and 0 | 1 = clock of the image sensor unit and image processor (0xD0800000) on |
| | | 3:2 | source of this clock: 2 in all modes of the camera |
| | | 1 | option of this clock, 0 |
| | | 15 and 8 | both 1 = USB transceiver off, both 0 = on (live, because USB was in use) |
| +0x0C | 0x2900 | 8 | 1 = clock output for the sensor on |
| | | 14, 13, 11 | source of it: bits 13 and 11 = 24 MHz (live). Bit 11 alone = 48 MHz. Bit 13 alone = divider in +0x78 |
| | | 12 | 0, cleared at the start |
| +0x10 | 0x7FFF | | clock gates, 1 = on. Bit 14 = image sensor unit. The other bits are unknown |
| +0x14 | 0xEFFF | | clock gates |
| +0x18 | 1 | 6:5 | write 1 1, then 0 0 = reset of the I²C units. Needed in front of every [list](camera.md#what-the-unit-really-does) (*measured*) and if the bus hangs |
| | | 4:2 | written before SYSCLK goes down to 6 MHz |
| +0x1C | 0x8008 | 15, 3 | clock generator selected and fast, see [Clock](#clock). Bit 3 is also needed for the sensor clock |
| | | 9 | 0 while the pin-change logic is set up. Not used |
| +0x20 | 0xD10 | 6:4 | 1. Limit of a voltage monitor? *guess* |
| +0x28 | 0x8005 | | [watchdog](#watchdog) control |
| +0x2C | 0 | | watchdog feeding |
| +0x3C | 2 | | 0 while the clock changes |
| +0x44 | 1 | | never written |
| +0x48 | 3 | | divider: write 0, then 0x80 + n − 1. Not used, its user is unknown |
| +0x4C | 0x186 | 6:4 | adjustment of a regulator, written by the ROM from values in the chip. Leave it |
| +0x50 | 0x1A | 3:0 | regulator: bit 3 = on, bits 2:0 = level. 0xC after the start, 0xA from the moment [pin 0x24](#on-this-board) is set to 1 |
| | | 5:4 | 1 |
| +0x58 | 0xA003 | 1 | 1 = source for the 24 and 48 MHz of +0x0C on |
| +0x5C | 0x971D | 5:0 | N of SYSCLK |
| | | 8 | set at the start |
| | | 13:9 | divider for the flash chip |
| +0x60 | 0x54 | | never written |
| +0x64 | 0x14D | 0 | **1 = the camera stays on, 0 = switch off** |
| | | 3:2 | both 1, never written. Leave them |
| | | 7:5 | regulator, level 2 |
| | | 4 | option of it, 0 |
| | | 10:8 | supply of the analog part (sound, probably also the converter): 1 = on, 0 = off |
| +0x68 | 0x24 | 0 | read only: POWER key is pressed |
| | | 1 | a second input of the same kind, not used on this camera |
| | | 2 | USB or charger is plugged in |
| | | 5 | reads 1, unknown |
| +0x6C | 0x11 | | never written |
| +0x70 | 0x118 | 9:0 | clock of the microphone: SYSCLK / 64 / (value + 1) = samples per second. 0x118 = 8 kHz, *value measured* |
| | | 10 | 1 = on; only while recording |
| +0x74 | 0xC0 | 7:6 | both 1 = clock of the display output |
| +0x78 | 0x303 | 5:0 | sensor clock through the divider: 2 × SYSCLK / (value + 1). Not used with 24 MHz |
| | | 7 | 1 = divider on |
| +0x80 | 3 | | never written |
| +0x84 | 0 | 4 | unknown, not used |
| +0x88, +0x8C | 0 | | keys that allow a write to +0x28 |
| +0xAC | 0x104 | 3:0 | supply of the RAM: 4 in operation, 0xF for a moment while the ROM starts the RAM |
| | | 8 | set by the list in the header |
| +0xC4 | 0x3FF | | never written |
| +0xC8 | 0x104 | | never written |
| +0xE0 | 0x193E | | clock gates. Bit 11 = image sensor unit |
| +0xFC | 0xB90 | | never written |

**Clock gates.** Which bit belongs to which unit is known only for the sensor unit. With 0x17 in +0x10, 0xC080 in +0x14 and all of +0xE0 left alone the processor, the RAM, timer 1, the watchdog and the POWER input still work:
that is what the original leaves on in its "off" state while USB is plugged in. *derived*. The simple way is to open all of them at the start and to leave them open, like the original.

## Watchdog

| What | How |
|---|---|
| allow one write to the control register | 0xD0000088 = 0xA12B, then 0xD000008C = 0x2495. Needed before **every** write to 0xD0000028 |
| control 0xD0000028 | bit 15: 1 = on. Bits 2:0: time value |
| feed | 0xD000002C = 0xA005. No keys needed |

*derived, control measured as 0x8005*

| Time value | Used for |
|---|---|
| 5 | normal operation |
| 3 | restart out of the "off" state while USB is plugged in, see [power.md](power.md#switching-off) |
| 2 | restart on purpose, in a function that is never used |
| others | never used |

- **How long the values are is unknown.** What is certain: with 5 it does not fire while the ROM copies 742 400 bytes after switching it on (about 0.15 s, calculated), nor with feeding every 50 ms. A larger value probably is a longer time (*guess*).
  Until it is measured: use 5 and feed at least every 50 ms.
- **When it fires, the whole chip restarts** through the boot ROM, like after switching on: clock, units and pins go back to their start values, the program is loaded again. *derived*
- The always-on part (clock, spare bytes) keeps running. The ROM does not clear the RAM, it only overwrites the place where the program goes and starts the RAM controller again. So a start counter near the end of the
  RAM, for example at 0x7EFFF8, survives. *derived*
- It can be switched off (bit 15 = 0 with the keys). *derived*
- What happens to the power supply after it: see [power.md](power.md#restart-and-watchdog).

## Exceptions and interrupts

### Vectors

The processor takes exceptions at the usual ARM addresses, and there is RAM: the first 8 words of the program.

| Address | Exception | Address | Exception |
|---|---|---|---|
| 0x00 | start | 0x10 | data abort |
| 0x04 | undefined instruction | 0x14 | not used |
| 0x08 | SWI | 0x18 | IRQ |
| 0x0C | prefetch abort | 0x1C | FIQ |

Branches written there are enough. (The vectors of the boot ROM jump through six pointers at 0xF8400000 ... 0xF8400014; they only matter while the ROM itself runs.) *derived*

### Controller, base 0xD0100000

64 sources with the numbers 1 to 0x40. *derived, masks measured*

| Offset | |
|---|---|
| +0x20 | [external interrupts](#external-interrupts) |
| +0x24 | pin-change logic, not used |
| +0x28 | read: number of a waiting interrupt for IRQ, 0 = none |
| +0x2C | the same for FIQ |
| +0x30 | mask for the sources 0x21 to 0x40: source n is bit 0x40 − n. 1 = blocked |
| +0x34 | mask for FIQ. Only the sources 1 to 4 can use it: bit 4 − n. 1 = blocked |
| +0x38 | bit 0: 1 = everything blocked |
| +0x54 | mask for the sources 1 to 0x20: source n is bit 0x20 − n. 1 = blocked |
| +0x58 | reads 0x000C2040, never written |

**Set-up:** +0x54 = 0xFFFFFFFF, +0x30 = 0xFFFFFFFF, +0x34 = 0xF, +0x38 = 0. Then clear the mask bit of every source that has a handler. The masks are shared by all drivers, so change them with interrupts off.

**Handler:** read +0x28; if it is 0, leave; otherwise call the driver of this number and read again. The driver has to clear the flag **in its unit**; there is nothing to acknowledge in the controller, the number simply
disappears. A source without a handler has to be blocked, otherwise the loop never ends. *derived*

**If several interrupts wait, +0x28 shows the one with the highest number first.** *Measured with four timers at once: 0x31, 0x2A, 0x1C, 0x17.*

FIQ is not needed; the original does not use it.

### Sources

| No. | Unit | No. | Unit |
|---|---|---|---|
| 0x0E | I²C 1 (not used) | 0x28 | **I²C 0** (sensor) |
| 0x0F | sensor input, unit 0xD0500400 | 0x29 | timer 3 |
| 0x11 | **clock**: second, minute, hour | 0x2A | timer 2 |
| 0x13 | time base C | 0x2C | **image sensor unit** |
| 0x14 | time base B | 0x2F | **converter**, automatic mode |
| 0x15 | external interrupt 2 | 0x30 | **unit 0xD0F00000** |
| 0x16 | external interrupt 1 | 0x31 | timer 1 |
| 0x17 | timer 7 | 0x32 | timer 4 |
| 0x18 | timer 6 | 0x34 | **JPEG 1**, 0xD0400000 |
| 0x1B | unit 0xD1000000 | 0x35 | **USB device** |
| 0x1C | timer 5 | 0x37 | JPEG 0, 0xD0700000 |
| 0x1F | **scaler 1**, 0xD1400000 | 0x38 | **DMA**, all channels |
| 0x20 | **scaler 0**, 0xD1300000 | 0x39 | **timer 0** |
| 0x21 | clock: alarm and scheduler | 0x3A | sensor input, 0xD0500238 |
| 0x22 | time base A | 0x3B | **display**, picture is over |
| 0x23 | **always-on part** | 0x3D | **converter**, single conversion |
| 0x26 | **external interrupt 0** (TE of the panel) | 0x3F, 0x3E | **sound output**, left and right |
| 0x27 | pin change | 0x40 | **rotator** |

*derived. Bold = open on the home page of the running camera = measured.* Numbers that are missing were never used: 1 to 0x0D, 0x10, 0x12, 0x19, 0x1A, 0x1D, 0x1E, 0x24, 0x25, 0x2B, 0x2D, 0x2E, 0x33, 0x36, 0x3C.

### External interrupts

0xD0100020, reads 0x09:

| Bits | |
|---|---|
| 0, 1, 2 | external interrupt 0, 1, 2 on |
| 3, 4, 5 | edge for 0, 1, 2. Live 1 for number 0 |
| 6, 7, 8 | it has happened, w1c |

On this camera only number 0 is used, for the panel, see [display.md](display.md#tearing). *derived*

## Timers

Eight timers of 16 bits, base 0xC0020000 + 0x20 × n, n = 0 to 7. They count upwards; after 0xFFFF they start again at the reload value and set their flag.

| Offset | |
|---|---|
| +0x00 | control |
| +0x04 | output of a square wave: bit 0 = polarity, bits 15:14 = 3 switches it on. 0 otherwise |
| +0x08 | reload value = 0x10000 − number of counts. Writing it to a stopped timer also sets the counter; a running timer uses the new value after its next overflow (*measured*) |
| +0x0C | compare value of the square wave |
| +0x10 | counter, read only |

| Bits of control | | |
|---|---|---|
| 3:0 | source A: 0 = SYSCLK / 2 (72 MHz), 1 = SYSCLK / 256 (562.5 kHz), 2 = 32768 Hz, 3 = 8192 Hz, 4 = 4096 Hz, 5 = always 1 | *measured* |
| 6:4 | source B: 0 = 2048 Hz, 1 = 1024 Hz, 2 = 256 Hz, 3 to 6 = always 1, 7 = 50 Hz (nobody knows from where). The timer counts A and B together: with a clock as source A take 6, for a clock of B take A = 5 | *measured* |
| 9:8, 12:10 | only for measuring pulses, 0 | *derived* |
| 13 | 1 = runs | *measured* |
| 14 | 1 = interrupt on | *measured* |
| 15 | flag "overflow", w1c. In the interrupt write the control value with this bit = 1 | *derived* |

| Timer | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| Interrupt | 0x39 | 0x31 | 0x2A | 0x29 | 0x32 | 0x1C | 0x18 | 0x17 |

Order: control = 0, reload, clear the flag, unblock the interrupt, control.

| Purpose | Control | Reload | |
|---|---|---|---|
| 100 Hz with interrupt | 0x6061 | 0xEA07 (5625 counts of 562.5 kHz) | *measured, timer 0 of the original* |
| 2 kHz with interrupt; every second one is an exact millisecond | 0x6060 | 0x7360 (36000 counts of 72 MHz) | *measured, our own system tick* |
| free running, 562.5 kHz, for short waits | 0x2061 | 0 | *measured, timer 3 of the original* |

- 1 ms is 562.5 counts of SYSCLK / 256, so that source does not give an exact millisecond.
- **Waits:** read the counter of the free running timer, add up 16 bit differences. 562.5 counts are 1 ms, one round is 116 ms.
- **Square wave** (not tried): reload = 0x10000 − counts of a period, compare = reload + counts of the high part − 1; output pins with bits 8:7 of 0xC0000108.
- Used by the original: 0 system tick, 1 the wait while switching off, 3 waits, 4 sound. The ROM uses 5.

**Time bases**, 0xC0030000 + 4 × n, n = 0 to 2 (A, B, C): slow interrupts derived from 32768 Hz. Bits 3:0 rate, 13 on, 14 interrupt, 15 flag w1c. Not needed. Bits 1:0 choose the rate, bits 3:2 change nothing. *Measured:*

| Bits 1:0 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| A | nothing | 1 Hz | 2 Hz | 4 Hz |
| B | 8 Hz | 16 Hz | 32 Hz | 64 Hz |
| C | 128 Hz | 256 Hz | 512 Hz | 1024 Hz |

## Cache

One cache for code and data: 16 KB, 4 ways × 256 sets × lines of 16 bytes. Base 0xFF000000. *derived; "on" measured*

| Offset | |
|---|---|
| +0x00 | bit 0 = cache on, bit 1 = write buffer on, bit 2 = write-back. **3 = write-through**, used by the original. 7 = write-back, not tried |
| +0x04 | bit 0: option, 0. Bit 2: 1 = the tags can be read at 0xF7000000 + way × 0x100000 + set × 16 |
| +0x08 | command for one line: bits 11:4 set, bits 3:2 way |
| +0x0C | loads one line and locks it. Not needed |
| +0x10 | 1 = empty the write buffer. The processor waits until it is done |
| +0x18 | command for a whole way: bits 3:2 = way |
| +0x1C | length of a range in bytes, a multiple of 16 |
| +0x20 | command for this range: bits 29:4 = address. Writing it starts the command |

| Command | Value |
|---|---|
| forget (invalidate) | 0x80000001 + position |
| write back (clean) | 0x80000002 + position |

| What | How |
|---|---|
| switch on | +0x00 = 0, +0x04 = 0, +0x18 = 0x80000001, 0x80000005, 0x80000009, 0x8000000D, then +0x00 = 3 |
| forget a range | start rounded down, end rounded up to 16 bytes; +0x1C = length, +0x20 = (address & 0x3FFFFFF0) + 0x80000001 |
| after every command, if bits 1:0 of +0x00 are both 1 | +0x10 = 1 |
| switch off | interrupts off, +0x10 = 1, clear bits 1:0 of +0x00 |

When, in write-through mode:

| Situation | Needed |
|---|---|
| a unit (DMA, display, rotator, JPEG) reads what the processor has written | +0x10 = 1, nothing else: the data are in RAM |
| the processor reads what a unit has written | forget the range. Best twice: before the unit starts, so that no old line is there, and after it has finished, if somebody may have read the range meanwhile |
| new program code was copied | forget the range of the target, because instructions come from the same cache |

Buffers that units write into should start and end at a multiple of 16 bytes; otherwise neighbours in the same line suffer. In write-back mode the lines at both ends must be written back before they are forgotten.
The commands work on registers of their own that belong to all threads: do length + command with interrupts off.

**How fast is it?** *Measured with SYSCLK 144 MHz, write-through:*

| | MB/s |
|---|---|
| filling (`memset`, eight words at once) | 242 |
| reading words that are in the cache | 117 |
| reading one word of every line, nothing in the cache (counted: the whole lines) | 87 |
| DMA, RAM to RAM, 8 words at once | 75 |
| reading all words, nothing in the cache | 62 |
| copying (`memcpy`, eight words at once) | 51 |
| reading words past the cache, at 0x80000000 | 28 |

A line that is missing costs about 17.5 cycles. One access to a register of the always-on part takes 26 µs.

## Pins

### Electrical

Ports A to E = 0 to 4, base 0xC0000000 + 0x20 × port, one bit per pin.

| Offset | |
|---|---|
| +0x00 | level at the pin, read only |
| +0x04 | output value |
| +0x08 | direction, 1 = output |
| +0x0C | attribute |
| +0x10 | drive strength, 0 = normal, 1 = stronger |

| Direction | Attribute | Output value | Result | |
|---|---|---|---|---|
| 1 | 1 | 0 or 1 | output with this level | *measured* |
| 0 | 1 | any | input, floating | *derived, used for clock pins* |
| 0 | 0 | 1 | input, pull resistor up | *measured (I²C, card)* |
| 0 | 0 | 0 | input, pull resistor down | *derived* |
| 1 | 0 | 0 or 1 | output, inverted | *guess, never used* |

To make a clean output: output value first, then attribute, then direction. The registers belong to all drivers, so change bits with interrupts off.

### On this board

| Pin | | At the start | |
|---|---|---|---|
| 0x00 ... 0x07 | IOA0–7, data of the panel | | see [display.md](display.md#pins) |
| 0x10 ... 0x13 | IOB0–3, control lines of the panel | | |
| 0x14, 0x15 | IOB4 clock, IOB5 data of I²C 0 (sensor) | pull-up, strength 1 | *measured* |
| 0x20 | IOC0 | output, 0. Meaning unknown | *derived* |
| 0x24 | IOC4, belongs to the image sensor: 1 = the normal one, 0 = a second one that other models have. Set to 1 before the sensor is used for the first time, directly afterwards 0xD0000050 bits 3:0 = 0xA with bit 4 of the always-on register 0x03 = 0. Then it stays 1. Nobody knows whether the speaker needs it, too, see [sound.md](sound.md#amplifier) | output, 0 at the start, 1 while the camera runs | *derived, 1 measured* |
| 0x25 | IOC5, light of the screen, 1 = on | output, 0 | *measured* |
| 0x26 | IOC6, projector lamp, 1 = on | output, 0 | *measured* |
| 0x27 | IOC7, LED, 1 = on (*derived*) | output, 0 | *measured* |
| 0x2D, 0x2E, 0x2F | IOC13, 14, 15: D3, D1, D2 of the memory card | | *derived* |
| 0x30 ... 0x35 | IOD0–5, flash chip. **Never touch them** | as the ROM left them | *derived* |
| 0x39 | IOD9 | output, 0. Meaning unknown | *derived* |
| 0x3A, 0x3B, 0x3D | IOD10 CMD, IOD11 clock, IOD13 D0 of the memory card | CMD and D0 pull-up, clock floating | *measured* |
| 0x3C | IOD12, clock for the image sensor | strength 1 | *measured* |

All other pins stay as they are after a reset. Whole registers on the running home page (*measured*):

| Port | Output | Direction | Attribute | Strength |
|---|---|---|---|---|
| A | 0x2C | 0xFF | 0xFF | 0 |
| B | 0x3D | 0x0F | 0x0F | 0x30 |
| C | 0xB0 | 0xF1 | 0xF1 | 0 |
| D | 0x2401 | 0x0200 | 0x0A08 | 0x1000 |

### Which unit uses which pin

A pin belongs to a unit as soon as the unit is on and this selection points to it. Direction and attribute of the pins that a unit uses are mostly set by the unit itself; pull-ups are not. *derived; live values measured*

**0xC0000108**, live 0x01000200:

| Bits | Unit | Choices | Live |
|---|---|---|---|
| 3:2 | serial port, receive | 0 = A6, 1 = A4, 3 = C4 | 0 |
| 8:7 | square wave of the timers | pins unknown | 0 |
| 10:9 | SPI 0 | 0 = C3–C5, 1 = C12–C14, 2 = A4–A6, 3 = B1–B3 | 1 |
| 13 | control lines of the display | 0 = B1–B3, 1 = C8–C11 | 0 |
| 15:14 | variants of the flash pins | leave | 0 |
| 24:23 | memory card | 1 = B1–B3, 2 = D11 clock, D10 CMD, D13 D0, C14 D1, C15 D2, C13 D3 | 2 |
| 26:25 | I²C 0 (clock, data) | 0 = B4, B5; 1 = C12, C13; 2 = A4, A5 | 0 |
| 27 | data lines of the display | 0 = A0–A7, 1 = C0–C7 | 0 |
| 30 | flash pins D0–D5 | 0 = flash controller, 1 = SPI 0 | 0 |

**0xC000010C**, live 0x00408000:

| Bits | Unit | Choices | Live |
|---|---|---|---|
| 19:18 | serial port, send | 0 = A7, 1 = A5, 2 = D9, 3 = C5 | 0 |
| 23:20 | clock output for the sensor, one bit per pin | bit 20 = C9, 21 = D9, 22 = D12, 23 = B5 | D12 |
| 27:24 | a second clock on the same four pins | 0 | 0 |
| 15 | unknown | leave | 1 |

**Others:** 0xC0000114 (live 4) bit 0 = debug port on its pins, cleared at the start; leave bits 3 and 9 to the ROM. 0xC0000124 (live 0xAAAA) unknown. 0xC0000140 strap pins, read by the ROM.
0xC0000110 and 0xC000017C belong to the pin-change logic, which is not used.

## DMA

Four channels, n = 0 to 3, base 0xD0300000 + 0x40 × n. (The registers seem to have room for four more at 0xD0300200, but those do not exist: *measured*.) One interrupt for all: 0x38.

| Offset | |
|---|---|
| +0x00 | control, starts the transfer |
| +0x04 | source |
| +0x08 | target. Reads the current address, *measured* |
| +0x0C | number of units, 24 bits. Reads what is left, *measured* |
| +0x10 | block copy: units per line, 10 bits. 0 = normal copy |
| +0x14 | block copy with transparent colour: the colour (*guess*). 0 |
| +0x18 | bits 11:4: time limit, 0 = none; its unit is unknown. Bit 13: do not write units of the transparent colour |

| Common register | |
|---|---|
| 0xD03001F0 | bits 10:0: block copy: units from one line of the target to the next |
| 0xD03001F4 | request number of the channels, bits 3:0 of it: 4 bits per channel, channel 0 in bits 3:0 |
| 0xD03001F8 | bit 8 + n = bit 4 of the request number of channel n. Bit 0 = 1 |
| 0xD03001FC | bit n: channel n is finished, w1c. Bit 4 + n: it stopped because of the time limit. Bit 8 + n: it runs (*measured*) |

*derived unless marked*

| Bit of control | |
|---|---|
| 0 | on |
| 1 | read: busy |
| 2 | paced by the request of a unit |
| 3 | interrupt at the end |
| 6 | target address stays the same |
| 7 | source address stays the same |
| 8 | always 1 |
| 9 | reset of the channel |
| 10 | target is a unit |
| 11 | source is a unit |
| 13:12 | size of a unit of data: 0 = 8 bits, 1 = 16, 2 = 32 |
| 14 | always 1 together with bit 10 or 11 |
| 15 | read: status, toggles while running |
| 17:16 | burst: 0 = none, 1 = 4 units, 2 = 8 units |

| Kind of transfer | Control = sum of |
|---|---|
| RAM or flash window → RAM | 0x0109 + size + burst |
| unit → RAM | 0x498D + size + burst. *Measured for the microphone: 0x598F with 16 bits* |
| RAM → unit | 0x454D + size + burst |
| fill the RAM with one value | 0x0189 + size + burst; the source is the address of the value |
| stop, off | 0x0200 |

Size: 0, 0x1000 (16 bits) or 0x2000 (32 bits). Burst: 0x20000 if the count is a multiple of 8, 0x10000 if it is a multiple of 4, else 0. No burst for endless streams and for the requests 0x19 to 0x1B.
Copying words with the largest burst is 0x22109. Source and target have to be aligned to the size.

| Request | Unit | Register |
|---|---|---|
| 0x00 / 0x01 | serial port 0, out / in | 0xC0060000 |
| 0x02 / 0x03 | serial port 1, out / in | 0xC0070000 |
| 0x06 / 0x07 | SPI 0, out / in | 0xC0090008 / 0xC0090010 |
| 0x08 / 0x09 | SPI 1, out / in | 0xC00A0008 / 0xC00A0010 |
| 0x0A | sound output, left. *measured* | 0xC00E0004 |
| 0x0B | sound output, right | 0xC00E0024 |
| 0x0C | memory card controller 0, out / in | 0xC0250000 / 0xC0250004 |
| 0x0D | converter, automatic mode | 0xC00D0010 |
| 0x0E / 0x0F | sound unit 0, out / in. In = microphone, *measured* | 0xC0200004 / 0xC0200014 |
| 0x10 / 0x11, 0x12 / 0x13, 0x14 / 0x15 | sound units 1, 2, 3 | the same with 0xC021, 0xC022, 0xC023 |
| 0x18 | **memory card controller 1** (the one of this camera), out / in. *measured* | 0xC0260000 / 0xC0260004 |

**Set-up once:** for all four channels control = 0x200, count, +0x10, +0x14, +0x18 = 0; 0xD03001F0 = 0, 0xD03001F4 = 0x76543210, 0xD03001F8 = 1, 0xD03001FC = 0xFFFFFFFF.

**One transfer:**

| Step | |
|---|---|
| 1 | control = 0x200 |
| 2 | 0xD03001FC = bit n (old flag away) |
| 3 | source, target, count |
| 4 | +0x18: time limit in bits 11:4, bit 13 = 0; +0x10 = 0 |
| 5 | transfers with a unit: request number into 0xD03001F4 and 0xD03001F8. All channels share these two, so interrupts off |
| 6 | cache: [see above](#cache) |
| 7 | control |
| 8 | end: interrupt 0x38 or bit n of 0xD03001FC. Look at bit 4 + n too: 1 = broken off |
| 9 | write bit n to 0xD03001FC, control = 0x200 |

- Time limits used: 0xFF for copies in RAM by the ROM and in a few other places, 0x40 for the memory card (*measured*), 0 for sound and copies otherwise.
- **Endless streams** (sound): do not reset the channel at the end. In the interrupt clear the flag, then write source, target and count of the next piece. Better: write it one piece ahead, then there is no gap, see [sound.md](sound.md#several-buffers-without-a-gap). The control register stays as it is. *derived*
- **Block copy** (a rectangle into a picture): +0x10 = width, 0xD03001F0 = width of the target picture, count = width × height, all in units of 16 bits; control 0x1109. The source is packed without gaps. Only one block copy at a time,
  because 0xD03001F0 is shared. *derived*
- DMA works on addresses in RAM, in the flash window and in units; whether it reaches the RAM inside of the chip is unknown.
- **Never break off a copy: wait for its end before control = 0x200.** *Measured:* if a copy (RAM to RAM or flash window to RAM) with 4 or 8 units at once is stopped by the reset bit while it runs, all other channels stand
  still from then on. Transfers with a unit get no request any more, copies do not end, and this lasts until the chip gets a real reset or the same channel has made another copy; a program that is only started again
  over USB finds the DMA like that. 24 of 24 times with 4 or 8 units at once, 0 of 12 with one unit at once. Two test programs that broke off copies and started new ones quickly stopped the whole chip. Breaking off a transfer with a
  unit does no harm (more than 200 times with the memory card).

## Bus priorities

Written once at the start. Probably the order in which the units get the RAM, or limits for it. Nobody knows what happens without them (*guess: more trouble with sensor and display under load*). *derived, measured*

| Register | Value | Register | Value | Register | Value |
|---|---|---|---|---|---|
| 0xD0200080 | 0x8F | 0xD02000A4 | 0x01 | 0xD02000CC | 0x8F |
| 0xD0200084 | 0x0F | 0xD02000A8 | 0x8F | 0xD02000DC | 0x8F |
| 0xD0200088 | 0x8F | 0xD02000AC | 0x01 | 0xD02000E0 | 0xBF |
| 0xD020008C | 0x01 | 0xD02000BC | 0x8F | 0xD02000E4 | 0xBF |
| 0xD0200090 | 0x0F | 0xD02000C0 | 0x8F | 0xD02000E8 | 0xBF |
| 0xD02000A0 | 0x03 | 0xD02000C4, 0xD02000C8 | 0x8F each | 0xD02000EC | 0x01 |

## Saving power

- **There is no known way to let the processor sleep.** The ARM7TDMI has no instruction for it, and no register of this kind was found. The original simply loops when it has nothing to do. *derived*
- What the original does to save power: screen light off, lamp off, sensor clock and gates off when no picture is needed, camera off after some minutes.
- Lower SYSCLK in operation: not tried. All dividers (timers, sensor, microphone, flash chip) follow it, and the RAM timing has to fit.

## Still to be measured

| Question | How |
|---|---|
| **Watchdog: how long is each value 0 to 7?** | write the counter of the always-on part (32768 Hz, [power.md](power.md#time)) into the RAM that nobody clears, again and again, without feeding; after the restart compare it with the current counter |
| Does the RAM keep its content through a watchdog restart? | fill some KB at the top of the RAM with a pattern, restart, count wrong bits. Also with a pattern that lies there for some seconds |
| Is the watchdog really on at the first instruction? | read 0xD0000028 |
| Do the RAM areas inside of the chip survive a restart? How large are they really? | pattern |
| Which gates belong to which unit? | clear one bit after the other while the unit works |
| Which of the steps 7 to 10, 15, 16, 19 of the start are needed? | leave them out one by one |
| Unit of the time limit of the DMA | request number without a unit that answers, time until bit 4 + n |
| Write-back mode of the cache: faster, reliable? | same picture routine with 3 and with 7 |
