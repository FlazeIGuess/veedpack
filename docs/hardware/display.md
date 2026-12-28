# Screen and projector

How a picture gets from RAM onto the panel, starting from a chip that has just been started by its boot ROM. The projector needs nothing of its own: it shows the
same picture, only its lamp is switched. *measured*

## The parts

| Part | | |
|---|---|---|
| Panel | 240 columns × 320 rows, RGB565, mounted sideways: its 320 rows are the width of the picture. Controller NV3030A | *size, format, direction measured; controller derived* |
| Bus | "8080" type: 8 data lines, chip select, command/data, write. Nothing is ever read | *derived* |
| Picture memory | is inside of the panel. A picture is sent once and stays until the next one comes | *derived* |
| Display block | 0xD0500000, fetches a picture from RAM by itself and sends it over the bus | *derived, all values measured* |
| Rotator | 0xC0240000, turns a picture of 320 × 240 into one of 240 × 320 | *measured* |

- There is only this panel. It is not recognised in any way, no identification is read. *derived*
- **No pin of the chip resets the panel**: no pin changes around the start of the panel, so it has to reset itself when the supply comes up. *derived: every pin that is ever driven was checked*
- After a restart of the chip without loss of power the panel still has its settings and the old picture. The original then sends the complete start sequence once more. *derived*

## Shortest way to a picture

No rotator, no interrupts, no waiting for the panel. Every step is explained below.

