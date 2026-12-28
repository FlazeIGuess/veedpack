# Camera: from the dots to a picture in RAM

The receiving part behind the [MIPI receiver](camera.md#mipi-receiver). How the sensor is started and in which order everything is switched on is in [camera.md](camera.md).

[Overview](#overview) · [Smallest set](#smallest-set) · [Switching on](#switching-on) · [Front end](#front-end) · [Control](#colour-processor-control) · [Units](#colour-processor-units) ·
[Crop and reduce](#crop-and-reduce) · [Scaler](#scaler) · [Formats](#picture-formats) · [Interrupts](#interrupts) · [Changing the size](#changing-the-size) · [Digital zoom](#digital-zoom) ·
[Raw dots](#raw-dots-in-ram) · [Statistics](#statistics) · [Exposure and white balance](#automatic-exposure-and-white-balance) · [A good picture](#a-good-picture-step-by-step) · [Check list](#check-list) · [To be measured](#to-be-measured-on-the-camera)

## Overview

| Block | Base | Interrupt | Job |
|---|---|---|---|
| front end | 0xD0800600 | 0x2C | cuts a window out of the picture of the sensor |
| colour processor | 0xD0800000 | 0x2C | makes colours from raw dots, crops, reduces, collects statistics |
| table window | 0xD0800800 | | tables of the colour processor |
| scaler 1 | 0xD1400000 | 0x1F | takes the pictures of the colour processor, changes size and format, writes RAM |
| scaler 0 | 0xD1300000 | 0x20 | the same from RAM to RAM |

On this page `+0x0D0` means 0xD08000D0 (front end: `+0x620` = 0xD0800620), and in the chapter about the scaler `S+0x10` means 0xD1400010 or 0xD1300010.

The units of the colour processor in the order of the dots:

| | Unit | Switch | Value for "does nothing" |
|---|---|---|---|
| 1 | black level | +0x0D0 bit 6, +0x018 bit 15 | both 0 |
| 2 | lens shading | +0x194 bit 7 | 0 |
| 3 | dead dots and noise of the raw dots | +0x180 | **has to be on**: one of bits 7:5 has to be 1, see [below](#dead-dots-noise-edges) |
| 4 | white balance | +0x0D0 bit 7 | 0, or all gains 0x40 |
| 5 | gamma | +0x0D0 bit 8 | 0 |
| 6 | demosaicing (raw dots → colours) | +0x0F0 | has to be on |
| 7 | colour matrix | +0x12C bit 11 | 0 |
| 8 | brightness curve | +0x0D0 bits 2:0 | 0 (*guess*), or 3 with a linear table |
| 9 | edges | +0x110 bit 0 | 0 |
| 10 | brightness, saturation, hue | +0x154 bit 4 | 0 |
| 11 | noise of brightness and colour | +0x28C bits 1:0, +0x2F0 bits 1:0 | 0 |
| 12 | crop, reduce | +0x0D8, +0x0B8 | 0, 0x110 |

*1, 2, 4, 5, 6: order derived from the places where raw dots can be taken out. Places of 3, 8, 9, 10, 11: guess.* Gamma works on the raw dots, **before** the colours are made. All switches are 0 after a reset (*measured, but with the clock of the unit off; write them anyway*).

## Smallest set

960 × 720 dots from the middle, colours as they come. Scaler 1 makes 320 × 240 out of it. All values are those of the running camera in video mode (*measured*), only the units that are not needed are switched off here
(*derived: their value after a reset*).

| Register | Value | |
|---|---|---|
| +0x600 | 0x10 | |
| +0x610 | 0x04 | value after a reset is 0x1000, so write the whole register |
| +0x61C, +0x638 | 0 | |
| +0x620, +0x624 | 0x00020500, 0x000202D0 | [window](#front-end) |
| +0x63C | 0x1FF | |
| +0x650 | 0x1002 | dots come from MIPI, raw |
| +0x654, +0x658 | 0x00002002, 0x002D0500 | |
| +0x664 | 0x3F | |
| +0x010 | 2 | order of the colours |
| +0x154 | 0x2000 | |
| +0x240 | 0xC320 | |
| +0x0EC, +0x0F0, +0x0F4 | 0xF00C, 0x3F, 0 | demosaicing |
| +0x0D0 | 0x10 | bit 4 is always 1 |
| +0x0C0, +0x0C4, +0x0C8, +0x0CC | 0x40 each | value after a reset is not neutral |
| +0x0D4 | 0x40 | |
| +0x12C | 0x60 | matrix off (bit 11 = 0) |
| +0x180 | 0x20 | one of bits 7:5 has to be 1 (*measured*) |
| +0x080, +0x110, +0x140, +0x194, +0x28C, +0x2F0 | 0 | |
| +0x0D8, +0x0DC, +0x0E0, +0x0E4, +0x0E8 | 1, 0xA0, 0x3C0, 0, 0x2D0 | [crop](#crop-and-reduce) |
| +0x0A8, +0x0AC, +0x0B0, +0x0B4, +0x0B8 | 0, 0, 0, 0, 0x110 | no reducing |
| +0x170, +0x178, +0x198 | 0x280, 0x3C0, 0x02D00500 | |
| +0x208, +0x224, +0x230 | 0x13C0, 0x28, 0x8A0 | |
| +0x304, +0x30C, +0x324 | 0x002D03C0, 0x002D03C0, 0 | |
| +0x228 | 0x90 = stopped, 0xA0 = run | bit 7: the way to the scaler is open |

The picture is dark, green and pale. That is normal without white balance, gamma and matrix.

## Switching on

| Step | |
|---|---|
| 1 | +0x17C = 1, then 0; bit 8 of +0x664 = 1, then 0 (reset of colour processor and front end) |
| 2 | bits 5:4 of +0x228 = 1 (stop) |
| 3 | +0x278, +0x300, +0x308, +0x310, +0x418, +0x41C = **0xF8500000**. This address means "no RAM" for all units of this page |
| 4 | +0x158 = 0, +0x164 = 0xFF, +0x680 = 0, +0x67C = 1 (interrupts off, flags cleared) |
| 5 | +0x610 bit 2 = 1, +0x600 bit 4 = 1, +0x63C = 0, +0x664 bits 3:0 = 1, then bit 4 = 1 |
| 6 | both reset pulses again, then all values of the front end and of the units, size, tables |
| 7 | [interrupts](#interrupts) on; +0x600 bit 8 = 1 (the running camera shows 0 there again, meaning unknown) |
| 8 | MIPI receiver and sensor, see [camera.md](camera.md#start-and-stop) |
| 9 | bits 5:4 of +0x228 = 2 (run) |

*derived*

## Front end

| Register | Value | |
|---|---|---|
| +0x600 | 0x10 | bit 4 = 1 |
| +0x610 | 4 | bit 2 = 1. Bits 8, 9, 12: polarity of the sync signals of a parallel sensor, 0 |
| +0x61C | 0 | bits 5:4 = 0 |
| +0x620 | first dot << 16 + width | 2, 1280 |
| +0x624 | first line << 16 + height | 2, 720 |
| +0x638 | 0 | options for sensors that send finished colours |
| +0x63C | 0x1FF | bits 8:0, meaning unknown (0x1E0 for finished colours) |
| +0x650 | 0x1002 | bit 12 = 1: MIPI, 0: parallel. Bits 1:0: 2 = raw, 1 = finished colours. Bits 19:16 = 0 |
| +0x654 | first line << 12 + first dot | |
| +0x658 | height << 12 + width | |
| +0x664 | 0x3F | bits 4:0 = 1. Bit 8 = reset, 1 then 0 |
| +0x67C, +0x680 | | flags (w1c) and their switches, bit 0 = picture event of the front end, once per picture (*measured*). Bit 1 comes together with it, meaning unknown |

*derived, values measured.* +0x66C to +0x678 belong to a detector for movement that is not used.

- The window starts at dot 2, line 2, although the sensor sends only 1280 dots per line: then the last two columns do not exist. The crop to 960 columns hides it. For pictures with all 1280 columns try start 0, 0; an even start does not change the order of the colours. *guess*

## Colour processor: control

| Register | Value | |
|---|---|---|
| +0x000 | | selects a table for the table window: number + number << 8. 0 = none |
| +0x010 | 2 | bits 1:0 = order of the colours, 4 possibilities |
| +0x154 | | bits 2:0 = 0 for raw dots |
| +0x170 | 0x280 | unknown |
| +0x178 | width after the crop | |
| +0x17C | 1, then 0 | reset |
| +0x198 | height << 16 + width | size of the picture from the front end |
| +0x208 | 0x1000 + width | width behind the reducing unit |
| +0x224 | 0x28 | unknown |
| +0x228 | 0xA0 | bits 5:4: 1 = stop, 2 = run. Bit 7 = 1: the pictures go to scaler 1. Bit 1 = 0 (1 for sensors with finished colours) |
| +0x230 | 0x8A0 | bit 11 = on, bits 8:0 = 0xA0. Something of the output buffer (*guess*). It is written again after every change of the size |
| +0x240 | 0xC320 | bits 15:14 = 3: order of the bytes of 4:2:2 at the output, 4 possibilities (*guess*). Bits 9:8 = 3 after a reset. Bits 5:0: 0x20 = finished picture; other values see [Raw dots](#raw-dots-in-ram) |
| +0x2A4 | | a running counter, read only |

**Table window:** +0x000 = number + number << 8, write the words from 0xD0800800 on (32 bits each, one after the other), then +0x000 = 0. *derived*

- The tables contain anything after power on: load the table of a unit before the unit is switched on. *derived*
- Load tables while the processor is stopped or directly after the picture event. *guess*

## Colour processor: units

### Black level and white balance

| Register | |
|---|---|
| +0x0D0 | bit 6 = black level on, bit 7 = white balance on, bit 8 = gamma on, bit 4 = always 1 |
| +0x004 | 3 (bit 3 = 1: automatic black level, not used) |
| +0x018 | bit 15 = on, bits 10:0 = offset for all colours, two's complement (*guess*). 0 = does nothing |
| +0x0C0, +0x0C4, +0x0C8, +0x0CC | red, green, blue, second green. Bits 8:0 = **gain, 0x40 = 1.0**; bits 19:12 = own offset of this colour |
| +0x0D4 | gain for all colours, 0x40 = 1.0 (0x20 after a reset) |

*derived; the running camera has red 1.27, green 1.0, blue 1.95 in a normal room (measured).* Largest gain 0x1FF = 8.0. Change the gains in the picture event, otherwise a picture gets two colours.
+0x008, +0x020 to +0x028 and +0x040 to +0x04C belong to the automatic black level and can stay as they are.

### Gamma

Table 0x0202, 128 words, switch +0x0D0 bit 8. It turns 10 bits (0 to 1023) into 8 bits, the same for all colours. *derived, checked with the values of the running camera*

Word n contains the results for the inputs 8n to 8n + 7: one value and seven steps.

| Bits | 7:0 | 9:8 | 11:10 | 13:12 | 15:14 | 17:16 | 19:18 | 23:20 |
|---|---|---|---|---|---|---|---|---|
| | result for 8n | step to 8n+1 | to 8n+2 | to 8n+3 | to 8n+4 | to 8n+5 | to 8n+6 | to 8n+7 |

- Does nothing (result = input ÷ 4): word n = 2n + 0x4000.
- A step can be at most 3, the last one at most 15. A steeper curve is limited inside of a word and is right again at the next word.
- Own curve: the sRGB standard curve fits. For x = input ÷ 1023: 12.92 × x below 0.0031308, otherwise 1.055 × x^(1/2.4) − 0.055, times 255. With the limits above only the results of the inputs 3 and 4 are wrong, by 1 (*calculated*). A pure power curve with 1/2.2 is up to 9 too low for the inputs 1 to 6 and exact above.

### Brightness curve

Table 0x0E0E, 64 words = 256 bytes, lowest byte first: byte n = new brightness for the brightness n. Does nothing: 0x03020100, 0x07060504 and so on. *derived*

+0x0D0 bits 2:0: 3 = this table (running camera), 0 = off (*guess*), 2 = another curve that uses +0x01C (0x80; *guess*). Good for contrast: an S-shaped curve; for brightness: a shifted one.

### Demosaicing

| Register | Value | |
|---|---|---|
| +0x0EC | 0xF00C | bits 7:0 lower, bits 15:8 upper threshold for finding the direction of edges (*guess*) |
| +0x0F0 | 0x3F | bits 3:0 = 0xF, bits 4 and 5 = 1, bits 6 and 7 = 0. It is 0 after a reset, so it has to be written |
| +0x0F4 | 0 | bits 2:0 |
| +0x140 | bit 7 = 0 | |

*derived, values measured*

### Colour matrix

| Register | Bits 9:0 | Bits 21:12 |
|---|---|---|
| +0x11C | red from red | red from green |
| +0x120 | red from blue | green from red |
| +0x124 | green from green | green from blue |
| +0x128 | blue from red | blue from green |
| +0x12C | blue from blue | bit 11 = matrix on |

Numbers have 10 bits, two's complement, **0x40 = 1.0**. *derived* Does nothing: +0x11C = 0x40, +0x120 = 0, +0x124 = 0x40, +0x128 = 0, +0x12C = 0x840. The three numbers of a row have to add up to 0x40, otherwise grey gets a colour.
Red and blue could be swapped; test it with a red object. How to get own numbers: see [A good picture](#a-good-picture-step-by-step).

### Brightness, saturation, hue

Switch: +0x154 bit 4.

| Register | Bits 7:0 | Bits 15:8 | Bits 23:16 |
|---|---|---|---|
| +0x00C | added to the brightness, signed | added to Cb, signed | added to Cr, signed |
| +0x014 | factor of the brightness: 0x80 on the running camera, 0x40 after a reset. The original only uses 0, 0x40, 0x80, 0xC0 | factor of Cb, **0x20 = 1.0** | factor of Cr, 0x20 = 1.0 |
| +0x14C | hue of Cb: how much Cr is added, 0x40 = 1.0 | how much of Cb itself stays, 0x40 = 1.0 | |
| +0x150 | hue of Cr: how much Cb is added | how much of Cr itself stays | |

**No change is 0x4000 in both** +0x14C and +0x150. With 0 a colour is missing completely (*measured:* +0x14C = 0 made Cb = 128 everywhere, +0x150 = 0x0040 put Cb into the place of Cr). To turn the hue by an angle: sine in bits 7:0, with opposite signs in the two registers, cosine in bits 15:8. The factors of saturation and matrix multiply: with 96, −16, −16 and 0x2D all colours are 2.46 times as strong as those of the raw dots (*measured*).

Saturation: the same factor in both halves; the running camera has 0x2D = 1.4.

### Lens shading

+0x194: bit 7 = on, bits 4:0 = step of the table (0xF on the running camera). Three tables: 0x1919 and 0x1A1A with 512 words each contain gains with 0x100 = 1.0, for 4 colours × 32 columns × 8 rows, even columns in the first and odd columns in the second table;
0x1C1C contains positions (32 + 16 + 8 words from the words 0, 32 and 48 on), and their meaning is only partly understood. *derived*

The original uses it. **Leave it off**: +0x194 = 0. If the corners are too dark, photograph a white wall first and measure how much. An older unit of the same kind (+0x080 to +0x09C, tables 0x1414 and 0x1515 to 0x9898) stays off, too.

### Dead dots, noise, edges

**The first unit has to run:** with bits 7:5 of +0x180 = 0 the colour processor delivers one picture and stands still 71 lines into the next one: no picture event, no white balance sums, nothing arrives at the scaler. Only a reset helps then. The front end and the brightness cells go on, so it looks alive. Bit 5, 6 or 7 alone is enough, bits 4, 8 and 21:20 are not (*measured, all of it with 960 × 720*).

The others can stay off. Values of the running camera as a start for own tests. *derived, values measured*

| Unit | Registers |
|---|---|
| dead dots and noise of the raw dots | +0x180 = 0x003001F0: bits 7, 6 and 5 (with 4) are three switches, bits 16:8 = 1, bits 23:20 = 3. +0x184, +0x188, +0x18C, +0x190 are thresholds and weights. +0x198 = size of the picture |
| noise after demosaicing, part 1 | +0x28C: bits 1:0 = on for two parts (brightness and colour, *guess*), bit 2, bits 7:4, bits 27:16 = **width of the output**, bit 31 = on. After every change write bit 30 = 1 and then 0. +0x290 = four thresholds, table 0x0101 with 32 words |
| part 2 | +0x2F0: bits 1:0 = on, bits 5:4, 9:8, 15:12, 25:16 = strengths, bit 30 as above, bit 31 = on. +0x2F4 = 0x10, table 0x1D1D with 16 words |
| edges | +0x110 bit 0 = on, bits 1, 2, 4 = parts, bit 4 with table 0x0404 (256 values of 8 bits). +0x100, +0x104, +0x108 = 3 × 3 filter, 4 bits per number, bit 3 of each = minus. +0x10C, +0x114. **Off in the original** |

## Crop and reduce

First the crop, then reducing. This unit can only make a picture smaller.

| Register | |
|---|---|
| +0x0DC, +0x0E0 | first dot, width |
| +0x0E4, +0x0E8 | first line, height |
| +0x0D8 | bit 0 = 1 if the first dot is not 0, bit 1 = 1 if the first line is not 0 |
| +0x0B0 and +0x0B4 | horizontal factor: out × 65536 ÷ in, rounded down, **+ 1**. 0 if nothing is reduced |
| +0x0A8 and +0x0AC | vertical factor: (out **+ 3**) × 65536 ÷ in, rounded down. 0 if nothing is reduced |
| +0x0B8 | bit 11 = horizontal on, bit 7 = vertical on; bits 8 and 4 = 1 always |
| +0x170, +0x178 | 0x280, width after the crop |
| +0x208 | 0x1000 + width of the output |
| +0x28C bits 27:16 | width of the output (only if this unit is on) |
| +0x304 and +0x30C | height << 12 + width of the output |

| | 960 × 720 | 640 × 480 |
|---|---|---|
| +0x0A8, +0x0AC | 0 | 0xABBB |
| +0x0B0, +0x0B4 | 0 (running camera: 0xC001, without effect) | 0xAAAB |
| +0x0B8 | 0x110 | 0x990 |

*derived; both sizes measured.* 320 × 240 (factors 0x5556, 0x5666) and 1280 × 720 without crop (+0x0D8 = 0, +0x0E0 = 0x500, +0x178 = 0x500, +0x208 = 0x1500) follow the same rules; the original knows both but does not use them. *not tried*

## Scaler

Two equal units. S = 0xD1400000 (scaler 1, camera, interrupt 0x1F) or 0xD1300000 (scaler 0, RAM to RAM, interrupt 0x20). *All of this chapter is derived; the registers were not read on the running camera yet.*

### Registers

| Offset | |
|---|---|
| S+0x00 | bit 0 = start / runs. Bit 1 = next block of the source (only if the source comes in blocks). Bit 2 = reset. Bit 3 = go on after both output buffers were full. Bits 6:4 = source: 0 = colour processor, 1 = another sensor input, 4 = RAM. Bits 10:8 = format of the first output: 0 = 4:2:2, 4 = RGB565, 6 = 4:2:0. Bit 12 = 1: follow the pictures of the camera. Bits 19:16 = format of the source: 0 = 4:2:2, 6 = 4:2:0. Bit 27 = 1 if the output is narrower than the source. Bits 31:28: write 1 = use the changed registers from the next picture on, reads 0 when it is done |
| S+0x04 | colour around the picture, bits 23:0 = 0x008080 (black), bit 31 = on. 0 for the camera |
| S+0x08 | bits 12:0 = width of the output − 1; bits 28:16 = dots to skip after every line of the output (for a picture inside of a larger one) |
| S+0x0C | bits 12:0 = height of the output − 1; bit 17 = 1 if the output is wider than the source |
| S+0x10, S+0x14 | horizontal, vertical step, see below |
| S+0x18, S+0x1C | first dot, first line of the source, << 16 |
| S+0x20, S+0x24 | width − 1, height − 1 of the source |
| S+0x28, S+0x2C | first output: address of buffer A, buffer B. Reads the address; bit 0 = 1 means: written too late, not accepted |
| S+0x30 | bits 12:0 = lines per output buffer = height of the output. Bits 18:16 = 0: the source is one whole picture (other codes: it comes in blocks of 8 to 256 lines). Bit 23 belongs to it, 0. All other bits 0 |
| S+0x34 | 0 |
| S+0x38 | 0x8060 (*measured*) |
| S+0x3C | bit 16 = average horizontally, bit 17 = average vertically. Bits 28:24 = 0 |
| S+0x48 | address of the source in RAM |
| S+0x4C | second output: bits 12:0 = lines per buffer; bit 14 = 1: follow the camera; bits 28:16 = skip |
| S+0x50 to S+0x74 | two windows with a colour key, not used, 0 |
| S+0x78, S+0x7C | second output: address of buffer A, buffer B, same rules as S+0x28 |
| S+0x80 | interrupts on, same bits as the flags. 0xFFFFBFFF for all but bit 14 |
| S+0x84 | flags, write back what was read to clear them |
| S+0xA0 | bit 28: 1 = buffer A is being filled, 0 = buffer B |
| S+0xB0, B4, C0, C4, D0, D4 | windows for clipping, 0 = off |
| S+0xC8 | filter. Camera: bits 16, 13:12, 9:4 and 1:0 replaced by 0x2181. RAM to RAM: bit 16 = 1 = filter off |

**Steps** (*in* = the part of the source that is used, *out* = output; +1 if the division has a remainder):

| Case | S+0x10 / S+0x14 | S+0x3C |
|---|---|---|
| smaller, whole source | out × 65536 ÷ in | bit 16 / 17 = 1 |
| larger or equal, or first dot / line not 0 | in × 65536 ÷ out | bit 16 / 17 = 0 |

Reducing with the second row works, too, but then dots are left out instead of averaged; the original does it for jobs from RAM to RAM.

Examples: 960 → 320 whole: 0x5556 with averaging. 640 → 320 whole: 0x8000 with averaging. 480 of 960 dots → 320: start 240 << 16, step 0x18000, no averaging.

| Flag | |
|---|---|
| 0 | everything is written to RAM |
| 1 | picture done (use this one for jobs from RAM to RAM) |
| 5, 6 | first output: buffer A, buffer B is complete |
| 8 | block of the source used up |
| 15 | changed registers were taken over |
| 17 | second output: end of the camera picture |
| 18, 19 | second output: buffer A, buffer B is complete |
| 7, 11, 14 | others, not needed |

### From the camera to RAM

Example 960 × 720 → 320 × 240 RGB565, only the first output.

| Step | |
|---|---|
| 1 | +0x228 bit 7 = 1 and 0xD0500240 bit 24 = 1 (*both measured*) |
| 2 | S+0x00 = 4, S+0x80 = 0, S+0x84 = 0xFFFEFFFF, S+0x00 = 0. Then 0 into S+0x04, 08, 0C, 18, 1C, 30, 34, 3C, 50, 60, B0, B4, C0, C4, D0, D4 |
| 3 | S+0xC8 = 0x2181 (keep the other bits) |
| 4 | S+0x20 = 959, S+0x24 = 719, S+0x08 = 319, S+0x0C = 239, S+0x10 = S+0x14 = 0x5556, S+0x3C = 0x00030000 |
| 5 | S+0x30 = 240, S+0x38 = 0x8060 |
| 6 | S+0x4C = 0x4020, S+0x78 = S+0x7C = 0xF8500000 (second output thrown away) |
| 7 | S+0x28 = buffer A, S+0x2C = buffer B. Forget their cache ranges |
| 8 | S+0x00 = 0x08001400 (source 0, input 0, output 4, bit 12, bit 27) |
| 9 | S+0x80 = 0xFFFFBFFF for interrupts, 0 for looking at the flags |
| 10 | S+0x00 = 0x08001401 |

The unit fills A, B, A, B ... In the interrupt: read S+0x84, write it back, then

| Flag | |
|---|---|
| 5 | the address in S+0x28 is a finished picture. **Write a new address at once**: a free buffer, or 0xF8500000 if there is none. Then the next picture for this place is thrown away and nothing is overwritten |
| 6 | the same with S+0x2C |

- There is one picture time (40 ms) to hand in the next buffer. If nothing is written, the unit fills the old buffer again (*guess*). Three buffers are enough for a smooth live picture: two in the unit, one on the screen.
- A and B may be the same address. *derived from jobs from RAM to RAM*
- If bit 0 of S+0x28 or S+0x2C reads 1 after writing, the address came too late; write it again at the next flag. *derived*
- **Stop:** write 0xF8500000 instead of new buffers until both registers have it, then S+0x00 = 0, S+0x80 = 0, S+0x84 = 0xFFFEFFFF.
- **Program too slow:** pictures are lost, nothing else happens. Sensor and colour processor go on.

**Second output:** the picture in the size of the source, always 4:2:0 in the [compact order](#picture-formats), at the same time as the first output. The original feeds the JPEG unit with it, see [jpeg.md](jpeg.md#while-the-picture-is-still-arriving).

| Use | S+0x4C | Buffers |
|---|---|---|
| video 960 × 720 | 0x4020: blocks of 32 lines | 46 080 bytes each; the original uses 6 of them in turn. 720 lines = 22 blocks and one with 16 lines. One block lasts 1.7 ms, and a new address has to be there within this time |
| photo 640 × 480 | 0x4000 + 480: one block | 460 800 bytes. Hand in the address and wait for the flag of this buffer, then write 0xF8500000 again. The original waits for the flags 0 and 1 and stops the unit |

### From RAM to RAM

The same registers of scaler 0: steps 2 to 5 with the sizes of the job, S+0xC8 bit 16 = 1, S+0x04 = 0x80008080, S+0x48 = source, S+0x28 = S+0x2C = target, S+0x00 = formats and source 4 (bit 12 = 0, S+0x4C bit 14 = 0), then bit 0.
Wait for flag 1, then S+0x00 = 0. Before the start empty the write buffer of the cache, afterwards forget the range of the target, see [system.md](system.md#cache).

The original reads 4:2:2 and 4:2:0 this way and writes RGB565 and 4:2:0. RGB565 cannot be a source, see [scaler.md](scaler.md#formats).

## Picture formats

| Format | Layout | |
|---|---|---|
| RGB565, code 4 | half words, red in the upper bits; the screen takes them without a change | *measured on the screen* |
| **4:2:0 compact**, code 6 | two rows of the picture become three lines of *width* bytes: brightness of the upper row, then Cb, Cr, Cb, Cr ... (one pair for 2 × 2 dots), then brightness of the lower row. Size width × height × 1.5 | *measured on stored pictures of the camera* |
| 4:2:2, code 0 | 4 bytes for 2 dots: colour, Y of the left dot, other colour, Y of the right dot. Size width × height × 2 | *derived from what the JPEG unit wants. Cr first and the same order in the scaler are guesses* |

Brightness and colours use the whole range 0 to 255, as in JPEG: R = Y + 1.402 (Cr − 128), G = Y − 0.344 (Cb − 128) − 0.714 (Cr − 128), B = Y + 1.772 (Cb − 128). *measured*

- Both layouts byte by byte, and what the JPEG unit needs in addition (start of a buffer, multiples of 16): [jpeg.md](jpeg.md#pictures-in-ram).
- Width: multiple of 16, height: multiple of 2; the original uses nothing else. Buffers: start and size multiple of 16 bytes because of the [cache](system.md#cache). *guess that nothing more is needed*
- Mirrored or turned pictures: no such setting was found in the colour processor and in the scaler. Mirror with register 0x12 of the [sensor](camera.md#starting-the-sensor), turn by 90° with the [rotator](display.md#rotator).

## Interrupts

Interrupt 0x2C, shared by front end and colour processor.

| Register | |
|---|---|
| +0x158 | switches of the colour processor, running camera 0x9C |
| +0x164 | its flags, w1c |
| +0x248 | who has called: bit 0 = colour processor, bit 1 = front end |
| +0x67C, +0x680 | flag and switch of the front end, bit 0 |

| Bit of +0x158 and +0x164 | | Used |
|---|---|---|
| 1 | second white balance statistics ready | no |
| 2 | brightness cells ready | yes |
| 3 | error, probably dots were lost. The original only counts it, so the next picture is good again | yes |
| 4 | **picture event**, once per picture. The time for changing sizes and gains | yes |
| 6 | buffer of the RAM output of the colour processor | no |
| 7 | white balance sums ready | yes |
| 0, 5 | unknown | no |

*derived; switches measured.* Handler: read +0x164 and write the value back, the same with +0x67C, then do the work. To switch one on: clear its flag first, then set its bit.

For a live picture only the interrupt of the scaler is needed. Interrupt 0x2C is needed for the statistics, for changing gains and sizes.

## Changing the size

The sensor goes on. Do it in the picture event (bit 4 of +0x164):

| Step | |
|---|---|
| 1 | scaler 1 stopped before, both buffers 0xF8500000 |
| 2 | +0x28C bits 1:0 = 0 and bit 31 = 0 (if this unit is used) |
| 3 | crop: +0x0DC, +0x0E4, +0x0E0, +0x0E8, then +0x0D8 |
| 4 | factors: +0x0B4, +0x0B0, +0x0AC, +0x0A8, then +0x0B8 |
| 5 | +0x230 = 0x8A0, +0x178, +0x170, +0x208 |
| 6 | width in +0x28C with bit 30 = 1, then 0; +0x304 and +0x30C; +0x28C bits 1:0 and 31 back to 1 |
| 7 | +0x228 bits 5:4 = 2 |
| 8 | set up scaler 1 for the new source size and start it |

*derived; the first picture afterwards may be broken (guess).* The windows of the [statistics](#statistics) refer to the whole 1280 × 720 dots and do not change.

If only the output of scaler 1 changes: write the new sizes, steps and S+0x30 while it runs, then S+0x00 bits 31:28 = 1. They are used from the next picture on; flag 15 reports it.

## Digital zoom

| Way | How | |
|---|---|---|
| smaller crop | crop window in the middle, 960/z × 720/z, even numbers. The colour processor cannot enlarge, so the scaler does it with a step below 65536 | sharpest, also for video and photo. Needs [Changing the size](#changing-the-size) for every step |
| scaler window | S+0x18 = (960 − w)/2 << 16, S+0x1C = (720 − h)/2 << 16 with w = 960/z, h = 720/z; steps w × 65536 ÷ 320 and h × 65536 ÷ 240; S+0x3C = 0; then S+0x00 bits 31:28 = 1 | quick, only for the first output, a little rougher because nothing is averaged. Used by the original for the live picture |

*derived.* The second output always contains the whole source. For a photo the original enlarges the middle of the stored picture afterwards with scaler 0.

## Raw dots in RAM

This way exists in the chip, but the original does not use it on this camera. *derived, not tried*

| Step | |
|---|---|
| 1 | start everything as usual, without scaler. +0x228 bits 5:4 = 1 (stop) |
| 2 | +0x310 = address of the buffer. +0x314 = height << 12 + width × bits ÷ 16: 0x002D0320 for 10 bits, 0x002D0280 for 8 bits. +0x318 = 0 |
| 3 | +0x230 = 0x8A0, +0x208 = 0x1500 (0x1000 + width) |
| 4 | window: +0x20C = 1280, +0x214 = 720, +0x210 = +0x218 = +0x21C = +0x220 = 0 |
| 5 | all units off: +0x194 = 0, +0x12C bit 11 = 0, +0x180 = 0x20: without one of its bits 7:5 the colour processor stands still, see [above](#dead-dots-noise-edges) |
| 6 | +0x240 bits 5:0: bit 5 = 0; bit 4 = 1 for 8 bits, 0 for 10 bits; bits 2:0 = 1 raw, 3 after white balance, 5 after gamma. +0x0D0 bits 7 and 8 = 0, or 1 for the units that shall work |
| 7 | forget the cache range, +0x228 bits 5:4 = 2, wait for two picture events, stop. The first event can belong to a picture that was already running |

10 bits: 1600 bytes per line, 1 152 000 bytes. 8 bits: 1280 bytes per line, 921 600 bytes. How the 10 bits are packed is unknown. If the last lines are missing, make the height in +0x314 larger by 8.

**Finished picture without the scaler:** +0x240 bits 5:0 = 0x20 and bits 15:14 = 1, +0x304 = +0x30C = height << 12 + width, +0x300 = +0x308 = address, +0x230 = 0x8F0, +0x208 = 0x1000 + width, +0x228 = 0x20. Result: 4:2:2, width × height × 2 bytes. *derived from a variant that is not used, not tried*

## Statistics

They see the whole picture of the front end (1280 × 720), before the crop. *derived, values measured*

### Brightness

8 × 8 cells. The unit writes them into the RAM by itself, 0x400 bytes per picture, in turn into two buffers. **Give each of them much more room than that**, see [the first pictures](#the-first-pictures-after-run).

| Register | Value | |
|---|---|---|
| +0x400, +0x404 | 0x00040040, 0x840 | own gains of the unit, 0x40 = 1.0: +0x400 bits 9:0 red, bits 21:12 green, +0x404 bits 9:0 blue, bit 11 = on (*guess*) |
| +0x408 | 0x1100 | bit 8 = on. Bit 0 = 1: hold. Bit 12 = 1: positions count 2 dots. Bits 14:13 = 0. **Bit 15, read only: the buffer that is being filled, 0 = +0x418, 1 = +0x41C.** It changes together with the picture event (flag 4 of +0x164). It keeps its value through stop, reset and clocks off, so read it before the first use (*measured*) |
| +0x40C | 0xDC100000 | bits 31:24 = from this brightness on a dot is "bright", bits 23:16 = below this one it is "dark", for the words 1 to 3; bits 7:4 and 3:0 = 0, 2 in both changes nothing visible (*measured*) |
| +0x410 | first dot << 12 + width of a cell | 0x10 and 0x4C, in units of 2 dots |
| +0x414 | first line << 12 + height of a cell | 0x10 and 0x29, in units of 2 lines |
| +0x418, +0x41C | addresses of the two buffers | multiple of 16 |

- Size of a cell: (width ÷ 2 − 32) ÷ 8 = 76, (height ÷ 2 − 32) ÷ 8 = 41.
- Each cell has 4 words, row by row, the first cell at the top left. *Measured on 64 cells against the sums of the colours in the same places:*

  | Word | |
  |---|---|
  | 0 | **sum of the brightness of all dots; average 0 to 255 = word 0 ÷ (76 × 41)**. Brightness = 0.30 red + 0.59 green + 0.11 blue, raw, before the gains of the white balance and before gamma |
  | 1 | the same sum, only over the dark dots |
  | 2 | the same sum, only over the bright dots |
  | 3 | bits 15:0 number of the dark dots, bits 31:16 number of the bright dots |

- On: addresses, cells and limits first, then bit 0 = 0 (it is 1 after a reset) and bit 8 = 1. Until then the addresses are 0xF8500000.
- Ready: flag 2 of +0x164, 1.83 ms before the picture event. At this moment bit 15 of +0x408 still names the buffer that has just been finished; from the picture event on it names the other one. Whoever comes late reads the wrong one. After the picture event the finished buffer is always the one that bit 15 does **not** name. Forget its cache range and read it; it stays valid for one more picture. *measured*

### The first pictures after RUN

*Measured in more than 40 starts, the times are from the end of the start (+0x228 = 0x20) with 40 ms per picture:*

| Time | |
|---|---|
| 39 ms | end of the first picture: no event at all |
| 77.2 ms | second picture: the cells are reported (flag 2), but there is no picture event and the buffer does not change |
| 119.0 ms | third picture: white balance (flag 7), 0.12 ms later the picture event (flag 4), the first one; the buffer changes. **Its cells lie behind those of the second picture, at +0x400 in the same buffer**, without a report |
| from 157.1 ms on | everything regular: flag 2, 1.71 ms later flag 7, 0.12 ms later flag 4 |

The unit only goes back to the start of a buffer when it changes the buffer. So with buffers of 0x400 bytes it writes over the next 0x400 bytes behind one of them after every start.

### When no regular pictures come

**Danger for the RAM.** If the sensor sends something, but no regular pictures, there is no picture event, so the buffer never changes and the unit goes on and on behind the last cells. *Measured with a sensor that was started without the
[pulse of its register 0x48](camera.md#starting-the-sensor):*

| | |
|---|---|
| Flags | flag 4 and flag 7 never, flag 2 every 104 ms |
| Cells | 0x400 bytes more every 36 to 56 ms, without any limit. After 10 s 250 KB of the RAM behind the buffer are destroyed |
| Does **not** help | writing the addresses again or other addresses (new ones are used only after the next change of the buffer); bit 0 of +0x408 = 1 and 0 again; bit 8 = 0 and 1 again: it goes on where it was |
| Stops the writing at once | bit 0 of +0x408 = 1 (hold) or bit 8 = 0 (off), for as long as the bit stays like that |
| Back to the start of the buffer | only by a picture event or by the reset of the unit |

So a program needs a guard: if there was no picture event for some pictures, set bit 0 of +0x408, stop everything and start again from the beginning, with the reset of the sensor. With regular pictures "hold" and "off" only leave out the
cells, everything else goes on.

### Histogram

| Register | Value | |
|---|---|---|
| +0x420 | 0x0001E020 | bit 16 = on; bits 15:8 and 7:0 = limits 224 and 32 |
| +0x424, +0x428 | 0x00040004, 0x02CC04FC | first line << 16 + first dot, last line << 16 + last dot |

32 words in the table window with the number 0x1B1B: set bit 1 of +0x408, read the words, clear bit 1. 32 classes of brightness (*guess*). Not needed for a simple control loop.

### White balance

| Register | Value | |
|---|---|---|
| +0x19C, +0x1A0 | last << 16 + first dot, last << 16 + first line | 120 to 1160, 100 to 620 |
| +0x1A4 | 0x8000C81E | bit 31 = on; bits 15:8 and 7:0 = brightest and darkest dot that counts as white (200, 30) |
| +0x1A8 | 0x00BE0082 | limits for "nearly white": A + B, lower limit in bits 15:0, upper limit in bits 31:16. A and B are the two ratios below. *measured, all four limits within ± 1* |
| +0x1AC | 0x005AFFE2 | limits for B − A, signed 16 bits |
| +0x1B0 | 0x0089003A | limits for B |
| +0x1B4 | 0x0057002E | limits for A |
| +0x1B8 | 0x21 | together with +0x1BC another filter of unknown kind. With these values only 5 to 20 % of the dots of an even white surface count; from 0x40 on none |
| +0x1BC | 0x02000038 | bits 31:16: the larger, the more dots count, all from 0x7FFF on. **0xFFFFFFFF with +0x1B8 = 0 switches this filter off**, 0 = nothing counts. *measured* |

| Result | |
|---|---|
| +0x354 | number of counted groups of 2 × 2 dots: 520 × 260 = 135 200 |
| +0x348, +0x34C, +0x350 | sums of red, green, blue, 0 to 255 per group, **before** the white balance gains |
| +0x344, +0x340 | sums of two ratios A and B, about 64 × green ÷ red and 64 × green ÷ blue, **but both with the same unknown factor**, see below |
| +0x360, +0x35C, +0x358 | number of nearly white groups and the same two sums (red, blue) only over them |

**Do not use the ratios as gains.** B ÷ A = red ÷ blue is right within 1 %, but compared with the sums of the colours both are too small by a factor of 0.7 to 0.9 in normally bright places and too large by 1.0 to 1.5 in dark and in overexposed ones (*measured in 108 windows of a scene; the reason is unknown*). The mistake goes into green against magenta, where the eye sees it at once. The sums of red, green and blue are right: gains 64 × green ÷ red and 64 × green ÷ blue out of them make white things white (*measured*).

The window can be changed at any time, so many small windows one after the other give a map of the raw colours. On: window and limits first, then bit 31 of +0x1A4. Ready: flag 7 of +0x164.

A second unit with three groups of colours (+0x440 to +0x4B8, flag 1) is off and not needed.

## Automatic exposure and white balance

**Exposure**, once every 3 pictures, because a new value needs up to 3 pictures until it is visible:

1. Average brightness of a large window in the middle: the three sums +0x348 to +0x350 divided by the number of groups +0x354, green counts twice. Call it B. The [64 cells](#brightness) would do, too, but they are written into the RAM, and [without regular pictures](#when-no-regular-pictures-come) the unit does not stop at the end of their buffer. The sums stay in registers, so nothing can be destroyed.
2. Target T: start with 70. The statistics are taken before gamma (*guess*; the running camera holds an average of about 80), so they are linear: twice the light gives twice the number.
3. Needed light L = lines × gain × T ÷ B. If B is within 8 % of T, do nothing. Limit the change to a factor of 2 per step, more only if B is above 200, because then dots are cut off.
4. Divide L: with gain 1 and up to 188 lines use the lines directly (daylight). Otherwise take the largest multiple of the [flicker time](camera.md#exposure-and-gain) that is not larger than L, and gain = L ÷ lines. Limit the gain, for example to 8.
5. Send lines and gain as one group. Small steps (a quarter of the way) look calmer than one jump.

**White balance.** What works on the camera: look at another small window (for example 80 × 80 dots) in every picture, calculate r = 64 × green ÷ red and b = 64 × green ÷ blue from its sums, and average over the windows that can be white: not too dark, not cut off, r × b near the value that this sensor has for white things. Under a warm lamp a white cup, white paper and a white table cloth had r = 64 to 80, b = 124 to 150 and r × b = 8800 to 9900, a red wall r × b = 5900 (*measured; daylight is still missing*). Let the gains follow slowly, green stays 0x40. Write the gains in the picture event. Gains below 1.0 colour the brightest spots, so raise all three if one falls below 0x40.

## A good picture, step by step

Switch on one unit after the other and look at each result.

| | Unit | How to find the values |
|---|---|---|
| 1 | black level | lens covered, all gains 1.0, take raw dots or the sums +0x348 to +0x350. The average of each colour is its offset; the running camera subtracts 0, so the sensor probably does it itself |
| 2 | white balance | a white sheet of paper; the gains that make the three sums equal |
| 3 | gamma | sRGB standard curve, see [Gamma](#gamma) |
| 4 | colour matrix | photograph a card with known colours, undo gamma, find the 3 × 3 numbers with the smallest squared error and rows that add up to 1.0, times 64. Until then use the numbers that the chip has after a reset (*measured*): 1.5 on the diagonal, −0.25 everywhere else (0x60 and 0x3F0). Only set bit 11 of +0x12C for it: 0x860 |
| 5 | saturation | 1.0 to 1.4 by eye |
| 6 | dead dots, noise | only if the picture needs it, with the start values of the [check list](#check-list) and own tables |
| 7 | lens shading | last, only if the corners are clearly too dark |

## Check list

Read from the running camera. Photo mode is given only where it differs from the home page and video mode. Registers that are missing here still have the value of a reset. *measured*

"After a reset" was read while the camera had not used its sensor since the start. The clock of the unit was off then, so do not rely on these values: +0x188 to +0x194 look like a copy of +0x148 to +0x154. Write every register that is needed.

| Register | After a reset | Home, video | Photo | |
|---|---|---|---|---|
| +0x004 | 0 | 0x00000003 | | black level |
| +0x010 | 0 | 0x00000002 | | order of the colours |
| +0x014 | 0x202040 | 0x002D2D80 | | factors of brightness and colours |
| +0x018 | 0 | 0x00008000 | | black level on, offset 0 |
| +0x01C | 0x80 | 0x00000080 | | |
| +0x084 | 0 | 0x00000001 | | older shading unit, off |
| +0x0A8, +0x0AC | 0 | 0x00000000 | 0x0000ABBB | vertical factor |
| +0x0B0, +0x0B4 | 0 | 0x0000C001 | 0x0000AAAB | horizontal factor |
| +0x0B8 | 0 | 0x00000110 | 0x00000990 | reducing off / on |
| +0x0C0 | 0x8065 | 0x00000051 | | red gain, changes with the light |
| +0x0C4, +0x0CC | 0x40 | 0x00000040 | | green gains |
| +0x0C8 | 0x405D | 0x0000007D | | blue gain, changes with the light |
| +0x0D0 | 0 | 0x000001D3 | | black level, white balance, gamma, brightness curve on |
| +0x0D4 | 0x20 | 0x00000040 | | |
| +0x0D8 | 0 | 0x00000001 | | crop |
| +0x0DC | 0x8B | 0x000000A0 | | |
| +0x0E0 | 0x140 | 0x000003C0 | | |
| +0x0E4 | 0xD | 0x00000000 | | |
| +0x0E8 | 0xF0 | 0x000002D0 | | |
| +0x0EC | 0xF010 | 0x0000F00C | | demosaicing |
| +0x0F0 | 0 | 0x0000003F | | |
| +0x10C | 0x422 | 0x00000211 | | edges, off because +0x110 = 0 |
| +0x11C to +0x12C | 1.5 / −0.25, off | own numbers | | matrix, on: bit 11 of +0x12C = 1 |
| +0x13C | 0xB0804 | 0x000C0804 | | filter that is off |
| +0x154 | 0x2000 | 0x00002010 | | brightness and saturation on |
| +0x158 | 0 | 0x0000009C | | interrupts 2, 3, 4, 7 |
| +0x160 | 0 | 0x00030300 | | filter that is off |
| +0x170 | 0x100 | 0x00000280 | | |
| +0x178 | 0x280 | 0x000003C0 | | width after the crop |
| +0x180 | 0 | 0x003001F0 | | dead dots and noise |
| +0x184 | 0 | 0x0401C018 | | |
| +0x188 | 0x2604 | 0x1C140E08 | | |
| +0x18C | 0x4000 | 0x04030201 | | |
| +0x190 | 0x4000 | 0x00000642 | | |
| +0x194 | 0x2000 | 0x0000008F | | lens shading on |
| +0x198 | 0x1E00280 | 0x02D00500 | | 1280 × 720 |
| +0x19C, +0x1A0 | 0 | 0x04880078, 0x026C0064 | | window of the white balance |
| +0x1A4 | 0 | 0x8000C81E | | |
| +0x1A8, +0x1AC | 0 | 0x00BE0082, 0x005AFFE2 | | limits of sums (130, 190) and differences (−30, 90) |
| +0x1B0, +0x1B4 | 0 | 0x0089003A, 0x0057002E | | limits of ratios |
| +0x1B8, +0x1BC | 0 | 0x00000021, 0x02000038 | | |
| +0x208 | 0x140 | 0x000013C0 | 0x00001280 | width of the output |
| +0x224 | 0x90 | 0x00000028 | | |
| +0x228 | 0x10 | 0x000000A0 | | runs, to scaler 1 |
| +0x230 | 0x8A0 | 0x000008A0 | | |
| +0x240 | 0x320 | 0x0000C320 | | |
| +0x278, +0x300, +0x308, +0x310 | 0 | 0xF8500000 | | no RAM |
| +0x28C | 0 | 0x83C00017 | 0x82800017 | noise, with the width of the output |
| +0x290 | 0 | 0x7821501E | | |
| +0x2F0, +0x2F4 | 0 | 0x80101313, 0x00000010 | | |
| +0x304, +0x30C | 0 | 0x002D03C0 | 0x001E0280 | size of the output |
| +0x354 | 0 | 0x00021020 | | 135 200 groups |
| +0x400, +0x404 | 0x40065, 0x5D | 0x00040040, 0x00000840 | | brightness cells |
| +0x408 | 0x1001 | 0x00001100 | | bit 15 changes |
| +0x40C | 0xFF000034 | 0xDC100000 | | |
| +0x410, +0x414 | 0x10028, 0x1001E | 0x0001004C, 0x00010029 | | |
| +0x420 | 0xE020 | 0x0001E020 | | histogram |
| +0x424, +0x428 | 0, 0x1DF027F | 0x00040004, 0x02CC04FC | | |
| +0x600 | 0 | 0x00000010 | | front end |
| +0x610 | 0x1000 | 0x00000004 | | |
| +0x620, +0x624 | 0x29E0640, 0x320258 | 0x00020500, 0x000202D0 | | |
| +0x63C | 0x1FF | 0x000001FF | | |
| +0x650 | 0x50003 | 0x00001002 | | |
| +0x654, +0x658 | 0 | 0x00002002, 0x002D0500 | | |
| +0x664 | 0x3F | 0x0000003F | | |
| +0x680 | 0 | 0x00000001 | | |

## To be measured on the camera

| Question | How |
|---|---|
| Codes and byte orders of the formats | a small picture with known colours in RAM, scaler 0 with every pair of codes, look at the bytes. Needs no sensor |
| Which corner has which colour? | hold a red, a green and a blue sheet in front of the lens, try +0x010 = 0 to 3; or look at raw dots |
| How are raw dots packed? Is the picture event the end of the RAM output? | cover the lens, fill the buffer with 0xA5 before, look which bytes change and when |
| Does 1280 columns work, does start 0, 0 help? | full size picture, look at the last columns and lines |
| Brightness factor 1.0 = 0x40 or 0x80? | +0x154 bit 4 off and on, compare the average brightness |
| Is +0x0D0 bits 2:0 = 0 really "no curve"? | compare with 3 and a linear table |
| White things in daylight and in the shade | sums of +0x348 to +0x350 over a window on white paper |
| Where does the factor in +0x340 and +0x344 come from? What do +0x1B8 and +0x1BC compare? | an even surface, change the exposure, compare with the sums |
| Format of the histogram | read the 32 words, compare their sum with the number of dots of the window |
| What do the parts of +0x180, +0x28C and +0x2F0 do? | set one bit at a time, compare pictures of a dark scene. +0x180 alone with bit 5, 6 or 7 works |
| What happens if no new buffer is handed in? | leave S+0x28 alone, look if the old buffer changes |
| When is an address too late? | write S+0x28 at different times, read bit 0 |
