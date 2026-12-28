# Scalers

Two equal units change the size of a picture and its format in one go. Unit 0 works from RAM to RAM, unit 1 takes the pictures of the camera. The layouts of the pictures are explained in
[jpeg.md](jpeg.md#pictures-in-ram); how the camera picture gets to unit 1 is in [camera-isp.md](camera-isp.md#scaler).

**How sure is this page?** Own programs use both units on the real camera: jobs from RAM with and without averaging, blocks of the JPEG decoder, the live picture with both outputs. Sizes, interpolation, colours, widths and times were tried with drawn pictures. What was *measured* there has this mark.
A statement without a mark is *derived* from the way the units are driven. **Not used** means: it is prepared, but the original never does it, so nobody has seen it working.

[The parts](#the-parts) · [Shortest way](#shortest-way-to-scale) · [Registers](#registers) · [Formats](#formats) · [Sizes and steps](#sizes-and-steps) · [Cropping and zoom](#cropping-and-zoom) ·
[Reset and stop](#reset-and-stop) · [Input in blocks](#input-in-blocks) · [Output in blocks](#output-in-blocks) · [Camera picture](#camera-picture) · [Second output](#second-output) ·
[Colours](#colours) · [Limits and speed](#limits-and-speed) · [What is used for what](#what-is-used-for-what) · [Interrupts](#interrupts) · [Check list](#check-list) · [To be measured](#to-be-measured-on-the-camera)

## The parts

| | Unit 0 | Unit 1 |
|---|---|---|
| Base **S** | 0xD1300000 | 0xD1400000 |
| Interrupt | 0x20 = bit 0 of 0xD0100054 | 0x1F = bit 1 of 0xD0100054 |
| Source | RAM | colour processor of the camera |
| Used for | every job from RAM to RAM | live picture, and at the same time the picture for films and photos |

All offsets on this page are relative to S. Both units have the same registers. While there is no live picture, unit 1 works from RAM exactly like unit 0: the same picture in the same time (*measured*).

| The units can | They cannot, or nobody knows how |
|---|---|
| make a picture larger or smaller, different in both directions | read RGB565 (*measured*, see [Formats](#formats)) |
| cut out a part of the source | mirror or turn. Turning: [rotator](display.md#rotator) |
| turn packed 4:2:2 and 4:2:0 into RGB565 | mix two pictures. Two windows with a colour key are prepared, but not used; the original mixes with the processor |
| take the source and deliver the result in blocks of some lines | |

No clock gate and no reset bit that belongs only to the scalers was found. The original opens all gates at the start, see [system.md](system.md#system-block-0xd0000000), and the boot ROM writes 0 to S+0x00 of both units.

**No scalers** are the blocks 0xD0500238 (interrupt 0x3A) and 0xD0500400 (interrupt 0x0F). They belong to the inputs for image sensors, see [below](#sensor-input-units).

## Shortest way to scale

Picture of 640 × 480 at address P → 320 × 240 RGB565 at address Q. P and Q are multiples of 32. S = 0xD1300000.

| Step | |
|---|---|
| 1 | If the processor has written the source: 0xFF000010 = 1. Let the cache forget Q ... Q + 153 600, see [system.md](system.md#cache) |
| 2 | Without interrupts: block interrupt 0x20 in the controller, 0xD0100054 bit 0 = 1 |
| 3 | [Reset](#reset-and-stop), all steps |
| 4 | +0x00 = 0x00000440 for packed 4:2:2 (output of the JPEG decoder), 0x00060440 for 4:2:0 in lines |
| 5 | +0x48 = P |
| 6 | +0x28 = Q, +0x2C = Q |
| 7 | +0x20 = 639, +0x24 = 479 |
| 8 | +0x08 = 319, +0x0C = 239 |
| 9 | +0x10 = 0x00020000, +0x14 = 0x00020000 (2 source pixels per pixel) |
| 10 | +0x30 = 240 |
| 11 | +0x04 = 0x80008080, +0x38 = 0x00008020 |
| 12 | +0x80 = 0xFFFFBFFF |
| 13 | set bit 0 of +0x00: start |
| 14 | wait until bit 1 of +0x84 is 1. Give up after 1 s (*guess*) |
| 15 | [Stop](#reset-and-stop) |

The order of steps 4 to 11 does not matter: the original uses different ones. For a result in 4:2:0 in lines write 0x00000640 or 0x00060640 in step 4; Q then needs 115 200 bytes.

## Registers

32 bit accesses. Fields for sizes and lines have 13 bits.

| Offset | |
|---|---|
| +0x00 | [control](#control-0x00) |
| +0x04 | bits 23:0 = colour for points of the result that are outside of the source: Y, colour, colour. 0x008080 = black. Bit 31 = 1: use it |
| +0x08 | bits 12:0 = width of the result − 1. Bits 28:16 = pixels to skip after every line, see [Cropping and zoom](#into-a-part-of-a-larger-picture) |
| +0x0C | bits 12:0 = height of the result − 1. Bit 17 = 1 if the result is **wider** than the source, else 0. The picture is the same with 0 (*measured*) |
| +0x10, +0x14 | step horizontally, vertically, see [Sizes and steps](#sizes-and-steps) |
| +0x18, +0x1C | first column, first line of the source, × 65536 |
| +0x20, +0x24 | width − 1 and height − 1 of the **whole** source, also with cropping and with input in blocks. The width is the length of a line in RAM, too |
| +0x28, +0x2C | address A and B for the result. Reading: bit 0 = 1 means that the unit is just using this address and a change came too late; the other bits = address |
| +0x30 | [blocks](#blocks-0x30) |
| +0x34 | 0. Bits 29, 28, 26:24, 20:16, 12:8, 4:0: some filter, not used |
| +0x38 | 0x8060 on the running camera in both units, 0x118040 after a reset. Bit 15 = on, bits 9:0 = value, meaning unknown: 0, 0x8000, 0x8020, 0x8060, 0x80FF, 0x83FF and 0x118040 all give the same picture (*measured*) |
| +0x3C | bit 16 = average horizontally, bit 17 = average vertically, see [Sizes and steps](#sizes-and-steps). Bits 28:24 = 0; 0x11 is prepared for unit 1 with a source in RAM |
| +0x48 | address of the source in RAM |
| +0x4C | [second output](#second-output): bits 12:0 = lines per block, bit 14 = on, bits 28:16 = skip (not used), bits 15 and 31 not used |
| +0x50 ... +0x58, +0x60 ... +0x68 | two windows with a colour key, not used. 0 into +0x50 and +0x60 switches them off |
| +0x70, +0x74 | belong to them, not used |
| +0x78, +0x7C | second output: address A and B. Reading as for +0x28 |
| +0x80 | interrupt enable, bits as in +0x84. The original knows only 0xFFFFBFFF (all but bit 14) and 0 |
| +0x84 | [flags](#flags-0x84), w1c |
| +0xA0 | read only, bits 31:28 = state. Bit 28 = 1: address A is being written, 0: B |
| +0xB0, +0xB4 | write only a part of the result: 0x80000000 + (x << 16) + y, then ((width − 1) << 16) + (height − 1). Off = 0. Not used |
| +0xC0, +0xC4 | do **not** write this part of the result: 0x80000000 + (x << 16) + y of the first corner, then (x << 16) + y of the last one. Off = 0. For a picture in the picture with two sensors |
| +0xC8 | 0x10000 for jobs from RAM, 0x2181 for the camera. Only bits 16, 13:12, 9:4 and 1:0 are changed, the others stay as they are. **0x2181 makes the picture sharper from left to right:** a single column of 200 on black becomes 255, its neighbours do not change; nothing happens from top to bottom. 0 and 0x10000 do nothing (*measured*) |
| +0xD0, +0xD4 | another window, not used, 0 |

### Control, +0x00

| Bits | |
|---|---|
| 0 | 1 = start |
| 1 | 1 = the next block of the source is ready, see [Input in blocks](#input-in-blocks) |
| 2 | 1 = reset |
| 3 | 1 = go on with the next block of the result, see [Output in blocks](#output-in-blocks) |
| 6:4 | source: 4 = RAM, 0 = colour processor (this camera), 1 = another sensor input |
| 10:8 | [format](#formats) of the result |
| 12 | second output on, together with bit 14 of +0x4C |
| 19:16 | [format](#formats) of the source |
| 27 | 1 if the result is narrower than the source. The camera path sets it like this, one of the ways from RAM always, the others never, so it is not essential |
| 31:28 | writing 1 (bit 28): take over the changed registers with the next picture. All four read 0 when that is done |

Bits 1 and 3 are set by reading, setting the bit and writing back. They most probably clear themselves (*guess*).

### Blocks, +0x30

| Bits | |
|---|---|
| 12:0 | lines of the result that are written to one address: the height of the result if it is written in one piece |
| 15 | 1 = result in blocks, alternately to A and B |
| 18:16 | lines per block of the source: 0 = whole picture, 1 = 8, 2 = 16, 3 = 32, 4 = 64, 5 = 128, 6 = 256 |
| 23 | 0. One of the ways from RAM writes 1 here with bits 18:16 = 0, without a visible reason |
| 26:24, 30:28 | 0, not used |

### Flags, +0x84

| Bit | |
|---|---|
| 0 | everything is written (*guess*). See [Output in blocks](#output-in-blocks) |
| 1 | **done** |
| 5 | A is complete |
| 6 | B is complete |
| 8 | the block of the source is used up, the unit waits |
| 15 | the changed registers were taken over |
| 17 | second output: end of the camera picture |
| 18, 19 | second output: A, B is complete |
| 7, 11, 14 | unknown. 11 and 14 are treated as errors |

- Clear them by writing back what was read. Different from the [JPEG units](jpeg.md#flags-0x23e4), clearing does not make the unit go on; bits 1 and 3 of +0x00 do that.
- 0xFFFEFFFF clears all; the original leaves out bit 16.
- The flags appear without their enable bits, too (*measured*). For polling leave +0x80 = 0.

## Formats

| Code | Source, bits 19:16 | Result, bits 10:8 | Bytes per pixel |
|---|---|---|---|
| 0 | [packed 4:2:2](jpeg.md#packed-422) | packed 4:2:2 | 2 |
| 4 | reads nothing | RGB565, red in bits 15:11, as the [screen](display.md) needs it | 2 |
| 6 | [4:2:0 in lines](jpeg.md#420-in-lines) | 4:2:0 in lines | 1.5 |
| 1, 2, 3 | read like 0, also 2 bytes per pixel. 2 is prepared in the original, but not used | unknown | |
| 5, 7 | read nothing | unknown | |

The codes for the source were all tried with a drawn picture: 1, 2 and 3 take exactly as long as 0; with 4, 5 and 7 the unit ends early with the flags 0x32 and has read nothing.
**No code reads RGB565**, so a picture of the screen has to be converted by the processor before it can be encoded. *measured*

Combinations that the original uses:

| Source → result | For |
|---|---|
| 0 → 4 | photos and films to the screen |
| 0 → 6 | photos that are changed and encoded again |
| 6 → 4 | the picture after a photo, live picture with effects, stored pictures: to the screen |
| 6 → 6 | enlarging photos, zoom, small pictures |
| 0 → 0 | the same, prepared for 4:2:2 photos, not used |

0 → 4, 6 → 4, 6 → 0, 0 → 6 and 6 → 6 were *measured*. In the size of the source the brightness arrives without any change. The colours are smoothed a little (1 to 1.5 of 256 in the average, much more at sharp borders between two
colours), so do not send a picture through the unit more often than necessary.

## Sizes and steps

The unit walks over the source: pixel i of a line of the result comes from the column *first column* + i × *step*. Steps have 16 bits behind the point: 0x10000 = 1 source pixel per pixel, 0x8000 = twice as
large, 0x20000 = half as large. **Between two pixels it interpolates in a straight line, in both directions**, and there is no shift by half a pixel. A bright column of 200 on black becomes 100 200 100 with the step 0x8000 and
50 100 150 200 150 100 50 with 0x4000 (*measured*). in = pixels of the source that are used, out = pixels of the result:

| | Step | |
|---|---|---|
| Normal, larger or smaller | in × 65536 / out | the original rounds down for some jobs, up for others |
| Larger, corner to corner | (in − 1) × 65536 / (out − 1) | used for enlarging photos. The last pixel of the result is exactly the last one of the source |
| Smaller, with averaging | **out × 65536 / in**, rounded up; +0x3C bit 16 (horizontally) or 17 (vertically) = 1 | used for the live picture, only if the whole source is used, so +0x18 or +0x1C = 0 |

| Example | +0x10, +0x14 | +0x3C | Bit 17 of +0x0C |
|---|---|---|---|
| 640 × 480 → 320 × 240 | 0x20000, 0x20000 | 0 | 0 |
| the same with averaging | 0x8000, 0x8000 | 0x30000 | 0 |
| 960 × 720 → 320 × 240 with averaging | 0x5556, 0x5556 | 0x30000 | 0 |
| 1440 × 1080 → 320 × 240 | 0x48000, 0x48000 | 0 | 0 |
| 640 × 480 → 8000 × 6000, corner to corner | 0x1473, 0x1470 | 0 | 1 |
| 640 × 480 → 640 × 480, only another format | 0x10000, 0x10000 | 0 | 0 |

- Without averaging a much smaller picture uses only some of the source pixels, so fine lines flicker or disappear. With averaging all are used. The original never does this from RAM, but it works there, too, and costs no more time (*measured*).
- With averaging the source really has to be used completely. *Measured with 640 × 480 in the RAM:* if only 632 of the 640 dots are taken, dots from outside get into the first ones of every line; if the part begins at column 160,
  the job never ends. For a part take the next line of this list.
- Half the size without averaging, but with the first column and line at 0.5 (+0x18 = +0x1C = 0x8000): the interpolation makes the average of 2 × 2 pixels, too (*measured*). Useful together with cropping.
- If the walk leaves the source, the pixels get the colour of +0x04. So with a step that is too large the picture is in the upper left corner and has a coloured border at the right and at the bottom.
- To keep the shape of a picture calculate one step and use it for both directions; choose the size of the result to match and write it [into a part](#into-a-part-of-a-larger-picture) of the screen. The rest of the screen
  has to be filled by the program.

### Lines that are longer

There is no register for a source with longer lines, +0x20 is all. The JPEG decoder always writes lines with a multiple of 16 pixels (4:1:1: 32). For a photo with a width of 650 its lines have 656 pixels.
The unit does not round up by itself: with +0x20 = 649 every line starts at another place and the picture is destroyed, with 655 it is right (*measured*). So:

| | |
|---|---|
| +0x20 | width of the lines in RAM − 1 (655) |
| +0x10 | from the true width (650 × 65536 / out), so the filling on the right is not visible |
| +0x24, +0x14 | from the true height; lines below it are not read |

## Cropping and zoom

Part of w × h pixels from column x0 and line y0 of a source of W × H pixels:

| | |
|---|---|
| +0x18, +0x1C | x0 × 65536, y0 × 65536 |
| +0x20, +0x24 | W − 1, H − 1: still the whole source |
| +0x10, +0x14 | w × 65536 / out, h × 65536 / out |
| +0x3C | 0 |

Example: zoom 2 in the middle of 960 × 720, result 320 × 240: part of 480 × 360 from (240, 180). +0x18 = 0x00F00000, +0x1C = 0x00B40000, both steps 0x18000. Parts of pixels are possible in +0x18 and +0x1C (*measured*),
that gives a smooth movement.

### Into a part of a larger picture

Result of w × h pixels at (x, y) of a screen buffer with lines of L pixels, RGB565:

| | |
|---|---|
| +0x28, +0x2C | buffer + (y × L + x) × 2 |
| +0x08 | ((L − w) << 16) + (w − 1) |

For bars above and below the picture the start address is enough (the original shows films with another shape like this). A skip with other formats than RGB565 is *not tried*. **Two rules, both *measured*:**

- **The width w has to be a multiple of 8.** The unit rounds it up: with w = 100 it writes 104 pixels per line, and because the skip comes behind them, every line starts 4 pixels further to the right than the one before.
- **The start address has to be a multiple of 4**, so x is even. The lowest two bits are ignored: with an odd x the picture starts one pixel too far to the left. Multiples of 4, 8 and 16 are all fine, 32 is not needed.
  But mind the [cache](system.md#cache): the processor must not write into the same 32 bytes at the same time.

## Reset and stop

Before every job:

| Step | |
|---|---|
| 1 | +0x00 = 4 |
| 2 | +0x80 = 0, +0x84 = 0xFFFEFFFF |
| 3 | +0x00 = 0. No wait is needed |
| 4 | 0 into +0x04, +0x08, +0x0C, +0x18, +0x1C, +0x30, +0x34, +0x3C, +0x50, +0x60, +0xB0, +0xB4, +0xC0, +0xC4, +0xD0, +0xD4 |
| 5 | +0xC8: clear bits 16, 13:12, 9:4 and 1:0, then set bit 16 |

Not cleared by this: +0x10, +0x14, +0x20, +0x24, +0x28, +0x2C, +0x38, +0x48, +0x4C, +0x78, +0x7C. For unit 1 after the camera write 0 to +0x4C as well before it works from RAM (*guess*).

Stop, also after the end of every job: +0x00 = 0, +0x80 = 0, +0x84 = 0xFFFEFFFF.

## Input in blocks

For a source that does not fit into the RAM, for example from the JPEG decoder. The steps of both units together are in [jpeg.md](jpeg.md#decoding-to-the-screen).

| Step | |
|---|---|
| 1 | Reset; sizes, steps and formats as for the whole picture |
| 2 | +0x30 = height of the result + 0x20000 for blocks of 16 lines, + 0x30000 for 32 lines |
| 3 | +0x48 = first block, +0x80 = 0xFFFFBFFF. Wait until this block is filled |
| 4 | start |
| 5 | Wait for bit 8 of +0x84: block used up, or bit 1: done. Clear the flags |
| 6 | Next block filled: +0x48 = its address, then set bit 1 of +0x00. Back to step 5 |

- After bit 8 the old block is free. Two blocks in turn are enough.
- The unit keeps the lines that it needs at the border between two blocks (*guess*: the program does nothing for that).
- The last block may be shorter. If the unit does not need the last lines of the source, "done" comes earlier.
- With a very large result one block can be enough for many lines; wait as long as it takes.

## Output in blocks

For a result that does not fit into the RAM, for example a photo of 8000 × 6000 that goes to the JPEG encoder in [strips](jpeg.md#encoding-in-strips). The source is one whole picture.

| Step | |
|---|---|
| 1 | Reset; sizes, steps and formats as for the whole picture |
| 2 | +0x30 = 0x8000 + N, N = lines per block. 32 is used |
| 3 | +0x28 = A, +0x2C = B. Each buffer has out × N × 1.5 bytes for 4:2:0 in lines, out × N × 2 for the others |
| 4 | +0x80 = 0xFFFFBFFF, start |
| 5 | Wait for bit 5 (A is complete) or bit 6 (B is complete). The unit waits now |
| 6 | When the **other** buffer is free: set bit 3 of +0x00, the unit fills it. Back to step 5 |
| 7 | End: bits 0 and 1 have both been 1, in any order. Collect the flags in a variable, because they need not come together. Then stop |

For 8000 × 6000 in 4:2:0: 2 × 384 000 bytes and 188 blocks, the last one with 16 lines. The last block is reported by bit 5 or 6 like the others, although it is shorter. That the encoder still reads 32
lines there does no harm, see [jpeg.md](jpeg.md#encoding-in-strips).

## Camera picture

Unit 1, S = 0xD1400000. The complete order with the parts in front of it is in [camera-isp.md](camera-isp.md#from-the-camera-to-ram). Different from a job from RAM:

| | |
|---|---|
| +0x00 | source 0, format of the source 0, result 4, bit 12 = 1, bit 27 = 1: 0x08001400 |
| +0xC8 | 0x2181 in the bits named above |
| +0x10, +0x14, +0x3C | with averaging, as long as there is no zoom |
| +0x28, +0x2C, +0x78, +0x7C | first 0xF8500000: writes there disappear. Then real buffers |
| +0x4C | 0x4000 + lines per block of the second output |
| +0x30 | height of the result, bit 15 = 0 |

- The unit does not stop at the end of a picture: it writes A, B, A, B ... **and does not wait**. So the next address has to be there in time.
- At bit 5 of +0x84: +0x28 with bit 0 = 0 is the address of the finished picture. Write the next address into +0x28 and read it back: bit 0 = 1 means too late. It was not taken over, the next picture for A still goes to the old
  address; write it again at the next flag. The same with bit 6 and +0x2C.
- No free buffer: write 0xF8500000.

**Changing sizes or zoom while it runs:** write the new values into +0x08 to +0x24, +0x30 and +0x3C, then set bit 28 of +0x00. The unit uses them from the next picture on. Bit 15 of +0x84 = 1 and bits 31:28 of +0x00 = 0:
done; do not write other values before.

## Second output

Only with the camera as the source. The picture is written a second time, **in the size of the source** and always as [4:2:0 in lines](jpeg.md#420-in-lines), while the first output makes the small picture for the screen.

| | |
|---|---|
| On | bit 12 of +0x00 and bit 14 of +0x4C |
| Lines per block | bits 12:0 of +0x4C: 32 for films, the whole height for a photo |
| Addresses | +0x78 and +0x7C in turn, the same rules as for +0x28 and +0x2C |
| Flags | 18 = A complete, 19 = B complete, 17 = end of the picture |

With blocks of 32 lines of a 720 lines picture there are 22 full blocks and one with 16 lines, one block every 1.7 ms (*time derived from the lines of the sensor*). The next address for A has to be written while B is being filled.
The program has to count the blocks of a picture; flag 17 marks the end of the picture.

## Colours

- The conversion into RGB565 happens in the scaler. No register with factors was found, so it is fixed.
- Full range as in JPEG files: R = Y + 1.402 × (Cr − 128), G = Y − 0.344 × (Cb − 128) − 0.714 × (Cr − 128), B = Y + 1.772 × (Cb − 128), limited to 0 to 255. *Measured with 64 colours, never more than one step of RGB565 away from this.*
- The other direction, RGB565 → Y, Cb, Cr, is unknown. The original does it with the processor, see [jpeg.md](jpeg.md#colours).
- The lower bits are cut off in RGB565: grey with the brightness Y becomes red = blue = Y >> 3 and green = Y >> 2, for all 256 values of Y (*measured*).

## Limits and speed

| | |
|---|---|
| Fields | 13 bits: up to 8192 pixels in every direction |
| Largest result of the original | 8000 × 6000 from 640 × 480: 12.5 times as large in both directions |
| Largest reduction | 8000 → 320 pixels, step 0x190000 = 25: the original shows its own largest photos like this |
| Widths | multiples of 8, see [above](#into-a-part-of-a-larger-picture). The original uses only multiples of 16. The height is even for 4:2:0 |
| Addresses | multiples of 4, the original uses multiples of 32 or 64 |
| Speed from RAM | see the table |
| Speed with the camera | keeps up with 960 × 720 pixels, 25 times per second, with both outputs on |

*Measured, the whole job including the start:*

| Source | Result | 4:2:2 → RGB565 | 4:2:0 → RGB565 | 4:2:0 → 4:2:0 |
|---|---|---|---|---|
| 320 × 240 | 320 × 240 | 0.85 ms | 0.96 ms | |
| 320 × 240 | 640 × 480 | | 2.71 ms | 2.70 ms |
| 640 × 480 | 320 × 240 | 2.65 ms | 3.43 ms | |
| 640 × 480 | 640 × 480 | | | 3.63 ms |
| 1280 × 720 | 320 × 180 | 7.26 ms | | |
| 1280 × 960 | 320 × 240 | | 13.35 ms | |
| 1280 × 960 | 640 × 480 | | | 13.40 ms |

640 × 480 in the same size: 4:2:0 → 4:2:2 3.77 ms, 4:2:2 → 4:2:0 3.27 ms. Averaging changes none of these times. So a job takes about 8 to 11 ns for a pixel of the source or 9 ns for a pixel of the result, whatever is more.

## What is used for what

| Job | Unit | Source → result |
|---|---|---|
| Live picture | 1, first output | 960 × 720 or 640 × 480 → 320 × 240 RGB565 |
| Live picture with effects or frames | 1, first output | → 4:2:0 in lines, changed by the processor, then unit 0 → RGB565 |
| Films, webcam | 1, second output | 960 × 720, strips of 32 lines to JPEG unit 0 |
| Taking a photo | 1, second output | 640 × 480, one whole picture in RAM |
| Digital zoom, live | 1 | part of the source |
| Digital zoom, photo | 0 | part of the caught picture → 640 × 480 |
| Large photos | 0 | whole picture → strips of 32 lines for JPEG unit 0 |
| Small pictures for the album, the picture after a photo | 0 | → 320 × 240 |
| Showing photos and films | 0 | blocks of the JPEG decoder → RGB565 |

So unit 0 is free while the live picture runs, except with effects.

## Sensor input units

They are listed here only because their place between the display registers looks like a picture unit. *derived; values measured*

| | First | Second |
|---|---|---|
| Flags, w1c | 0xD0500238 | 0xD0500404 |
| Interrupt enable | 0xD050023C | 0xD0500408 |
| Control | 0xD0500240 | 0xD050040C |
| Interrupt | 0x3A | 0x0F |

- **Bit 24 of 0xD0500240 = 1** is needed for the camera picture. It is 1 on the home page, in photo and in video mode, 0 with USB. *measured*
- 0xD0500244 has the bits of the [sensor clock](camera.md#sensor-clock).
- Both interrupts are blocked on the running camera (*measured*). Nothing else of these units is needed with the sensor of this camera.

## Interrupts

| Number | | Mask bit |
|---|---|---|
| 0x20 | unit 0 | 0xD0100054 bit 0 |
| 0x1F | unit 1 | 0xD0100054 bit 1 |

1 = blocked. In the handler: read +0x84, write the same value back, then act on the bits. No DMA channel takes part. Cache: see [system.md](system.md#cache).

## Check list

*Measured*:

| Register | Value | |
|---|---|---|
| 0xD0100054 | 0xFFFF7FFC | home, photo, video: both scalers open |
| 0xD0100054 | 0xFFFF7FFE | USB: unit 1 blocked |
| 0xD0500240 | 0x01000000 | home, photo, video. 0 with USB |

**Expected** values of unit 1 while the original shows the live picture without zoom and effects. *derived, please compare*:

| Register | Home page, video | Photo |
|---|---|---|
| 0xD1400000 | 0x08001401 | 0x08001401 |
| 0xD1400008 | 0x0000013F | 0x0000013F |
| 0xD140000C | 0x000000EF | 0x000000EF |
| 0xD1400010, 0xD1400014 | 0x00005556 | 0x00008000 |
| 0xD1400018, 0xD140001C | 0 | 0 |
| 0xD1400020 | 0x000003BF | 0x0000027F |
| 0xD1400024 | 0x000002CF | 0x000001DF |
| 0xD1400030 | 0x000000F0 | 0x000000F0 |
| 0xD1400038 | 0x00008020 | 0x00008020 |
| 0xD140003C | 0x00030000 | 0x00030000 |
| 0xD140004C | 0x00004020 | 0x000041E0 |
| 0xD1400080 | 0xFFFFBFFF | 0xFFFFBFFF |
| 0xD14000C8, bits 13:0 | 0x2181, bits 11:10 and 3:2 may be different | the same |

## To be measured on the camera

| Question | How |
|---|---|
| Are the registers right? | on the running original read 0xD1400000 to 0xD14000FF in photo and video mode, and 0xD1300000 to 0xD13000FF after a photo was shown. Compare with the check list |
| Step at the right border | enlarge a picture with a white last column, step rounded down and up: is there a border in the colour of +0x04? |
| Bits 28:24 of +0x3C, bit 27 of +0x00, bit 23 of +0x30 | the same enlargement of a photo with each value, compare the results |
| Flags 7, 11, 14 | live picture with a buffer that is handed in too late; read +0x84 |