| Step | |
|---|---|
| 1 | Clock gates and regulators, see [Clocks and supplies](#clocks-and-supplies) |
| 2 | Pins 0x25 (light) and 0x26 (lamp): output, 0. Pins 0x20 and 0x39: output, 0 as well, see [Pins](#pins) |
| 3 | Display block off: 0xD05002C0 = 0, 0xD05001FC = 0, 0xD0500188 = 0, 0xD050018C = 0xFFFF, bit 21 of 0xD05003C8 = 0 |
| 4 | 0xD0000074: set bits 7:6 |
| 5 | 0xC0000108: bits 27 and 13 = 0. Pins of the bus: outputs. Send the [start sequence](#start-sequence) by switching the pins |
| 6 | Write the [set-up values](#set-up) of the display block |
| 7 | Fill 153 600 bytes in the order of the panel: the point (x, y) of the 320 × 240 picture is the half word number `x * 240 + 239 - y` |
| 8 | 0xD05001E0 = address of these bytes, then set bit 0 of 0xD05002C0. Bit 19 of 0xD050018C becomes 1 when the picture is over; write it back to clear it. Interrupt 0x3B stays masked |
| 9 | Wait 100 ms, then pin 0x25 = 1. Before the first picture the memory of the panel contains anything (*guess*) |

The original has the same order, with the rotator and interrupts in addition. *derived*

## Clocks and supplies

Written once at the very start, before anything else of the display. *derived; all values measured on the running camera*

| Register | Value | |
|---|---|---|
| 0xD0000010 | 0x00007FFF | clock gates, 1 = on |
| 0xD0000014 | 0x0000EFFF | clock gates, 1 = on |
| 0xD00000E0 | 0x0000193E | more clock gates, 1 = on |
| 0xD000000C | bit 12 = 0 | change only this bit; other bits belong to the camera sensor |
| 0xD000005C | bit 8 = 1 | change only this bit; bits 5:0 are the factor of the PLL |
| 0xD0000074 | bits 7:6 = 11 | clock of the display output. Written later, directly before the panel is started. Reads 0xC0 |

- Which single bits belong to the display block, to the rotator and to the pins is unknown, so write the whole values. Not the display: bit 14 of 0xD0000010 and bit 11 of 0xD00000E0
  (another block switches them on and off together, *derived*); probably also not the bits that stay on when the camera is switched off, 0x17 in 0xD0000010 and 0xC080 in 0xD0000014 (*guess*).
- No reset bit for the display block or the rotator is known. Step 3 above brings the display block into a known state. 0xD0000018 resets blocks (1, then 0; bits 6:5 are the I2C block,
  *derived*); if one of its other bits is the display is unknown, and the original does not use it for that.
- A test if the display block has its clock: 0xD05002D0 reads 0x01240000 and 0xD05002E0 reads 0x06900000. Nothing writes them on this camera, so these are the values
  after a reset. *measured; meaning derived*

The original also sets these fields at the start. They look like the voltage regulators of the chip. **It is unknown whether the panel hangs on one of them**, so set them too,
before the start sequence:

| Register | Field | Whole register on the running camera |
|---|---|---|
| 0xD0000020 | bits 6:4 = 1 | 0x00000D10 |
| 0xD0000050 | bits 5:4 = 1, bits 3:0 = 0xC; later, together with [pin 0x24](system.md#on-this-board), bits 3:0 = 0xA | 0x0000001A |
| 0xD0000064 | bits 7:4 = 4, bits 10:8 = 1 | 0x0000014D |
| 0xD00000AC | bits 3:0 = 4 (voltage of the RAM, the header for the boot ROM sets it already) | 0x00000104 |

*derived, whole values measured.* Together with 0xD0000050 the original clears bit 4 of register 3 of the slow register block 0xC0050000: +0x04 = number, +0x08 = value, +0x0C = 1 write or 2 read,
wait for bit 0 of +0x10, read the value from +0x14. *derived*

Probably not needed for the screen: 0xD0000008. It is 0 while the camera shows its USB page, 0x19 in the other modes. *values measured*

## Pins

| Pin | | Use | |
|---|---|---|---|
| 0x00 ... 0x07 | IOA0 ... 7 | data D0 ... D7 | *derived, the levels on the running camera fit* |
| 0x11 | IOB1 | RS: 0 = command, 1 = data | *derived, the levels fit* |
| 0x12 | IOB2 | CS, active low | *derived, the levels fit* |
| 0x13 | IOB3 | WR, the panel takes the byte when it goes from 0 to 1 | *derived, the levels fit* |
| 0x10 | IOB0 | meant as RD: the original drives it to 1 and never uses it. The display block does not have it among its pins | *derived* |
| | | It reads 0 although 1 is driven, so something else holds it | *measured* |
| 0x20, 0x39 | IOC0, IOD9 | **unknown.** Output, attribute 1, drive strength 0, value 0 from the very start for ever. They could switch a supply, so do the same | *derived; pin state measured* |
| 0x25 | IOC5 | light of the screen, 1 = on | *measured* |
| 0x26 | IOC6 | lamp of the projector, 1 = on | *measured* |
| unknown | | TE, output of the panel, see [Tearing](#tearing) | |

Registers of a port, base 0xC0000000 + port × 0x20, one bit per pin:

| Offset | |
|---|---|
| +0x00 | level at the pin |
| +0x04 | output value |
| +0x08 | direction, 1 = output |
| +0x0C | attribute: 1 for an output; for an input 1 = floating, 0 = pull resistor in the direction of the output value |
| +0x10 | drive strength; 0 for all pins of the display and for port C |

*derived, known pins measured*

Which pins the display block uses is selected in 0xC0000108. Both bits have to be 0; the register reads 0x01000200 on the running camera (bits 24 and 9 belong to other parts).

| Bit | 0 | 1 |
|---|---|---|
| 27 | data on 0x00 ... 0x07 | data on 0x20 ... 0x27 |
| 13 | RS, CS, WR on 0x11, 0x12, 0x13 | control lines on 0x28 ... 0x2B |

No register was found that switches between "pin" and "display block". The pins follow the port registers as long as 0xD05002C0 is 0. As soon as the display block is
set up it owns them, also between two pictures (*measured: then the levels differ from the output values*). That they come back with 0xD05002C0 = 0 is a *guess* from the order of the start.

## Sending a byte to the panel

### By switching the pins

The start sequence is sent like this. *derived*

Preparation: port A attribute, direction: set bits 7:0; output bits 7:0 = 0. Pins 0x10 ... 0x13: attribute 1, direction output, output 1.

| Step | |
|---|---|
| 1 | CS = 0 |
| 2 | RS = 0 for a command, 1 for a parameter |
| 3 | port A output (0xC0000004) = the byte |
| 4 | WR = 0 |
| 5 | WR = 1 |
| 6 | CS = 1 |

CS goes up after every byte. There are no waits besides the time that the calls need, roughly 0.1 µs per step (*guess*); the limits of the panel are not known from this. Keep WR at least
50 ns low and high (*guess*).

Pixels can be sent in the same way after command 0x2C: RS = 1, first bits 15:8, then bits 7:0 (*guess, usual for this bus*). That is slow, but it tests the panel without the display block.

### By the display block

*derived from a variant that this camera does not use, not tried*

| Step | |
|---|---|
| 1 | 0xD05002EC = the byte |
| 2 | 0xD05002C0: bits 7:4 = 8 for a command or 0xA for data, bit 0 = 1, other bits unchanged |
| 3 | wait until bit 0 of 0xD05002C0 is 0 again (*guess; for whole pictures that bit does not show the end*) |

Reading: the same with bits 7:4 = 0xB, then a short wait, then 0xD05002F0. The display block has no RD pin here, so do not expect anything. Afterwards bits 7:4 have to be 0xD again for pictures.

## Start sequence

All numbers are hexadecimal, waits are in ms. *derived; it is the same in the RAM of the running camera*

| No. | Command | Parameters | Wait after it | |
|---|---|---|---|---|
| 1 | FD | 06 08 | | opens the settings of the manufacturer (*guess*) |
| 2 | 61 | 07 04 | | |
| 3 | 62 | 00 44 40 | | |
| 4 | 65 | 08 10 21 | | |
| 5 | 66 | 08 10 21 | | |
| 6 | 67 | 21 40 | | |
| 7 | 68 | 9F 30 2A 21 | | |
| 8 | B1 | 0F 02 04 | | |
| 9 | B4 | 01 | | |
| 10 | B5 | 02 02 0A 14 | | |
| 11 | B6 | 44 00 9F 00 02 | | |
| 12 | E6 | 00 FF | | |
| 13 | E7 | 01 04 03 03 00 12 | | |
| 14 | E8 | 00 70 00 | | |
| 15 | EC | 52 | | |
| 16 | DF | 11 | | |
| 17 | E0 | 04 05 0C 0F 0E 10 0C 16 | | E0 ... E5: brightness curves (*guess*) |
| 18 | E3 | 16 13 10 0D 0E 09 04 05 | | |
| 19 | E1 | 37 79 | | |
| 20 | E4 | 7F 37 | | |
| 21 | E2 | 26 1F 23 36 38 3F | | |
| 22 | E5 | 3F 3A 36 20 27 26 | | |
| 23 | F6 | 01 30 | | |
| 24 | F1 | 01 01 20 | | |
| 25 | FD | FA FC | | closes them again (*guess*) |
| 26 | 3A | 55 | | 16 bits per pixel |
| 27 | 35 | 00 | | TE output on, only at the start of the vertical pause |
| 28 | 36 | 00 | | order of columns, rows and colours: normal |
| 29 | 11 | | 200 (0xC8) | end of sleep |
| 30 | 29 | | 10 (0x0A) | picture on |
| 31 | 2C | | | write picture memory. Stays in force for ever |

- The meanings of 3A, 35, 36, 11, 29 and 2C are standard for this kind of controller; the others are not documented here.
- The waits are counted with a timer: 376 steps of 375 kHz each, so 1.003 ms. *derived: the same function converts the counter correctly for five different processor clocks*
- There is no wait before the first command. Until the program gets here the boot ROM and the start of the program have already taken
  some time; if the panel stays dark after switching on but works after a restart, wait up to 120 ms first (*guess*).
- No window (commands 2A, 2B) is ever set; the full 240 × 320 are the value after a reset. *derived*
- 2C is sent only once. After 76 800 pixels the panel begins again at its first point by itself, so nothing has to be sent between two pictures. If a transfer is broken off, all
  following pictures are shifted until 2C is sent again. *derived*

A time base for the waits: 0xC0020068 = 0, then 0xC0020060 = 0x2061. After that 0xC0020070 counts upwards, 16 bits, one step every 256 SYSCLK (562.5 kHz at 144 MHz). *derived, registers measured*

The watchdog may already run (the header for the boot ROM can switch it on). It is fed with 0xD000002C = 0xA005; do that before and after the wait of 200 ms. *derived*

## Display block

Base 0xD0500000.

| Register | | |
|---|---|---|
| 0xD05001E0 | address of the picture in RAM. 64 byte steps are used, at least 16 seem to be needed | *measured* |
| 0xD05001FC | source: see below. 0 = off | *measured* |
| 0xD0500188 | interrupt enable. Bit 19 = picture is over | *derived* |
| 0xD050018C | interrupt flags, same bits, w1c | *derived* |
| 0xD05002C0 | output: see below. 0 = off | *measured* |
| 0xD05002C4 | lines - 1 = 0xEF | *measured* |
| 0xD05002D4 | dots per line - 1 = 0x13F | *measured* |
| 0xD05002C8, 0xD05002D8 | 2; meaning for this bus unknown | *measured* |
| 0xD05002CC, 0xD05002DC | 1; meaning for this bus unknown | *measured* |
| 0xD05002E4 | 0 | *measured* |
| 0xD05002E8 | status, reads 0x01 or 0x41, not needed | *measured* |
| 0xD05002EC, 0xD05002F0 | single byte out and in, see above | *derived* |
| 0xD05003C8 | bits 21, 11, 10 = 0; leave the others alone. Reads 1 | *measured* |

The output counts 320 × 240 dots although the panel has 240 × 320. That does not matter: over this bus the picture is one stream of 76 800 pixels in the order of the RAM. *derived*

**0xD05001FC**, value 0x01000080:

| Bit | | |
|---|---|---|
| 7 | on | *derived* |
| 24 | plain picture in RAM | *derived* |
| 21:20, 10, 8 | format of the pixels; all 0 = RGB565, red in bits 15:11. The other combinations are YUV and similar | *RGB565 measured* |
| 18:16 | size: 0 = 320 × 240, others are larger | *derived* |
| 4 | 0 | *derived* |

**0xD05002C0**, value 0x000020D4, with the start bit 0x000020D5:

| Bit | | |
|---|---|---|
| 0 | write 1 = send one picture. **Goes back to 0 at once and not at the end:** only flag 19 of 0xD050018C shows the end | *measured* |
| 3:1 | bits 2:0 of the clock code c = 2 | *measured* |
| 21, 20 | bits 3 and 4 of c, both 0 | *derived* |
| 7:4 | 0xD = pictures; 8, 0xA, 0xB = single bytes; 0, 1 = panels without a memory of their own | *derived* |
| 13 | 1 = 8 data lines, 0 = 16 | *derived* |
| 9:8, 12, 14, 15, 16, 17, 31 | only for other panels, 0 | *derived* |

**Duration of one picture: (c + 1) × 5.345 ms.** *Measured until flag 19 comes:*

| Clock code c | 1 | 2 (used) | 3 |
|---|---|---|---|
| One picture | 10.69 ms | 16.04 ms | 21.4 ms |

That is 9.6 MB/s with c = 2, so one byte takes 15 cycles of 144 MHz, 5 × (c + 1).

### Set-up

After the start sequence, in this order. *derived, final values measured*

| Register | Value |
|---|---|
| 0xD05002C0 | 0x00002004 (8 lines, clock code; still no mode, no start) |
| 0xD05002E4 | 0 |
| 0xD05002D8, 0xD05002C8 | 2, 2 |
| 0xD05002D4, 0xD05002C4 | 0x13F, 0xEF |
| 0xD05002DC, 0xD05002CC | 1, 1 |
| 0xD05003C8 | bits 11:10 = 0 |
| 0xD05002C0 | 0x000020D4 |
| 0xD05001FC | 0x01000080 |
| 0xD050018C | 0x00080000 |
| 0xD0500188 | 0x00080000 |

### One picture

| Step | |
|---|---|
| 1 | the picture before has to be over (flag 19) |
| 2 | 0xD05001E0 = address |
| 3 | set bit 0 of 0xD05002C0 |
| 4 | end: interrupt 0x3B. Read 0xD0500188 and 0xD050018C, write the flags back to 0xD050018C, bit 19 = over. Without interrupts: wait for bit 19 of 0xD050018C |

- **Picture by picture, never continuous.** Without a start nothing is sent and the panel keeps the last picture. *derived*
- Do not change the address or the picture until it is over. *derived*
- The picture has to be in the RAM and not only in the cache, see the note at the end of [Rotator](#rotator).
- Duration: 16 ms, see above. So the screen can show at most 60 pictures per second, and 48 if every one waits for the pulse of the panel.

## Tearing

The panel shows its memory 48.03 times a second (*measured: 100 pulses in 2 082 187 µs*), row by row, which is from left to right in the picture. At the start of each pause it gives a pulse on its TE output
(command 0x35). The original starts every transfer at that pulse. *derived* The pulse is 1.98 ms long, then there are 18.85 ms until the next one. *measured*

The pulses really arrive: the original stops using them for ever if no buffer becomes free in 100 attempts, and on the running camera it still uses them. *measured*

TE is connected to external interrupt 0, which has interrupt number 0x26. Register 0xD0100020, reads 0x09:

| Bits | |
|---|---|
| 0, 1, 2 | enable external interrupt 0, 1, 2. Without this bit the flag does not come either (*measured*) |
| 3, 4, 5 | edge of external interrupt 0, 1, 2. 1 = beginning of the pulse, used here; 0 = its end, 1.98 ms later (*measured*) |
| 6, 7, 8 | it has happened, w1c |

*derived.* Writing back a 1 that was read in bits 8:6 clears that flag; write 0 there to keep it.

Set-up: write 1 to bits 8:6, clear bits 5:0, unmask interrupt 0x26, set bit 3, clear the flag with bit 6, set bit 0. In the interrupt: clear the flag with bit 6, then start the transfer
if a finished picture is waiting and none is being sent. *derived*

- The pin is unknown. It needs no preparation: the original never configures one for it, so the state after the reset is right. *derived*
- Have a way out: if no pulse comes for 50 ms, send without waiting.

## Rotator

Base 0xC0240000. *derived; all values measured unless marked*

| Offset | | Value |
|---|---|---|
| +0x00 | address of the source | |
| +0x04 | address of the target | |
| +0x08 | width of the source, 12 bits | 0x140 |
| +0x0C | height of the source, 12 bits | 0xF0 |
| +0x10 | control, see below | 0x00012A00 |
| +0x14 | write 1 = start. Bit 0 reads 1 while it works | |
| +0x18 | write 1 = clear the interrupt flag. Reads 0x600E | |
| +0x1C | 1 = interrupt on (*guess*) | 1 |
| +0x20 | address of the source once more | same as +0x00 |
| +0x24 | write 1 = stop and reset, bit 0 reads 0 when done. Not used by the original | |
| +0x28 | never written, reads 3 | |

Bits of +0x10:

| Bits | |
|---|---|
| 2:0 | direction, codes 0 to 6. **0 = a quarter turn clockwise, the one that is needed here** (*measured*). The others are unknown |
| 13:12 and 5:4 | format: 13:12 = 2, 5:4 = 0 is RGB565 (*measured*). 13:12 = 1 with 5:4 = 0 ... 3 and 13:12 = 0 are other formats, probably YUV (*guess*) |
| 9 | 1, set first |
| 11 | 1, set directly before the start |
| 16 | 1 |

Order for one picture:

| Step | |
|---|---|
| 1 | +0x10 = 0, then 0x200 |
| 2 | +0x18 = 1, +0x1C = 1, unmask interrupt 0x40 if it is used |
| 3 | +0x10: set bit 16 |
| 4 | +0x08 = 320, +0x0C = 240 |
| 5 | +0x00 and +0x20 = source, +0x04 = target |
| 6 | +0x10: format, direction, then bit 11; it is now 0x00012A00 |
| 7 | +0x14 = 1 |
| 8 | end: interrupt 0x40, write +0x18 = 1. Without interrupts: wait until bit 0 of +0x14 is 0 |

**Direction.** Point (x, y) of the upright 320 × 240 picture, y downwards, goes to column 239 - y, row x of the target, which is 240 wide and 320 high: half word
number `x * 240 + 239 - y`. *measured: a source and a target of the running camera were compared point by point in four directions; with this one only two icons that were just moving differ*

- Source and target are two different buffers. They start at multiples of 64 (*measured*), at least 16 seem to be needed (*derived*). The target needs exactly 153 600 bytes (*measured*).
- Largest size by the width of the fields: 4095 × 4095 (*guess*).
- Duration: 2.665 ms for a picture of 320 × 240. *measured*
- Cache: the original runs it in write-through mode, so nothing has to be written back before the rotator or the display block
  reads. Before the processor reads what the rotator has written, those lines have to be invalidated. *derived*
- The original draws into one buffer while another one is turned and a third one is sent; it has four of 153 600 bytes. *measured*

An idea to do without the rotator: command 0x36 of the panel can exchange rows and columns. With the parameter 0x60 (or 0xA0 for the other direction) and the window
2A: 00 00 01 3F, 2B: 00 00 00 EF the panel should take an upright 320 × 240 picture directly. Tearing would then run across the picture. *guess, usual for this kind of controller, not tried*

## Light, lamp, off and on

| | Pin | Register |
|---|---|---|
| light of the screen | 0x25 | 0xC0000044 bit 5 |
| lamp of the projector | 0x26 | 0xC0000044 bit 6 |

Both: direction 1 (0xC0000048), attribute 1 (0xC000004C), 0 at the start. Bits 4 and 7 of the same registers are the image sensor and the LED, so change single bits. *measured* Both may be on at the
same time. *derived* The lamp cannot be dimmed (*measured*); the original only switches the light on and off, too.

| When | What the original does | |
|---|---|---|
| start | light on 100 ms after the first picture was handed over | *derived* |
| screen off after a while without keys | only pin 0x25 = 0. Panel and transfers go on | *derived* |
| screen on | only pin 0x25 = 1 | *derived* |
| camera off | light 0, lamp 0, then the supply is switched off | *derived* |

**The original never sends the panel to sleep**; after the start sequence it gets no command at all. *derived* The standard commands are 28 (picture off), 10 (sleep), and back
11, wait 120 ms, 29, then 2C. They can only be sent while no picture is being sent. `lcd_sleep()` in our driver does it. How much current it saves is not measured.

## Interrupts

| Number | | Mask bit |
|---|---|---|
| 0x26 | TE, external interrupt 0 | 0xD0100030 bit 26 |
| 0x3B | display block, picture is over | 0xD0100030 bit 5 |
| 0x40 | rotator is ready | 0xD0100030 bit 0 |

A mask bit of 1 = off. 0xD0100030 holds the numbers 33 to 64 as bit 64 - n, 0xD0100054 the numbers 1 to 32 as bit 32 - n. 0xD0100028 reads the number
of a waiting interrupt, 0 = none; read it again after each one until it is 0. Bit 0 of 0xD0100038 = 1 switches all of them off. *derived, the three mask bits measured as 0*

## DMA

None. The display block and the rotator read and write the RAM themselves; no channel of the DMA block 0xD0300000 takes part. *derived: all users of the channels were checked*

The original also writes priorities for the RAM once at the start: 0xD0200080 + 4 × i. Probably not needed (*guess*). Low byte of the address and value:
80: 8F, 84: 0F, 88: 8F, 8C: 01, 90: 0F, A0: 03, A4: 01, A8: 8F, AC: 01, BC to CC: 8F each, DC: 8F, E0 to E8: BF each, EC: 01. *measured*

## Check list

Read from the running camera. Home page and photo mode are the same if there is only one value. *measured*

| Register | Home page | Photo mode | |
|---|---|---|---|
| 0xD0000010 | 0x00007FFF | | clock gates |
| 0xD0000014 | 0x0000EFFF | | clock gates |
| 0xD0000074 | 0x000000C0 | | clock of the output |
| 0xD00000E0 | 0x0000193E | | |
| 0xD000000C | 0x00002900 | | bit 12 = 0 |
| 0xD000005C | 0x0000971D | | bit 8 = 1 |
| 0xC0000004 | 0x0000002C | | still the last byte of the start sequence |
| 0xC0000008 | 0x000000FF | | D0 ... D7 outputs |
| 0xC000000C | 0x000000FF | | |
| 0xC0000024 | 0x0000003D | | RS still 0 = the last byte was a command |
| 0xC0000028 | 0x0000000F | | |
| 0xC000002C | 0x0000000F | | |
| 0xC0000044 | 0x000000B0 | | light on, lamp off |
| 0xC0000048 | 0x000000F1 | | bit 0 is pin 0x20, output 0 |
| 0xC000004C | 0x000000F1 | | |
| 0xC0000064 | 0x00002401 | | bit 9 = pin 0x39 = 0 |
| 0xC0000068 | 0x00000200 | | pin 0x39 is an output |
| 0xC0000108 | 0x01000200 | | bits 27 and 13 = 0 |
| 0xD0100020 | 0x00000009 | | TE on |
| 0xD0100030 | 0xDAECE650 | | bits 26, 5, 0 = 0 |
| 0xD0500188 | 0x00080000 | | |
| 0xD05001E0 | 0x0019D7C0 | 0x0012CFC0 | the buffer that is shown; changes |
| 0xD05001FC | 0x01000080 | | |
| 0xD05002C0 | 0x000020D4 | | no transfer at this moment |
| 0xD05002C4 | 0x000000EF | | |
| 0xD05002C8 | 0x00000002 | | |
| 0xD05002CC | 0x00000001 | | |
| 0xD05002D0 | 0x01240000 | | never written |
| 0xD05002D4 | 0x0000013F | | |
| 0xD05002D8 | 0x00000002 | | |
| 0xD05002DC | 0x00000001 | | |
| 0xD05002E0 | 0x06900000 | | never written |
| 0xD05002E4 | 0x00000000 | | |
| 0xD05002E8 | 0x00000001 | | 0x41 seen in video mode |
| 0xD05003C8 | 0x00000001 | | |
| 0xC0240000 | 0x00177FC0 | | source; changes |
| 0xC0240004 | 0x0012CFC0 | | target = the next 0xD05001E0; changes |
| 0xC0240008 | 0x00000140 | | |
| 0xC024000C | 0x000000F0 | | |
| 0xC0240010 | 0x00012A00 | | |
| 0xC0240018 | 0x0000600E | | |
| 0xC024001C | 0x00000001 | | |
| 0xC0240028 | 0x00000003 | | |

## To be measured on the camera

| Question | How |
|---|---|
| Which pin is TE? | sample all port inputs quickly and look for a pulse of 48 per second |
| Which clock gates and regulators are needed | clear one bit after the other while pictures are being sent |
| Do the pins follow the port again when 0xD05002C0 is 0? | set it to 0, write to 0xC0000004, read 0xC0000000 |
| Does sending single bytes with the display block work? | send 28 and 29, the picture has to go and come back |
| Do sleep commands save current? Does the panel wake up again? | 28, 10 and back |
| What are the pins 0x10, 0x20 and 0x39 connected to? | 0x10: make it an input with a pull resistor up, then down, and read it. 0x20 and 0x39: only look at the board, do not switch them |
| Does command 0x36 with 0x60 make the rotator unnecessary? | see the end of [Rotator](#rotator) |
