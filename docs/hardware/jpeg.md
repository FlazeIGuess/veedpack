# JPEG units

Two units turn pictures in RAM into JPEG data and back. The page about the [scalers](scaler.md) belongs to this one: showing a photo needs both.

**How sure is this page?** Both units were used on the camera as described here: encoding, enlarging, decoding of files from a PC, damaged files. What was seen there is marked *measured*. The
rest is *derived* from the way the units are driven by the original, and a statement without a mark is *derived*, too. **Not used** means: it is prepared, but the original never does it.

[The parts](#the-parts) · [Shortest way to encode](#shortest-way-to-encode) · [Shortest way to decode](#shortest-way-to-decode) · [Pictures in RAM](#pictures-in-ram) · [Registers](#registers) ·
[Tables](#tables) · [Reset](#reset) · [Encoding](#encoding) · [Encoding in strips](#encoding-in-strips) · [Decoding](#decoding) · [Decoding to the screen](#decoding-to-the-screen) ·
[Tests without a PC](#tests-without-a-pc) · [Limits and speed](#limits-and-speed) · [Films and large photos](#films-and-large-photos) · [Interrupts](#interrupts) ·
[Check list](#check-list) · [To be measured](#to-be-measured-on-the-camera)

## The parts

| | Unit 0 | Unit 1 |
|---|---|---|
| Base **B** | 0xD0700000 | 0xD0400000 |
| Interrupt | 0x37 = bit 9 of 0xD0100030 | 0x34 = bit 12 of 0xD0100030 |
| Used by the original for | encoding of films, webcam pictures and large photos | all decoding, encoding of single small pictures |
| Enlarging while encoding | yes | the original never allows it here, so it is probably missing (*guess*) |

Both units have the same registers, and both can encode and decode. All offsets on this page are relative to B. They do not disturb each other: *measured with 269 pictures encoded by unit 0 while unit 1 decoded 30 others, no wrong byte.*

| The unit does | The program has to do |
|---|---|
| Encoding: transformation, quantisation, Huffman codes, a 0x00 after every 0xFF, filling the last byte with ones, **the end marker FF D9** | the file header from SOI to SOS, tables, conversion from RGB, restart markers between strips |
| Decoding: everything between the SOS header and the end marker, including restart markers; it turns colour files into packed 4:2:2 | reading the header, loading the tables; RGB565 is made by the scaler |

Only baseline files (SOF0, 8 bits per colour, Huffman). The original refuses progressive files (SOF2).

## Shortest way to encode

Picture of 640 × 480 at address P in the layout [4:2:0 in lines](#420-in-lines), file buffer F, R bytes of room behind the header. P is a multiple of 64, F of 32, R of 16. B = 0xD0400000.

| Step | |
|---|---|
| 1 | Write the [file header](#file-header) to F and make it exactly 0x270 bytes long. Then 0xFF000010 = 1 (empties the write buffer), and let the cache forget F ... F + 0x270 + R, see [system.md](system.md#cache) |
| 2 | Without interrupts: block interrupt 0x34 in the controller, 0xD0100030 bit 12 = 1 |
| 3 | [Reset](#reset) |
| 4 | [Huffman tables](#huffman-tables) and [quantisation tables](#quantisation-tables) |
| 5 | +0x23C0 = 0x000000A0 (4:2:0, picture in lines) |
| 6 | +0x12C4 = 640, +0x12CC = 480 |
| 7 | +0x2380 = P, +0x2384 = 0, +0x2388 = 0 |
| 8 | +0x238C = 0x80096000 (bit 31 and 640 × 480 × 2), +0x23E4 = 8, +0x23E0 = 8 |
| 9 | +0x23CC = F + 0x270, +0x23C4 = R |
| 10 | +0x23C0 = 0x000040A0, +0x23D0 = 0, +0x23D8 = 0x00070800 (640 × 480 × 1.5) |
| 11 | read +0x23E4 and write the same value back, +0x23E0 = 0x49 |
| 12 | +0x23C0 = 0x000050A1: start |
| 13 | wait until bit 0 of +0x23E4 is 1. If bit 6 is 1 instead, R was too small. Give up after 1 s |
| 14 | n = +0x23F4. The file is F ... F + 0x270 + n, FF D9 included |
| 15 | [Reset](#reset) again |

*Measured: works on both units, with exactly the bytes that the [tests](#tests-without-a-pc) expect.* The original encodes single pictures in this order. For a picture in packed 4:2:2 use 0x10, 0x4010, 0x5011 instead of 0xA0, 0x40A0, 0x50A1 and 0x96000 in step 10.

## Shortest way to decode

The whole file is in RAM, 640 × 480, 4:2:0. T is a buffer of 640 × 480 × 2 = 614 400 bytes, a multiple of 64. B = 0xD0400000.

| Step | |
|---|---|
| 1 | Read the header: DQT, DHT, SOF0, DRI, SOS. If the processor has written the file into RAM: 0xFF000010 = 1. Let the cache forget the range of T |
| 2 | Without interrupts: block interrupt 0x34, 0xD0100030 bit 12 = 1 |
| 3 | [Reset](#reset) |
| 4 | +0x12C4 = 640, +0x12CC = 480 (from SOF0, not rounded) |
| 5 | +0x23C0 = 0x00000020 (sampling 4:2:0) |
| 6 | [Quantisation](#quantisation-tables) and [Huffman tables](#huffman-tables) of the file |
| 7 | +0x1220 = value from DRI, 0 without DRI |
| 8 | +0x2380 = T, +0x2384 = 0, +0x2388 = 0 |
| 9 | +0x23D4 = 0 (whole picture), +0x238C = 0 (whole file) |
| 10 | +0x23CC = address of the first byte behind the SOS header, any address. +0x23C4 = length from there on, rounded up to a multiple of 16 |
| 11 | +0x23C0 = 0x04002020, +0x23D8 = 0x00096000 (640 × 480 × 2) |
| 12 | +0x23A0 = 0, +0x23E4 = 2, +0x23E0 = 2 |
| 13 | +0x23C0 = 0x04003022: start |
| 14 | wait until bit 1 of +0x23E4 is 1. Bit 4 = error. Give up after 1 s |
| 15 | [Reset](#reset) |
| 16 | T holds packed 4:2:2. Make RGB565 of any size from it with the [scaler](scaler.md#shortest-way-to-scale), input format 0 |

*Measured: works.* The original never decodes a whole picture (step 9 with +0x23D4 = 0). It always decodes in blocks that the scaler takes over at once, see
[Decoding to the screen](#decoding-to-the-screen). That needs only 81 920 bytes instead of 614 400.

**In step 14 look at bit 1 first.** *Measured: a good file with restart markers ends with 0x12, so bit 4 is set together with bit 1.* Then the picture is right.

For other files put the code of the [sampling](#control-0x23c0) in the place of 0x20: a 4:2:2 file needs 0x10, 0x04002010 and 0x04003012, a 4:4:4 file 0x00, 0x04002000 and 0x04003002. The total stays rounded
width × rounded height × 2.

## Clocks

No clock gate and no reset bit that belongs only to these units was found. The original opens all gates at the start (0xD0000010 = 0x7FFF, 0xD0000014 = 0xEFFF, 0xD00000E0 = 0x193E, see
[system.md](system.md#system-block-0xd0000000)) and never touches them for JPEG. The boot ROM and the first code of the original write 0 to 0xD07023C0 and 0xD04023C0.

## Pictures in RAM

w = width of the picture in memory. It has to be a multiple of 16 (4:1:1: 32); for 4:2:0 the height, too. There is no register for a longer line, so the lines follow each other without a gap.
The start address is a multiple of 8 at least; 32 or 64 is what the original uses.

### 4:2:0 in lines

1.5 bytes per pixel. **The most useful layout:** the scaler writes and reads it, the sensor path delivers it, the JPEG unit encodes it. Always three lines of w bytes each belong together:

| Line in RAM | Content |
|---|---|
| 3 × k | brightness of picture line 2 × k, one byte per pixel from left to right |
| 3 × k + 1 | colour for the picture lines 2 × k and 2 × k + 1: Cb, Cr, Cb, Cr, ... One pair for 2 × 2 pixels |
| 3 × k + 2 | brightness of picture line 2 × k + 1 |

| Value of pixel (x, y) | Byte offset |
|---|---|
| Y, y even | w × y × 3/2 + x |
| Y, y odd | w × (y − 1) × 3/2 + 2 × w + x |
| Cb | w × (y with bit 0 = 0) × 3/2 + w + (x with bit 0 = 0) |
| Cr | the byte after Cb |

*Measured: encoder, decoder and scaler all have this order, Cb first.*

### Packed 4:2:2

2 bytes per pixel, two pixels share their colour. The order of the four bytes is **Cr, Y of the left pixel, Cb, Y of the right pixel** (*measured*). As half words: Y in bits 15:8, colour in
bits 7:0. Attention: here Cr is first, in 4:2:0 in lines it is Cb.

### Planes

Y, Cb and Cr in three separate areas: w × h bytes of Y, then the colour planes in the size that the sampling of the file has. The decoder writes grey files (Y only) and vertical 4:1:1 files
like this, probably every file if bit 26 of the control register is 1 and bit 13 is 0 (*guess*). Encoding from planes: bit 14 = 0, not used (*guess*).

### Colours

Full range as in every JPEG file: Y, Cb, Cr from 0 to 255, Cb = Cr = 128 is grey.

| | |
|---|---|
| Y | 0.299 × R + 0.587 × G + 0.114 × B |
| Cb | 128 − 0.169 × R − 0.331 × G + 0.5 × B |
| Cr | 128 + 0.5 × R − 0.419 × G − 0.081 × B |

The units know no RGB. A drawing in RGB565 has to be converted by the program before it is encoded (the original does it this way).

## Registers

32 bit accesses everywhere, also for the tables. The set-up registers may only be written while bits 1:0 of +0x23C0 are 0.

| Offset | |
|---|---|
| +0x0000 ... +0x01FC | [quantisation tables](#quantisation-tables) |
| +0x1210 | 1, written after the reset. Meaning unknown |
| +0x1220 | restart interval in MCUs, 0 = none. For decoding; 0 for encoding |
| +0x1238 | 0, written at the reset. Meaning unknown |
| +0x12C4, +0x12CC | width and height in pixels, at most 0x1FFF each |
| +0x12D8, +0x12E0 | read only: width and height rounded up to whole MCUs, bits 15:0. They follow the two above and the sampling |
| +0x2360 | search for a marker: 0xFF, marker << 8, bit 16 = on. Not used; reads 0x0001D5FF (*measured*). +0x2364, bits 27:0: where it was found |
| +0x2380 | address of the picture; with planes: of Y |
| +0x2384, +0x2388 | address of Cb and Cr with planes, else 0 |
| +0x238C | input in pieces: bits 23:0 = bytes in this piece, bit 31 = on, bit 30 = 1 for decoding, 0 for encoding. 0 = everything is there |
| +0x2390, +0x2394 | window for decoding: x, y. Not used |
| +0x2398, +0x239C | window for decoding: width, height. Not used |
| +0x23A0 | 0 is written before decoding |
| +0x23A4 | read only: finished restart intervals while decoding |
| +0x23C0 | [control](#control-0x23c0) |
| +0x23C4 | bytes of JPEG data: room for encoding, length for decoding. At most 0x03FFFFFF. The original clears bits 2:0; after a reset it reads 0x03FFFFF0 (*measured*), so better use multiples of 16. Bit 30: see [below](#the-room-is-used-up) |
| +0x23C8 | never written, reads 0x00300000 (*measured*) |
| +0x23CC | address of the JPEG data: output of the encoder, input of the decoder |
| +0x23D0 | [control 2](#control-2-0x23d0) |
| +0x23D4 | decoding in blocks: 0 = off, 9 = 16 lines, 1 = 32, 3 = 64, 5 = 128, 7 = 256 |
| +0x23D8 | bytes of the picture, 1 ... 0x0FFFFFFF. **Has to be written before every start**, see the tables of [encoding](#total) and [decoding](#total-for-decoding) |
| +0x23DC | reset: see [Reset](#reset) |
| +0x23E0 | interrupt enable, bits as in +0x23E4 |
| +0x23E4 | [flags](#flags-0x23e4), w1c |
| +0x23E8 | never written, reads 0x80000000 (*measured*) |
| +0x23F4 | read only: bytes of JPEG data written so far, FF D9 included. *Measured: exact to the byte* |
| +0x3000 ... +0x32FC, +0x4000 ... +0x47FC | [Huffman tables](#huffman-tables) |

### Control, +0x23C0

| Bits | |
|---|---|
| 0 | 1 = start encoding |
| 1 | 1 = start decoding |
| 3 | window for decoding on. Not used; 0 |
| 6:4 and 9:8 | sampling, see the next table. Write it into a register that is 0 |
| 7 | 1 = the picture in RAM is 4:2:0 in lines |
| 11:10 | unknown, not used, 0 |
| 12 | 1, set together with bit 0 or 1 |
| 26 | 1 for every decoding, 0 for encoding. *Measured: without it the decoder writes nothing and hangs* |
| 13 | 1 = the decoder writes packed 4:2:2. 0 for encoding and for the samplings 0x40, 0x60 and 0x260 |
| 14 | 1 = encoding, 0 = decoding |
| 20:19 | both 1 = twice the width and height, see [Enlarging](#enlarging) |
| 21, 22, 23, 24 | other enlargements, see there |
| 27, 28 | decode to a smaller picture, probably 1/2 and 1/4 (*guess*). Not used; never both, and not bit 28 together with bit 7 |

| Code | Sampling | Factors of Y, Cb, Cr in SOF0 | MCU | |
|---|---|---|---|---|
| 0x00 | 4:4:4 | 11, 11, 11 | 8 × 8 | |
| 0x10 | 4:2:2 | 21, 11, 11 | 16 × 8 | encoding from packed 4:2:2 |
| 0x20 | 4:2:0 | 22, 11, 11 | 16 × 16 | with bit 7 = 0xA0: encoding from 4:2:0 in lines |
| 0x30 | 4:1:1 | 41, 11, 11 | 32 × 8 | |
| 0x40 | grey | one part only | 8 × 8 | output is a plane |
| 0x50 | 4:2:2, vertical | 12, 11, 11 | 8 × 16 | the original avoids it if the width is an odd number of MCUs. It needs even [multiples of 4](#order-for-decoding) |
| 0x60 | 4:1:1, vertical | 14, 11, 11 | 8 × 32 | output is planes |
| 0x120 | | 22, 21, 21 | 16 × 16 | |
| 0x220 | | 22, 12, 12 | 16 × 16 | |
| 0x130 | | 41, 21, 21 | 32 × 8 | output perhaps planes, too (*guess*) |
| 0x260 | | 14, 12, 12 | 8 × 32 | output is planes |

All codes are accepted for decoding. For encoding the original uses only 0x10 and 0xA0. Code 0x90 (bit 7 with 4:2:2, 2 bytes per pixel in lines) is prepared, but not used.

### Control 2, +0x23D0

| Bits | |
|---|---|
| 15:0 | width of the picture in memory, only together with bit 18 or with decoding and bit 7 of the control register |
| 16, 17 | decode to 2/3 of the width, 2/3 of the height. Not used |
| 18 | 1 = encode 1.5 times as large, see [Enlarging](#enlarging) |

### Flags, +0x23E4

| Bit | Meaning | What to do |
|---|---|---|
| 0 | encoding is done | write it back |
| 1 | decoding is done | write it back; clear bits 3:2 of +0x23E0 |
| 2 | decoder: one output block is full, the unit waits | clear the enable bit, use the block, then [go on](#output-in-blocks) |
| 3 | the input piece is used up, the unit waits | clear the enable bit, then give the [next piece](#file-in-pieces) |
| 4 | decoder: something is wrong behind a restart marker. Also set at the end of good files with restart markers | write 0x10; see [Errors](#end-and-errors). It is not known to have an enable bit |
| 5 | took too long? | never switched on |
| 6 | encoder: the room is used up, the unit waits | clear the enable bit, then give [new room](#the-room-is-used-up) |
| 8 | the unit has stopped after +0x23DC = 0x10 (*measured*) | cleared at the reset |

- **After bit 2, 3 or 6 the unit goes on when the flag is written back and the enable bit is set again** (one of the two does it, probably the flag). So write only the bit that is meant, and only
  after the new addresses. An interrupt handler switches off the enable bit and leaves the flag alone, otherwise the interrupt comes again and again or the unit goes on too early.
- *Measured: "encoding is done" also appears with +0x23E0 = 0.* For bits 2, 3 and 6 this is unknown, so set the enable bits also when polling and block the interrupt in the controller.
- 0x17F clears all.

## Tables

### Quantisation tables

| Offset | |
|---|---|
| +0x0000 ... +0x00FC | table for Y, 64 words |
| +0x0100 ... +0x01FC | table for Cb and Cr, 64 words |

- One value per word, 16 bits are written. The plain divisor (1 ... 255), not its reciprocal.
- **Order: row by row, not zigzag.** Word number = 8 × v + u, u = horizontal, v = vertical frequency. In a DQT segment of a file the same values stand in zigzag order, so they have to be sorted when a
  file is written or read. *The sorting list of the original was compared with the standard: identical.*
- Both colours share one table. The original takes the table of the second part of the file, or of the third if that one is missing. A file with three different tables cannot be decoded exactly.
- DQT with 16 bit values: the original skips it; whether the unit takes more than 8 bits is unknown.

### Huffman tables

Two sets, one for Y and one for Cb and Cr together, each with a table for DC and one for AC. They have to be loaded for encoding and for decoding, in the same form.

| | First codes | Index | Values |
|---|---|---|---|
| DC of Y | +0x3000, 16 words of 16 bits | +0x3040, 16 words of 8 bits | +0x3080, 16 words of 8 bits |
| DC of Cb, Cr | +0x3100 | +0x3140 | +0x3180 |
| AC of Y | +0x3200 | +0x3240 | +0x4000, 256 words of 8 bits |
| AC of Cb, Cr | +0x3280 | +0x32C0 | +0x4400, 256 words of 8 bits |

- *Values* = the list of a DHT segment in the same order, one per word. Fill the rest with 0.
- *First codes* and *index* have one entry for every code length L = 1 ... 16, in the word L − 1. Calculate them from the 16 counts of the DHT segment:

| | |
|---|---|
| Start | code = 0, number = 0 |
| For L = 1 ... 16 | first code of L = lower 16 bits of code; index of L = number; then number = number + count of L, code = (code + count of L) × 2 |

- **Fill in all 16 lengths**, also those without a code. The unit probably finds the length of a code by comparing with the next entry (*guess*).
- For encoding use the example tables of the JPEG standard (Annex K, tables K.3 to K.6) and write the same ones into the DHT segments. Other tables should work as well (*guess*).
- The tables survive a reset (the original loads the Huffman tables once per picture, although it resets the unit before every strip).
- If a file has no DHT segment (many MJPEG films), load the tables of the standard.

Test values, calculated from the tables of the standard with the rule above. *They were compared with what the original loads: identical.* Hexadecimal, L = 1 ... 16:

| Table | |
|---|---|
| DC of Y, first codes | 0 0 2 E 1E 3E 7E FE 1FE 3FE 7FC FF8 1FF0 3FE0 7FC0 FF80 |
| DC of Y, index | 0 0 1 6 7 8 9 A B C C C C C C C |
| DC of Cb, Cr, first codes | 0 0 6 E 1E 3E 7E FE 1FE 3FE 7FE FFE 1FFC 3FF8 7FF0 FFE0 |
| DC of Cb, Cr, index | 0 0 3 4 5 6 7 8 9 A B C C C C C |
| AC of Y, first codes | 0 0 4 A 1A 3A 78 F8 1F6 3F6 7F6 FF4 1FF0 3FE0 7FC0 FF82 |
| AC of Y, index | 0 0 2 3 6 9 B F 12 17 1C 20 24 24 24 25 |
| AC of Cb, Cr, first codes | 0 0 4 A 18 38 78 F6 1F4 3F6 7F6 FF4 1FF0 3FE0 7FC2 FF88 |
| AC of Cb, Cr, index | 0 0 2 3 5 9 D 10 14 1B 20 24 28 28 29 2B |

## Reset

Before every picture or strip, after it, and after every error or time-out. The same steps stop a unit that is working.

| Step | |
|---|---|
| 1 | +0x23E0 = 0 |
| 2 | +0x23DC = 0x10, then wait until bit 4 of it reads 0. **Not longer than 10 ms**, then go on with step 3 |
| 3 | +0x23C0 = 0, +0x1238 = 0 |
| 4 | +0x23DC = 3, then 0 |
| 5 | +0x23E4 = 0x17F |

*Measured: a unit that hangs never clears bit 4, however often step 2 is repeated. +0x23C0 = 0 ends its job, and after steps 4 and 5 it works again.* The original waits without a limit.

Before a new job in addition:

| Step | |
|---|---|
| 6 | +0x23D0 = 0, +0x1210 = 1, +0x1220 = 0 |
| 7 | +0x23CC, +0x2380, +0x2384, +0x2388 = 0xF8500000. Writes to this address disappear, so a mistake does no harm |
| 8 | +0x238C = 0, +0x23D4 = 0, +0x23C4 = 0x03FFFFFF |

The idle unit has 0 in the address registers and 0x03FFFFF0 in +0x23C4 (*measured*). These are most probably the values after a reset, so set everything again for every job.

## Encoding

### File header

The unit writes only the data behind the SOS header. The program writes everything before it:

| Segment | Bytes | |
|---|---|---|
| SOI | 2 | FF D8 |
| SOF0 | 19 | the size **of the finished picture**, sampling 22 11 11 (4:2:0) or 21 11 11 (4:2:2). Quantisation table 0 for Y, 1 for Cb and Cr |
| DQT, twice | 2 × 69 | zigzag order |
| DHT, four | 33 + 183 + 33 + 183 | DC 0 and AC 0 for Y, DC 1 and AC 1 for Cb and Cr |
| DRI | 6 | only for [strips](#encoding-in-strips) |
| SOS | 14 | three parts in one scan, Y, Cb, Cr |

Together 611 bytes with DRI. The unit starts to write at a multiple of 16 in all known cases, so fill up the header with a comment segment somewhere before SOS (FF FE, length, bytes): 13 bytes make it 624 = 0x270.
*This is the arrangement in the films of the camera, measured.* Whether +0x23CC may be any address for encoding is unknown.

### Order

As in the [shortest way](#shortest-way-to-encode). Remarks:

- Width and height are the true ones. If they are no multiple of the MCU, the unit rounds them up (+0x12D8, +0x12E0) and reads that much from RAM. Write the true size into SOF0.
- +0x238C: more than there is does no harm. The original writes w × h × 2 for single pictures, also for 4:2:0, and the exact number of bytes for strips. 0 = no pieces should work as well: it is
  prepared, but not used.
- Bits 26, 13 and 3 of the control register have to be 0, bit 14 has to be 1.

### Total

For +0x23D8. w, h = the rounded sizes, bits 15:0 of +0x12D8 and +0x12E0.

| Picture in RAM | Control before the start | +0x23D8 |
|---|---|---|
| packed 4:2:2 | 0x4010 | w × h × 2 |
| 4:2:0 in lines | 0x40A0 | w × h × 3/2 |
| 0x90, not used | 0x4090 | w × h × 2 |

### End and length

- Bit 0 of +0x23E4 = everything is written. +0x23F4 = number of bytes from +0x23CC on, including FF D9. *Measured: in one strip the end was exactly at a boundary of 32 bytes, and the count was right.*
- Bits 1:0 of the control register are only known to go back to 0 by the reset.
- Before the processor reads the data, let the cache forget the range.

### The room is used up

Bit 6 of +0x23E4: +0x23C4 bytes are written and the unit waits. Go on with another buffer:

| Step | |
|---|---|
| 1 | Sometimes the data end exactly here, then "done" follows by itself. The original looks for FF D9 in the last 17 bytes of the full buffer; if it is there it only waits for bit 0 |
| 2 | +0x23C4 = size of the new room (a multiple of 8, better 16) with bit 30 = 1 |
| 3 | +0x23CC = its address, a multiple of 8 |
| 4 | +0x23E4 = 0x40, then set bit 6 of +0x23E0 |

- +0x23F4 goes on counting over all buffers.
- How much room? The original takes 0x40000 bytes for single pictures up to a width of 320 and 0x100000 for larger ones.
- The original saves large photos like this: two buffers of 0xAF000 bytes, one is written to the card while the unit fills the other one.
- To give up a picture that is too large: go on with address 0xF8500000 and wait for the end, or reset.

### Enlarging

The unit can enlarge while it encodes. Only unit 0 in the original.

| Factor | Bits | Total for +0x23D8 | Then +0x12C4, +0x12CC | |
|---|---|---|---|---|
| **4:2:0 in lines (0xA0)** | | | | |
| 1.5 | +0x23D0 = 0x40000 + w | w × h × 3/2, h rounded up to a multiple of 32 | w × 3/2, h × 3/2 | *works: measured in films* |
| 2 | 20:19 | w × h × 6 | 2 × w, 2 × h | used if a film is at least twice as wide as the sensor picture |
| height × 2 | 24 | w × h × 4 | w, 2 × h | not used |
| **packed (0x10)**, w up to 0x500 | | | | |
| 2 | 20:19 | w × h × 8 | 2 × w, 2 × h | not used |
| 4 | 21 | w × h × 32 | 4 × w, 4 × h | not used |
| height × 9/8 | 22 | w × 9/8 h × 2 | w, 9/8 × h | not used |
| height × 2 | 24 | w × h × 4 | w, 2 × h | prepared for 4:2:2 films; the films of this camera are 4:2:0 |

*"2" with 4:2:0 in lines, measured: 320 × 240 is right, 1920 × 1440 is not (much more data, and not the picture). The limit is somewhere in between, perhaps the 0x500 = 1280 dots of the packed format.*

Order: write the size of the picture **in RAM** into +0x12C4 and +0x12CC, read w and h from +0x12D8 and +0x12E0, set the bits, write the total, **then** write the size of the finished picture into
+0x12C4 and +0x12CC, then start. Bit 23 is needed in addition for "2" and "height × 2" if the sampling is not 4:2:2 and bit 7 is 0.

| Example: strip of 960 × 32, 4:2:0 in lines | × 1.5 | × 2 |
|---|---|---|
| +0x12C4, +0x12CC | 960, 32 | 960, 32 |
| +0x23C0 | 0x000040A0 | 0x001840A0 |
| +0x23D0 | 0x000403C0 | 0 |
| +0x23D8 | 0x0000B400 | 0x0002D000 |
| +0x12C4, +0x12CC again | 1440, 48 | 1920, 64 |
| start: +0x23C0 | 0x000050A1 | 0x001850A1 |

### Input in pieces

For a picture that arrives bit by bit. **Not used**, but it would give one continuous file without restart markers, so it is worth a test:

| Step | |
|---|---|
| 1 | First piece: +0x238C = 0x80000000 + bytes of this piece, before the start |
| 2 | Bit 3 of +0x23E4: the piece is used up |
| 3 | +0x2380 (+0x2384, +0x2388) = next piece, +0x238C = 0x80000000 + bytes, +0x23E4 = 8, then set bit 3 of +0x23E0 |

## Encoding in strips

The proven way for pictures that are larger than the RAM or still on their way from the sensor: **every strip is an encoding of its own**, the program joins them with restart markers.

| | |
|---|---|
| Lines per strip in RAM | 32; a multiple of the MCU height, also after enlarging |
| Bytes per strip | w × 32 × 3/2 (4:2:0 in lines), 960 × 32 → 46 080 |
| MCUs per strip = DRI | (W / 16) × (H / 16) for 4:2:0, (W / 16) × (H / 8) for 4:2:2; W, H = size of one **finished** strip |
| Strips | height / 32, rounded up. The last strip is encoded in full; its superfluous lines are not visible because SOF0 has the true height |

One strip. Everything that is the same for all strips has to be written again because of the reset, only the Huffman tables stay:

| Step | |
|---|---|
| 1 | [Reset](#reset), all steps |
| 2 | control = 0xA0, size = w × 32, address of the strip, +0x238C = 0x80000000 + bytes of the strip (0x8000B400 for 960 × 32), +0x23E4 = 8, bit 3 of +0x23E0 |
| 3 | quantisation tables (the original loads them again; whether that is needed is unknown) |
| 4 | +0x23CC = where the last strip has ended, +0x23C4 = room that is left |
| 5 | bit 14, enlarging, total, start as above. +0x1220 stays 0: the markers are made by the program |
| 6 | At the end: n = +0x23F4 |

Joining, p = address of the last byte of this strip = +0x23CC + n − 1. There stands the D9 of the end marker, before it the FF:

| Step | |
|---|---|
| 1 | Last strip: nothing to do, FF D9 is the end of the file |
| 2 | While p is not 31 modulo 32: write 0xFF to p, p = p + 1 |
| 3 | Write 0xD0 + (number of the strip & 7) to p, counted from 0 |
| 4 | The next strip starts at p + 1, a multiple of 32 |

So there are 0 to 31 fill bytes 0xFF before a marker. The standard allows them, and every decoder has to skip them. If the D9 already stands at 31 modulo 32, it is just replaced.
*Measured in two films: 285 pictures, 23 strips each, always like this; players on the PC show them.*

Watch the cache: the processor changes bytes in a range that the unit has written. Forget the lines around the end of the strip first, write, then 0xFF000010 = 1. The next strip starts in a
new line of the cache, that is what the 32 bytes are good for.

### While the picture is still arriving

| Step | |
|---|---|
| 1 | Scaler 1 writes the picture of the camera in strips of 32 lines through its [second output](scaler.md#second-output), always into another buffer |
| 2 | A strip is complete: put it into a queue and give the scaler a free buffer for the strip after the next one |
| 3 | JPEG unit 0 encodes the strips of the queue one after the other, a buffer is free again when its strip is done |
| 4 | A strip is lost if no buffer was free. Then drop the whole picture |

At 25 pictures per second and 23 strips there are 1.7 ms per strip on average; 6 buffers of 46 080 bytes are enough for the original.

## Decoding

### Header of the file

| Segment | Needed |
|---|---|
| DQT | tables 0 ... 3, 8 bits; which one belongs to which part stands in SOF0 |
| DHT | DC 0, 1 and AC 0, 1; which one belongs to which part stands in SOS |
| SOF0 | size, sampling factors. One or three parts |
| DRI | restart interval → +0x1220 |
| SOS | the data start behind this segment |
| APP0 ... APP15, COM | skip |

The tables of the first part go to the places for Y, those of the second part to the places for Cb and Cr. The unit skips fill bytes before restart markers: the camera plays its own films, which have them.

### Order for decoding

As in the [shortest way](#shortest-way-to-decode). The start is refused by the original if one of these is not true, so better keep to them:

| | |
|---|---|
| 4:2:2, 4:2:0 | the rounded width is a multiple of 16 |
| 4:1:1 | the rounded width is a multiple of 32 |
| 4:2:0, vertical 4:2:2 | the rounded height is a multiple of 16 |
| 4:4:4, vertical 4:2:2 (MCUs that are 8 dots wide) | **the rounded width is a multiple of 32.** The unit does not notice if it is not, see below |
| bits 27 and 28 | not both |

That is always the case when +0x12C4 and +0x12CC were written and the sampling is right. The lines in the output have the **rounded** width.

**Files with MCUs of 8 dots:** *measured with 88 small pictures, 22 widths from 8 to 256 dots, packed 4:2:2.* If the width, rounded up to 8, is a multiple of 32, every dot is in its place. With every other width the unit says "done"
as usual, but only the first dots of the picture are where they belong, and it writes behind the end of the picture: up to 12 % more than the total if it is decoded in one go, and far behind the buffer if the output comes
[in blocks](#output-in-blocks). That destroys the memory of others. So a program has to refuse such a file, or put empty MCUs at the end of every line of MCUs until there are 32 dots, see [Files that have to be written again](#files-that-have-to-be-written-again). Photos in 4:4:4
come from programs on a PC, and widths like 1080 are common.

### Total for decoding

For +0x23D8; w, h = rounded sizes, or the size of the window if that is on:

| Output | +0x23D8 |
|---|---|
| packed 4:2:2 (bits 26 and 13 = 1) | w × h × 2 |
| grey, one plane | w × h |
| planes, 4:2:0, 4:1:1, vertical 4:1:1 | w × h × 3/2 |
| planes, 4:2:2, vertical 4:2:2 | w × h × 2 |
| planes, 4:4:4 | w × h × 3 |

### End and errors

- Bit 1 of +0x23E4 = done, whatever bit 4 says.
- The original ignores the error if the picture is complete: (+0x23A4 + 1) × restart interval has reached the number of MCUs. Without DRI every error counts.
- Use a time limit all the same: without bit 26 of the control register the unit waits for ever. Then [reset](#reset).

*Measured with 4:2:0 files of 640 × 480 without restart markers:*

| File | What the decoder does |
|---|---|
| cut in the middle | done after 3.2 ms, no error |
| without FF D9 | done after 3.9 ms, no error |
| 20 000 times 0x00, or 0xFF, instead of the data | done after 4.0 or 2.6 ms, no error |
| 12 wrong bytes, eight files | done after 3.8 ... 3.9 ms, no error |
| the header claims 320 × 240 | done after 0.8 ms |
| the header claims 1280 × 960 | done after 11.2 ms, no error |

**It has always written exactly the bytes in +0x23D8 and nothing behind them.** So a damaged file can do no harm to the memory, but the unit does not tell that it is damaged. After each of these
files a good one was decoded without any mistake.

### File in pieces

If the file does not fit into the RAM. The original reads photos from the card like this, 0x8000 bytes at a time:

| Step | |
|---|---|
| 1 | Read the first piece into a buffer at a multiple of 16 (64 is used) and parse the header |
| 2 | +0x23CC = first byte behind the SOS header, any address. +0x238C = 0xC0000000 + bytes from there to the end of the buffer, +0x23E4 = 8, set bit 3 of +0x23E0 |
| 3 | +0x23C4 = length of the whole file (more than needed does no harm) |
| 4 | Start |
| 5 | Bit 3 of +0x23E4: the piece is used up. Read the next one; the same buffer may be used again |
| 6 | +0x23CC = its address, a multiple of 16. +0x238C = 0xC0000000 + bytes, +0x23E4 = 8, set bit 3 of +0x23E0 |

Only the last piece may have a length that is no multiple of 16 (*guess*).

### Output in blocks

+0x23D4 ≠ 0: the unit writes a block of N lines to +0x2380, the next one directly behind it, then the first place again and so on. After every block it sets bit 2 of +0x23E4 and waits.

| | |
|---|---|
| Buffer | 2 × N × rounded width × 2 bytes |
| Preparation | +0x23D4 = code of N, +0x23E4 = 4, set bit 2 of +0x23E0 |
| Go on with the other place | +0x23E4 = 4, set bit 2 of +0x23E0 |
| The last block | may be shorter. "Done" comes instead of "block full" |

### Grey files

**Nobody knows how to decode them with this unit.** The original has nothing for grey files and probably shows them wrongly. *Measured with a grey test picture, always with bit 26 of the control register:*

| Control register | Result |
|---|---|
| 0x04000040 | only two different values in the whole output |
| 0x04002040 | many values, but not the picture |
| 0x04000000, 0x04000020 | the same value everywhere |
| 0x040000C0 (bit 7) | **the whole chip stopped,** only the watchdog helped |

**The way out:** do not give such a file to the unit, but a 4:4:4 file with the same brightness and without colours, see the next section.

Progressive files are not known by the unit at all. They would need a complete decoder in software; VeedPack says that it cannot show them.

### Files that have to be written again

Two kinds of files are too much for the unit: grey ones, and those with MCUs of 8 dots if the width, rounded up to 8, is no multiple of 32. The processor can make a file out of them that the unit decodes, piece by piece while the unit
is working (see [File in pieces](#file-in-pieces)). It only has to know where the codes begin and end, not what the dots look like:

| | |
|---|---|
| Header | nothing has to be written, the unit gets its registers. Grey files: sampling 4:4:4. No restart interval |
| The first code of every block (DC) | has to be written anew. It is the difference to the block before, or to 0 behind a restart marker; the new file has no markers. Use the DC table of the standard for it, the one of the file may not have all sizes |
| All other codes of the block | copy the bits as they are |
| Grey files | two empty blocks behind every block: Cb and Cr |
| The end of a line of MCUs | empty MCUs until there are 32 dots, or 4 MCUs. Leave them out when the picture is made smaller, they are not a part of it |
| An empty block | the code for "no difference" and the code for "end of the block". If the table of the file does not have the second one, it gets one more code with 16 bits for it; the unit accepts that (*measured*) |
| 0xFF in the data | a 0x00 behind it, as in every JPEG file |

*Measured on the camera with 20 files: 4:4:4, vertical 4:2:2 and grey, widths 8, 40, 104, 112, 1080, with and without markers, whole and in pieces. Every picture is right, and no byte is written outside of the buffers.*

It costs about 200 cycles of the processor for each byte of the file and 420 for each block. *Measured:* 129 ms for a file of 73 KB. In the model a photo with 1080 × 1440 dots needs 0.5 s (174 KB) to 0.9 s (469 KB); with 1088 dots
in a line it is 0.04 s, because such a file goes to the unit as it is.

### Smaller pictures, window, 4:2:0 in lines

All **not used** by the original. Only the first one has been tried:

| | |
|---|---|
| Decoding to 4:2:0 in lines | bit 7 of the control register = 1, +0x23D0 = rounded width. Only for 4:2:0 and 4:2:2 files. Total w × h × 3/2. *Measured with a 4:2:0 file (0x040020A0): works, needs a quarter less memory* |
| 2/3 of the width | the same with a 4:2:0 file, +0x23D0 = 0x10000 + width × 2/3, rounded sizes multiples of 16, the width also of 3. Total w × h |
| 2/3 of the height | +0x23D0 = 0x20000 + width, the height a multiple of 3. Total w × h |
| both | +0x23D0 = 0x30000 + width × 2/3. Total w × h × 2/3; the original has two exceptions: 0x153B00 for 1920 × 1088, 0xFEC40 for 1440 × 1088 |
| 1/2, 1/4 | bit 27 or 28 of the control register. How the total changes is unknown |
| Window | +0x2390 ... +0x239C, multiples of 8 (16 for 4:2:2 and 4:2:0, 32 for 4:1:1), bit 3 of the control register = 1 |

**Never bit 7 with a grey file,** see above.

*Measured in our own tests with bit 26 set:* a window of 160 × 96 is right (mean error 1.4 of 255). Separate planes of a 4:2:0 file and the outputs of 1/2 and 1/4 did not contain the picture that the test expected (mean error 33 to 98), so
their layout or the total is still unknown.

## Decoding to the screen

A file of any size becomes an RGB565 picture of any size, with two blocks as the only extra memory. The decoder fills one block while scaler 0 reads the other one. **This is how the original shows
photos and films.** B = 0xD0400000, S = 0xD1300000. N = 32 lines (decoder code 1, scaler code 3); 16 lines (9 and 2) are used, too.

| Step | |
|---|---|
| 1 | Decoder: steps 1 to 8 of the [shortest way](#shortest-way-to-decode), but +0x2380 = K. K = buffer of 2 × 32 × rounded width × 2 bytes, a multiple of 64 |
| 2 | +0x23D4 = 1, +0x23E4 = 4, set bit 2 of +0x23E0 |
| 3 | Scaler 0: set it up as in [scaler.md](scaler.md#input-in-blocks), input format 0, input blocks of 32 lines. **Do not start it yet** |
| 4 | Decoder: address and length of the data, control, total, start |
| 5 | Wait for bit 2 (block full) or bit 1 (done) of +0x23E4 of the decoder; bit 4 = error, time limit 1 s. The blocks are at K, K + 64 × width, K, ... |
| 6 | First block: S+0x48 = K, then bit 0 of S+0x00 = 1: the scaler starts |
| 7 | Every other block: wait for bit 8 of the scaler flags S+0x84 (it has used up its block), S+0x48 = address of the new block, then set bit 1 of S+0x00 |
| 8 | After "block full" let the decoder go on: +0x23E4 = 4, set bit 2 of +0x23E0. Back to step 5 |
| 9 | After "done": as long as the scaler has not set bit 1 of S+0x84, it still needs the last block: step 7. Then wait for bit 1 of S+0x84: the picture is complete |
| 10 | Stop the scaler, reset the decoder. Let the cache forget the picture |

The decoder may already go on after step 6 or 7 because it writes to the other place. It must not be told to go on before the scaler has finished with that place.

## Tests without a PC

With simple pictures the program can check the unit itself. The bytes follow from the JPEG standard with the example Huffman tables; *they were compared with another encoder on the PC*.

| No. | Do | Expected |
|---|---|---|
| 1 | Encode 640 × 480, 4:2:0 in lines, all 460 800 bytes = 0x80, any quantisation table | n = 4802: 1200 times 28 A2 8A 00, then FF D9 |
| 1b | Encode 640 × 480, packed 4:2:2, all 614 400 bytes = 0x80 | n = 6002: 1200 times 28 A0 02 8A 00, then FF D9 |
| 2 | Decode the result of test 1 | every byte of the picture is 0x80 |
| 3 | As test 1, but the first byte of every colour pair = 0x88, and the first value of the quantisation table for Cb and Cr = 16 | the data start with 28 A2 8A **D0**: Cb is first. 28 A2 8A **0D**: Cr is first |
| 4 | As test 1b, but the bytes 88 80 80 80 again and again, the same table | 28 **AD 00**: Cb is first. 28 **A0 D0**: Cr is first |

If the bytes of test 1 are wrong, look at the Huffman tables first; the quantisation has no influence there.

*Measured on the camera: tests 1 and 3 on both units, 1b and 4 on unit 1. Cb is first in test 3, Cr in test 4.*

## Limits and speed

| | |
|---|---|
| Largest width and height | 0x1FFF = 8191 each; for decoding the original stops at 0x1FF0 = 8176. 8000 × 6000 is made by the original, in strips |
| Size of one encoding | +0x23D8 up to 0x0FFFFFFF |
| JPEG data of one encoding | 0x03FFFFFF bytes, more with [new room](#the-room-is-used-up) |
| Piece of input | 0x00FFFFFF bytes |

*Measured, SYSCLK 144 MHz, from the start to the flag:*

| 640 × 480 | ms |
|---|---|
| Encoding, 4:2:0 in lines, picture of one colour, 5 KB | 2.45 |
| Encoding, 4:2:0 in lines, picture with many details, 59 KB | 3.37 |
| Encoding, packed 4:2:2, picture of one colour | 3.26 |
| Encoding, enlarged to 1280 × 960, 112 KB | 10.9 |
| Decoding, 4:2:0 file | 3.85, with 59 KB 4.65 |
| Decoding, 4:2:2 file | 4.83 |
| Decoding, 4:4:4 file | 6.97 |
| Decoding to 4:2:0 in lines, 4:2:0 file | 3.78 |
| Decoding, 320 × 240, 4:2:0 file | 1.64 |

So about 1.3 SYSCLK per pixel, and more for every byte of JPEG data. A photo of 1280 × 720 takes about 10 ms.

## Films and large photos

How the original does it, as an example of what is possible:

| | Films | Large photos |
|---|---|---|
| Source | the camera delivers 960 × 720, see [camera.md](camera.md#sizes). Scaler 1 writes it through its second output into 6 buffers of 960 × 32 pixels, 4:2:0 in lines | one picture of 640 × 480 is caught completely in RAM, then the camera path is stopped |
| Enlarging | **by the JPEG unit**: 1.5, so 1440 × 1080 | **by scaler 0**: it writes blocks of 32 finished lines alternately into two buffers of W × 48 bytes |
| Encoding | unit 0, one strip after the other, while the picture is still arriving | unit 0, one strip after the other. The scaler waits until a buffer is free |
| Output | one buffer per picture, 16 × 0x2F800 bytes for 1440 × 1080 (24 × 0x20800 for a width of 1280) | two buffers of 0xAF000 bytes, written to the card alternately |
| Result, *measured for films* | 23 strips, DRI = 270 (90 × 3 MCUs), about 85 KB per picture, 25 pictures per second. The header of the film says 30 | up to 8000 × 6000 = "48M": 188 strips of 8000 × 32 |

So a photo of any size contains nothing that is not in the 640 × 480 pixels of the caught picture. An own program can do better: 960 × 720 is prepared in the original, but not used, and the sensor
has 1280 × 720, see [camera.md](camera.md#sizes).

The quality values of the original on the usual scale of 1 to 100: photos 75, small pictures 85 to 90, films 40 (colour 50), webcam 40.

## Interrupts

| Number | | Mask bit |
|---|---|---|
| 0x37 | unit 0 | 0xD0100030 bit 9 |
| 0x34 | unit 1 | 0xD0100030 bit 12 |

1 = blocked. The source is cleared by the flags in +0x23E4 or by the enable bits in +0x23E0. Change +0x23E0 outside of the handler only while the interrupt is blocked, because both use read, change, write.
No DMA channel takes part. Cache: see [system.md](system.md#cache).

## Check list

Unit 0, read from the running camera while it was idle, the same on the home page, in photo and video mode and with USB. All other registers from 0xD0702300 to 0xD07023FC read 0. *Measured*

| Register | Value | |
|---|---|---|
| 0xD0702360 | 0x0001D5FF | nothing writes it: value after a reset |
| 0xD07023BC | 0x60000000 | never used |
| 0xD07023C0 | 0x00000000 | control |
| 0xD07023C4 | 0x03FFFFF0 | value after a reset |
| 0xD07023C8 | 0x00300000 | never written |
| 0xD07023D8 | 0x00000000 | |
| 0xD07023E0 | 0x00000000 | |
| 0xD07023E4 | 0x00000000 | no flag |
| 0xD07023E8 | 0x80000000 | never written |
| 0xD07023F4 | 0x00000000 | |
| 0xD0100030 | 0xDAECE650 | home, photo, video. Bit 9 = 1: unit 0 blocked, bit 12 = 0: unit 1 open. 0xDBFDE650 on the USB page |

Not read yet: 0xD0400000 ... and the rest of 0xD0700000.

## To be measured on the camera

None of these is needed for a camera. They only make a program faster or simpler.

| Question | How |
|---|---|
| Does the encoder make restart markers itself? | +0x1220 = 40 for a picture of 640 × 480, look for FF D0 ... FF D7 in the data |
| Input in pieces for encoding | encode a picture in two pieces of 240 lines and compare the file with the one from a single piece |
| Decoding with bits 27, 28 | total as for the smaller size, look at what is written. It would save the scaler for thumbnails |
| Enlarging with unit 1 | the same strip with both units |
| Alignment of +0x23CC and +0x23C4 | encode to an address that is no multiple of 16; write 0x03FFFFFF to +0x23C4 and read it back |
| Meaning of +0x1210, +0x1238, +0x23C8 and bits 11:10 of the control register | read both units completely after a reset, then change one at a time and compare the file |
