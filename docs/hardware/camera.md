# Camera: sensor, clock, buses

From a sensor that is switched off to a stream of dots inside the chip. What the chip makes of these dots until a picture is in RAM is in [camera-isp.md](camera-isp.md).

[The parts](#the-parts) · [Shortest way](#shortest-way-to-a-picture) · [Supply, clocks, pins](#supply-clocks-pins) · [Serial bus](#serial-bus-to-the-sensor) · [Starting the sensor](#starting-the-sensor) ·
[Frame timing](#frame-timing) · [Exposure and gain](#exposure-and-gain) · [MIPI receiver](#mipi-receiver) · [Start and stop](#start-and-stop) · [Sizes](#sizes) · [Check list](#check-list) · [To be measured](#to-be-measured-on-the-camera)

## The parts

| Part | | |
|---|---|---|
| Sensor | 1280 × 720 dots under a colour filter, 10 bits per dot. SOI (Silicon Optronics) JX-H63P | *identification 0x0848 and size measured; the type is derived from the identification and the set of registers* |
| Picture data | MIPI CSI-2, **one** data lane, RAW10, 432 Mbit/s. No parallel data lines and no separate sync signals, so there is no sync polarity | *type of the data measured (it is shown by the receiver), rate derived* |
| Control | I²C 0, device address 0x40 (first byte 0x80 for writing, 0x81 for reading), register numbers and values of 8 bits | *derived* |
| Clock | 24 MHz, comes from the chip on pin 0x3C | *all registers measured, frequency derived* |
| MIPI receiver | 0xD0F00000. A second one of the same kind at 0xD1000000 is not used | *measured* |
| Image sensor unit | front end 0xD0800600 and colour processor 0xD0800000: window, colours, reducing, statistics | [camera-isp.md](camera-isp.md) |
| Scaler 1 | 0xD1400000: changes the size and writes the picture into the RAM | [camera-isp.md](camera-isp.md#scaler) |
| Scaler 0 | 0xD1300000: the same unit, used for jobs from RAM to RAM | |

Way of a picture: sensor → MIPI receiver → front end → colour processor → scaler 1 → RAM. Everything before the RAM happens while the dots arrive; no unit stores a whole picture.

Order of the colours: the image sensor unit is set to code 2 for this sensor. Which corner this is has not been seen yet, see [camera-isp.md](camera-isp.md#to-be-measured-on-the-camera).

## Shortest way to a picture

Goal: 320 × 240 dots, RGB565, in RAM. This is the way that the original uses all the time; only the units that make the picture nicer are left out.

| Step | |
|---|---|
| 1 | Clock gates: 0xD0000010 bit 14 = 1, 0xD00000E0 bit 11 = 1, 0xD000001C bit 3 = 1 |
| 2 | [Sensor clock](#sensor-clock) 24 MHz on pin 0x3C |
| 3 | 0xD0000008 = 0x19 |
| 4 | Image sensor unit: reset pulses, then the values of the [smallest set](camera-isp.md#smallest-set). It stays stopped |
| 5 | [MIPI receiver](#mipi-receiver) on. It has to wait for the sensor, not the other way round |
| 6 | [I²C](#serial-bus-to-the-sensor) on, wait 20 ms, [start the sensor](#starting-the-sensor) |
| 7 | [Exposure and gain](#exposure-and-gain): for a room 375 lines and gain 4 (register value 0x20) |
| 8 | Image sensor unit: run |
| 9 | [Scaler 1](camera-isp.md#from-the-camera-to-ram) with two buffers of 153 600 bytes |
| 10 | Bit 5 of 0xD1400084 = 1: the picture in buffer A is complete. Forget its cache range, then read it |

The first pictures after the start can be wrong or dark; leave out 3 of them (*guess*).

**Where does it stop?** Look from the front to the back:

| Look at | Good | If not |
|---|---|---|
| I²C: read registers 0x0A and 0x0B of the sensor | 0x08, 0x48 | clock of the sensor, pins, address |
| 0xD0F00024 | 0x2B = data packets of the type RAW10 have arrived | sensor sleeps (its register 0x12), settle time, order of steps 5 and 6 |
| 0xD08002A4 | changes all the time (a counter) | 0xD0000008, front end, "run" |
| 0xD0800164 bit 4 | becomes 1 again and again, 25 times per second, after writing 1 to it | window larger than the picture that arrives |
| 0xD1400084 bit 1 or 5 | becomes 1 | scaler: source, bit 7 of 0xD0800228, bit 24 of 0xD0500240 |

*Rows 1 to 3 measured on the running camera, rows 4 and 5 derived; what a wrong value means is a guess.*

## Supply, clocks, pins

### Supply

- No switch for the supply of the sensor, no reset line and no power down line was found. No pin is switched when the camera picture is started or stopped. *derived: every pin that is ever driven was checked*
- Two pins are set to output 0 at the start of the chip and are never touched again: 0x20 (IOC0) and 0x39 (IOD9). They could be lines to the sensor or to something else. **Set both to 0 as well**, before the sensor clock is switched on. *guess*
- **Pin 0x24 has to be 1** (it chooses between two sensors, this camera has only the one for 1), and directly afterwards bits 3:0 of 0xD0000050 = 0xA with bit 4 of the always-on register 0x03 = 0. Once before the sensor is used for the first time, then never touched again. The driver has a function for it (power_analog_on). *derived, both values measured on the running camera*
- The sensor may get its voltage from a regulator of the chip. So set the fields of 0xD0000020, 0xD0000050 and 0xD0000064 that are listed in [display.md](display.md#clocks-and-supplies), too. *guess*

### Clock gates

| Register | Bits | On | |
|---|---|---|---|
| 0xD0000010 | 14 | 1 | gate of the image sensor unit |
| 0xD00000E0 | 11 | 1 | second gate of it. Switch both together |
| 0xD000001C | 3 | 1 | needed together with 0xD0000008 |
| 0xD0000008 | 4 | 1 | clock of the image sensor unit |
| | 3:2 | 2 | where the dots come from: 2 = MIPI receiver 0. 1 and 0 = parallel inputs; 3 = probably MIPI receiver 1 (*guess*) |
| | 1 | 0 | 0 = raw dots, 1 = the sensor sends finished colours |
| | 0 | 1 | always 1 |

Off: clear bit 4 of 0xD0000008 first, then the two gates. *derived; values on the running camera measured: 0xD0000008 = 0x19, while the camera shows its USB page 0*

Gates for the MIPI receiver, the scalers and I²C are not known. The original has nearly all gates open (0xD0000010 = 0x7FFF, 0xD0000014 = 0xEFFF, 0xD00000E0 = 0x193E). *measured*

### Sensor clock

| Register | Bits | 24 MHz | |
|---|---|---|---|
| 0xD0000058 | 1 | 1 | fixed 48 MHz source on (*guess*) |
| 0xD000000C | 11 | 1 | 1 = from the 48 MHz source, 0 = from the divider in 0xD0000078 |
| | 13 | 1 | 1 = divided by 2, 0 = not divided (48 MHz) |
| | 14 | 0 | replaces bit 13 if the second clock output is used (bits 27:24 of 0xC000010C) |
| | 8 | 1 | output on |
| 0xD0500244 | 11 | 1 | 1 together with the 48 MHz source, 0 together with the divider |
| | 14 | 1 | 1 while the clock is on (meaning unknown) |
| 0xC000010C | 23:20 | 4 | pin: bit 22 = 0x3C |
| 0xC0000070 | 12 | 1 | stronger output for this pin |

*derived; all values measured, frequency derived from the picture rate, see [Frame timing](#frame-timing)*

- Change only these bits, other bits of the same registers belong to other units.
- Off: 0xD000000C bit 8 = 0, 0xD0500244 bit 14 = 0. *derived*
- The settings of the sensor below are made for 24 MHz. Other frequencies are possible (see [system.md](system.md#system-block-0xd0000000), +0x78) but not needed.

### Pins

| Pin | | |
|---|---|---|
| 0x3C (IOD12) | clock for the sensor. Direction and attribute do not matter, the unit takes the pin | *measured* |
| 0x14 (IOB4) | I²C clock: direction 0, attribute 0, output value 1 (= input with pull-up), stronger output (0xC0000030 bit 4) | *measured* |
| 0x15 (IOB5) | I²C data: the same, 0xC0000030 bit 5 | *measured* |
| | 0xC0000108 bits 26:25 = 0 connects both pins with I²C 0 | *measured* |

The two MIPI pairs have pins of their own without any setting.

## Serial bus to the sensor

A hardware block does the work. I²C 0 = 0xC00B0000, interrupt 0x28. I²C 1 = 0xC00C0000, interrupt 0x0E, is not used. *derived*

| Offset | |
|---|---|
| +0x00 | control. Bits 3:0 = upper 4 bits of the divider N. Bit 4 = a byte is over: reads 1; writing 1 clears it and lets the bus go on. Bit 5 = interrupt on. Bit 6 = the interrupt, w1c, see [below](#what-the-unit-really-does). Bit 7 = 1: received bytes are acknowledged |
| +0x04 | state. 0xD0 = we send, 0x90 = we receive. Bit 5: writing 1 = start, writing 0 = stop; reads 1 while the bus is busy. Bit 0 reads 1 = the byte was not acknowledged |
| +0x08 | own address as a slave, not needed |
| +0x0C | data byte |
| +0x10 | 0x10, probably an input filter |
| +0x14 | lower 8 bits of the divider N |
| +0x18 | bit 0 = unit on. Bit 7 = list mode. Bits 5:4 = size of register number and value in list mode: 0 = 8 + 8 bits, 2 = 16 + 8, 3 = 16 + 16 |
| +0x20 | list mode: first byte (address) |
| +0x24 | list mode: write register number, value, register number, value ... one after the other, up to 8 pairs |
| +0x28 | list mode: 1 |

Speed = SYSCLK / (2 × (N + 1)). 100 kHz: N = 719 = 0x2CF, so +0x14 = 0xCF and bits 3:0 of +0x00 = 2. *derived.* The sensor should also work with 400 kHz (N = 179 = 0xB3). *guess*

| Job | Steps |
|---|---|
| Open | pins as above; +0x18 = 1, +0x00 = 0, +0x10 = 0x10 |
| Close | bit 0 of +0x18 = 0 |
| **Write one register** | 1. wait until bit 5 of +0x04 is 0 · 2. +0x14 = 0xCF, +0x00 = 0x02, +0x04 = 0xD0 · 3. +0x0C = 0x80, set bit 5 of +0x04 · 4. wait until bit 4 of +0x00 is 1, then bit 0 of +0x04 has to be 0 · 5. +0x0C = register number, +0x00 = 0x12, wait and check as in 4 · 6. the same with the value · 7. stop: +0x04 = 0xD0, wait until bit 5 of it is 0 |
| **Read one register** | the write job with the register number only, including the stop. Then: +0x00 = 0x82, +0x04 = 0x90, +0x0C = 0x81, set bit 5 of +0x04, wait and check; +0x00 = 0x12 (last byte: no acknowledge), wait until bit 4 is 1, read +0x0C; stop with +0x04 = 0x90, wait until bit 5 is 0. If more bytes follow, write 0x92 instead of 0x12 for all but the last one |
| **Write a list** | **reset of the unit** (0xD0000018 bits 6:5 = 1, then 0), +0x10 = 0x10, +0x18 = 0x81, then +0x14 = 0xCF, +0x00 = 0xD2 (old flags away), +0x00 = 0x82, +0x04 = 0xD0, +0x20 = 0x80, +0x28 = 1; put up to 8 pairs into +0x24; set bit 5 of +0x04. Over: bit 5 of +0x04 is 0 **twice, 10 µs apart**, because it is 0 for 5 µs after every pair. Then bit 0 of +0x04 = 1: the last pair was refused three times. Back to single jobs: +0x18 = 1; before that they do not work |

- Time limit for every wait: 3 ms. The acknowledge can come a moment later than bit 4: look at bit 0 again for up to 3 ms before it counts as an error. *derived*
- The original sends the table and the exposure as lists with interrupt, and uses single jobs without interrupt for reading. Single jobs are enough for everything: the whole table takes about 35 ms with 100 kHz. *derived*
- The bus hangs (10 errors one after the other): close, make both pins outputs (attribute 1, direction 1), both 1, both 0, 40 µs, both 1, 40 µs, both 0; 0xD0000018 bits 6:5 = 1 and then 0 (reset of the I²C blocks); back to inputs with pull-up; open. *derived; the way back to inputs is a guess, the original does not show it*

### What the unit really does

*Measured on the camera with 100 kHz, sensor asleep and running.*

- **Single jobs:** with bit 5 of +0x00 = 1, bit 6 goes to 1 together with bit 4 and the unit asks for interrupt 0x28. Bit 5 = 0 takes bit 6 and the interrupt away again; bit 4 stays until it is cleared. 20 reads with pauses of 0 to 19 ms: none was refused.
- **Every list needs a reset of the unit in front of it.** Without it only the first list after a reset is right. The following ones get out of step: refused transfers, lost pairs, wrong values, or the list never ends. With the reset 108 lists of 1 to 8 pairs, one after the other, arrived without a fault. Going back to single jobs or reading a register in between does not help.
- **Lists:** every pair is a transfer of its own: start, address, register number, value, stop. 295 µs per pair, 5 µs of them with bit 5 of +0x04 = 0. Bit 4 is 1 only for 1 to 2 µs after each byte, nobody has to clear it.
- **A refused address in a list** is repeated by the unit, up to three transfers for a pair, 116 µs each. Then it goes on with the next pair, and the unit is out of step. The sensor itself never refused a single job: all 107 registers of its table one after the other, with an address at once after each of them.
- **Interrupt of a list:** with bit 5 of +0x00 = 1, bit 6 goes to 1 at the first refusal already, not only at the end, and from then on the unit asks for the interrupt **whatever bit 5 says**, until bit 6 is cleared. With bit 5 = 0 bit 6 stays 0. Looking at bit 5 of +0x04 is simpler than the interrupt: 7 pairs take 2.1 ms.
- Clearing bit 6 in list mode also clears bit 0 of +0x04. If that bit is still 1 from an earlier job, bit 6 goes to 1 as soon as list mode and bit 5 are on.

## Starting the sensor

After a reset the sensor does not send usable pictures: the times for its analog parts, for the MIPI lane and for a line have to be written first.

| Step | |
|---|---|
| 1 | clock of the sensor on, bus open, wait 20 ms |
| 2 | 0x12 = 0x80: reset, all registers get the values of the [table below](#values-after-a-reset). Wait some ms (20 were tried) |
| 3 | 0x12 = 0x40: sleep while the settings change |
| 4 | 0x48 = 0x85, 0x48 = 0x05: bit 7 as a pulse. **Without this pulse no regular pictures arrive** |
| 5 | the values of the next table, in any order, no waits |
| 6 | exposure and gain: 0x01, 0x02, 0x00 |
| 7 | 0x12 = 0x04: run |

*All measured. The pulse also works at the end of step 5.* The list is for one mode: 1280 × 720, 10 bits, one lane, 25 pictures per second. The original has no other mode.

### The values

These are the registers whose values have to be different from those after a reset, sorted by their numbers: 74 values, written one after the other from the first register on. To find out what each of them does, it was left out once and the
pictures were compared, in a room with artificial light, with a long exposure and a high gain and with a short one and no gain. "Nothing visible" does not mean that a value is useless: it can matter in bright sun or when the sensor is hot.
So send all of them; they cost about 25 ms once. *Effects measured; what the registers are for is a guess*

| From register | Values | Without them |
|---|---|---|
| 0x0C | 00 A0 | nothing visible |
| 0x0F | 84 24 | clock multiplier: 0x10 = factor, 24 MHz × 36 ÷ 2 = 432 MHz. Without 0x10 a picture takes 31.5 ms instead of 40; without 0x0F it is darker and the colours are wrong |
| 0x1B | 4F | nothing visible |
| 0x1E | 04 10 80 04 EE 02 | 0x1E: pins of the parallel output off (*guess*). 0x1F: see [Exposure and gain](#exposure-and-gain). From 0x20 on: length of a line and number of lines, see [Frame timing](#frame-timing). **No pictures without 0x22** |
| 0x27 | 36 | first column of the picture on the sensor |
| 0x2A | 2B | timing inside of a line. 6 % darker |
| 0x2F | 60 | timing inside of a line. Nothing visible |
| 0x31 | 07 14 12 1C 1C | times for reading the dots. Without 0x32 upright stripes, 2.5 to 5 times as strong as usual, without 0x35 up to twice as strong |
| 0x3A | AC 18 5D 80 6E | the same. **Without 0x3D or 0x3E the picture is black** |
| 0x45 | 01 08 46 | 0x47 belongs to the timing of a line. Nothing visible |
| 0x49 | 04 01 | black level (*guess*). Without 0x49 dark pictures are 10 to 35 % too bright |
| 0x56 | 12 60 18 20 | 0x56: 16 % darker and 1.5 times the stripes. 0x57, 0x58: a little noise. **Without 0x59 the picture is destroyed** |
| 0x5B | A0 6C 44 81 | 0x5D: a little noise |
| 0x64 | D2 12 43 79 00 78 28 20 50 | **0x64: black.** 0x66, 0x67: a little. **0x69: 2.5 times the noise and 3 times the stripes.** 0x6B, 0x6C belong to the MIPI output |
| 0x6E | 2C | MIPI output. **No pictures** |
| 0x70 | 8C 6D 6A 46 02 | times of the signals on the MIPI lane. **No pictures without 0x74** |
| 0x78 | 8E | MIPI output. Nothing visible |
| 0x7A | 66 | nothing visible |
| 0x7F | 56 | nothing visible |
| 0x85 | 14 40 | **0x85: black** |
| 0x89 | 01 00 | **0x8A: strong stripes and wrong colours** |
| 0x8D | 41 | nothing visible |
| 0x8F | 90 | black level (*guess*): dark pictures 4 times as bright, stripes |
| 0x93 | 00 C0 | 0x94: dark pictures 10 to 14 % too bright |
| 0x9C | E1 | **nearly black** |
| 0xA3 | 40 87 03 00 80 | 0xA4: dark pictures 20 to 40 % too dark and twice the stripes. 0xA6: 1.4 to 2.2 times the stripes |
| 0xA9 | 48 | a little noise |
| 0xB1 | 00 | nothing visible |
| 0xB5 | 0C | nothing visible |
| 0xB7 | 4A | nothing visible |
| 0xBC | 11 | nothing visible |

### Values after a reset

*Measured. 0x0A and 0x0B are the identification.*

| | +0 ... +F |
|---|---|
| 0x00 | 00 1F 00 FF FF 1F 1F 40 00 01 08 48 40 50 11 04 |
| 0x10 | 28 80 00 81 80 44 C0 40 99 20 80 49 02 00 10 00 |
| 0x20 | 6E 03 00 03 80 D0 22 6C 15 03 64 13 00 00 BA 40 |
| 0x30 | 8C 0C 40 0C 44 48 00 00 00 41 2F 30 C0 00 00 00 |
| 0x40 | 00 84 02 00 40 81 20 62 0A 10 05 00 00 00 00 00 |
| 0x50 | 02 00 00 00 00 00 72 C0 30 87 00 B0 C0 C4 83 01 |
| 0x60 | 20 10 00 0F C0 37 16 78 80 BB 1B 00 40 02 0C 00 |
| 0x70 | C9 8A C8 63 03 2B 40 06 90 00 82 57 28 00 4C 52 |
| 0x80 | 01 C0 00 28 26 03 00 80 80 00 40 01 01 C1 40 80 |
| 0x90 | 00 12 00 40 00 00 84 00 45 48 58 83 01 00 F8 00 |
| 0xA0 | 00 0F 00 00 C0 00 02 00 00 28 00 00 E4 11 10 22 |
| 0xB0 | 7B FF 80 00 00 04 82 49 00 00 00 00 17 10 10 00 |
| 0xC0 | 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A |
| 0xD0 | 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A |
| 0xE0 | 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A |
| 0xF0 | 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A |

### Other registers

| | |
|---|---|
| 0x0A, 0x0B | identification, read only: 0x08, 0x48 |
| 0x12 | bit 7 = reset, bit 6 = sleep, bit 2 = 1 in every running value. **Bit 4 = 1 turns the picture upside down, bit 5 = 1 swaps left and right**, both together turn it by 180°. The colours stay right in all four cases, the image sensor unit needs no change (*measured*) |
| 0x24, 0x25, 0x26 | size: 0x24 and bits 3:0 of 0x26 = width ÷ 2 (0x280), 0x25 and bits 7:4 of 0x26 = height (0x2D0). Right after a reset |
| 0x76, 0x77 | bytes per line on the MIPI lane: 0x640 = 1600 = 1280 × 10 ÷ 8. Right after a reset |
| 0x13 | automatic exposure and gain of the sensor. They are off after a reset (0x81) |

## Frame timing

| | Value | |
|---|---|---|
| Dots per second | 432 Mbit/s ÷ 10 = 43.2 million | *measured* |
| Line | (0x21, 0x20) = 0x480 = 1152, each 2 dots long: 2304 dots = **53.33 µs** | *measured* |
| Picture | (0x23, 0x22) = 0x2EE = **750 lines** = 40 ms = 25 pictures per second | *measured* |

Pictures per second = 43 200 000 ÷ (2 × line value × lines).

| Wanted | How | |
|---|---|---|
| 30 per second | line value 960 (0x3C0) with 750 lines. The line becomes 44.4 µs, then 10 ms are 225 lines | *measured: 33.34 ms, no errors* |
| 27 to 28 per second | line value 1024 (0x400) with 750 lines | *measured: 35.57 ms; one line has 47.4 µs* |
| 20 per second | 938 lines | *measured: 50.03 ms* |
| 15 per second | 1250 lines. Allows exposures up to 66 ms, so it is also the way to better pictures in the dark | *measured: 66.7 ms* |
| 7.5 per second | 2500 lines, exposures up to 133 ms | *measured: 133.3 ms* |

The registers 0x20 to 0x23 can be changed while the pictures run.

The number of lines must not be smaller than the height plus some lines; 750 is the smallest known value.

## Exposure and gain

| Register | |
|---|---|
| 0x01, 0x02 | exposure in lines, low and high byte |
| 0x00 | gain = 2^(bits 6:4) × (1 + bits 3:0 ÷ 16). 0x00 = 1, 0x08 = 1.5, 0x10 = 2, 0x20 = 4, 0x30 = 8, 0x35 = 10.5 |
| 0xC0 ... 0xC5 | a small list inside of the sensor: number, value, number, value, number, value |
| 0x1F | writing 0x80: the sensor takes over this list in one go |

*derived; the gain was measured for 22 values from 0x00 to 0x7F: the formula is right within 5 %*

- New values: C0=01, C1=low byte, C2=02, C3=high byte, C4=00, C5=gain, 1F=80. So exposure and gain change in the same picture and the brightness does not jump. These 7 pairs fit into one list of the I²C block.
- Used by the original: 7 to 752 lines, gain 1 to 10.9. It increases the exposure first and the gain only when the exposure cannot grow. *derived*
- More lines than a picture has (752 to 1000 of 750 were tried) do no harm: the brightness stays where it is with 750 lines, the rate does not change (*measured*). For more light make the picture longer first, see [Frame timing](#frame-timing).
- **New values are visible in the third or in the fourth picture after the list was sent**, depending on the moment inside of a picture (*measured*). So judge only every fourth picture, otherwise the control loop swings.

**Exposure, time, gain:** time = lines × 53.33 µs. The value of a dot (after subtracting black) grows in proportion to lines × gain; 746 lines × 1, 373 × 2, 187 × 4 and 93 × 8 give the same picture within 3 % (*measured*). Gain also multiplies the noise, so time comes first.

**Flicker of lamps:** lamps change their brightness 100 times per second with 50 Hz mains and 120 times with 60 Hz. Bright and dark stripes disappear if the exposure is a multiple of this time:

| | 1 × | 2 × | 3 × | 4 × |
|---|---|---|---|---|
| 50 Hz: 10 ms = 187.5 lines | 188 | 375 | 563 | 750, only with a picture of 754 lines or more |
| 60 Hz: 8.33 ms = 156.25 lines | 156 | 313 | 469 | 625 |

Shorter exposures than 1 × are only for daylight. *The original uses the 50 Hz steps, derived.* The control loop is described in [camera-isp.md](camera-isp.md#automatic-exposure-and-white-balance).

## MIPI receiver

Base 0xD0F00000, interrupt 0x30 (second receiver: 0xD1000000, interrupt 0x1B). *derived; the values were compared with the running camera*

| Offset | Value | |
|---|---|---|
| +0x00 | 1 | bit 0 = on. Bit 8 = 1 with two lanes. Bits 4, 5 and 12 = 0: options, meaning unknown |
| +0x04 | bits 1:0 = 3 | clears the receiver, written directly before it is switched on |
| +0x0C | 0x00011507 | bits 15:8 = settle time in clocks of SYSCLK: 150 ns ÷ 6.94 ns = 21. **2 to 32 are fine, 36 has errors, from 40 on nothing arrives** (*measured*). Bits 1:0 = 3, bit 2 = 1, bit 16 = 1 |
| +0x10 | 0x00010002 | bits 3:0 = 2: RAW10. Bits 11:8 = 0, bit 16 = 1 |
| +0x14 | 0x02D20500 | bits 15:0 = dots per line, bits 31:16 = lines **+ 2** |
| +0x20 | 0x80 | |
| +0x24 | reads 0x2B | type of the last packet, numbers of the CSI-2 standard: 0x2B = RAW10 |
| +0x40 | 0 | interrupts on, bits 5:0 |
| +0x80 | reads 0x20 | flags, bits 5:0, w1c. Meaning unknown; bit 5 is set on the running camera and does no harm |
| +0xC0 | | flags that call the interrupt |

| Job | Order |
|---|---|
| On | +0x00 = 0; +0x0C, +0x10, +0x14, +0x20 = 0; +0x80 = 0x3F; +0x40 = 0; then +0x0C, +0x20, +0x10, +0x14 with the values above; set bits 1:0 of +0x04; +0x00 = 0, then 1 |
| Off | +0x00 = 0; +0x80 = 0x3F; +0x40 = 0; interrupt 0x30 blocked |

No interrupt of the receiver is needed.

## Start and stop

| | Start | |
|---|---|---|
| 1 | gates, sensor clock, 0xD0000008 = 0x19 | |
| 2 | image sensor unit: reset pulses, stop, all RAM addresses 0xF8500000, interrupts off, flags cleared | [Switching on](camera-isp.md#switching-on) |
| 3 | its front end, its units, size, tables, interrupts on. Still stopped | |
| 4 | MIPI receiver on | |
| 5 | I²C open, 20 ms, table of the sensor, exposure | |
| 6 | image sensor unit: run | |
| 7 | scaler 1: set up, start, hand in buffers | [Scaler](camera-isp.md#from-the-camera-to-ram) |

| | Stop | |
|---|---|---|
| 1 | scaler 1: hand in 0xF8500000 for both buffers, wait until both are over (at most 2 pictures, time limit 200 ms), then stop it | |
| 2 | image sensor unit: interrupts off, flags cleared, reset pulses, stop | |
| 3 | 0xD0000008 bit 4 = 0, then the gates 0xD0000010 bit 14 and 0xD00000E0 bit 11 = 0 | |
| 4 | sensor clock off, MIPI receiver off, I²C closed | |

*derived*

**What VeedPack does differently:** after the check of the two number registers it resets the sensor (0x12 = 0x80), waits 20 ms, sends it to sleep (0x12 = 0x40), **only then switches the MIPI receiver on**, and sends the table while the
sensor is asleep. The last list contains exposure, gain and 0x12 = 0x04, which wakes it. So the receiver never sees a sensor that is already sending, and nothing is left over from the program before. *Measured: 24 starts in a row, each took 193 ms
until the first complete picture, none needed a second try.* If no picture is complete after 400 ms, it switches everything off and starts again, at most three times.

- The original does not send the sensor to sleep before it takes the clock away. Doing it (0x12=44) should save current. *guess*
- Starting again means the whole start with the whole table, because it is unknown what the sensor keeps without its clock. *derived*
- Another picture size does not need a stop of the sensor: it always sends 1280 × 720. Only the image sensor unit and the scaler change, see [Changing the size](camera-isp.md#changing-the-size).

## Sizes

| Use in the original | Part of the sensor | After the colour processor | Scaler 1, first output | Scaler 1, second output |
|---|---|---|---|---|
| home page and video mode | 960 × 720, middle | 960 × 720 | 320 × 240 RGB565, screen | 960 × 720, 4:2:0, in blocks of 32 lines for the JPEG unit |
| photo mode | 960 × 720, middle | 640 × 480 | 320 × 240 RGB565, screen | 640 × 480, 4:2:0, in one piece when a photo is taken |

*Sizes after the colour processor measured, the rest derived.* All larger photo sizes in the menu are blown up from 640 × 480 afterwards. The 4:3 pictures lose the left and right 160 columns of the sensor.

**Pictures with all dots of the sensor are possible.** The original does not make them. *Measured: VeedPack does, for photos, films and the webcam, 25 pictures of 1280 × 720 dots per second.*

| 1280 × 720 as | Bytes |
|---|---|
| raw, 10 bits packed | 1 152 000 |
| 4:2:0, input of the JPEG unit | 1 382 400 |
| 4:2:2, or raw in half words | 1 843 200 |

The RAM has 8 MB, and even the original has 4.4 MB free in photo mode (*measured*). The JPEG file itself needs about 0.2 to 0.5 MB more. Better than one large buffer: blocks of 32 lines (61 440 bytes each) that go directly to the JPEG unit,
as the original does it for video, see [jpeg.md](jpeg.md#encoding-in-strips). A crop of 960 × 720 without reducing gives already 2.25 times as many real dots as the photos of the original, with values that are all known from video mode.

## Check list

Read from the running camera; home page, photo mode and video mode are the same. *measured*

| Register | Value | |
|---|---|---|
| 0xD0000008 | 0x00000019 | 0 on the USB page (camera picture never started) |
| 0xD000000C | 0x00002900 | |
| 0xD0000010 | 0x00007FFF | bit 14 |
| 0xD000001C | 0x00008008 | bit 3 |
| 0xD0000058 | 0x0000A003 | bit 1 |
| 0xD00000E0 | 0x0000193E | bit 11 |
| 0xD0500240 | 0x01000000 | bit 24, belongs to [scaler 1](camera-isp.md#from-the-camera-to-ram) |
| 0xD0500244 | 0x00004800 | |
| 0xC0000030 | 0x00000030 | stronger outputs of the I²C pins |
| 0xC0000070 | 0x00001000 | stronger output of the sensor clock |
| 0xC0000108 | 0x01000200 | bits 26:25 = 0 |
| 0xC000010C | 0x00408000 | bit 22 |
| 0xD0F00000 | 0x00000001 | |
| 0xD0F00008 | 0x00000005 | value after a reset, never written |
| 0xD0F0000C | 0x00011507 | |
| 0xD0F00010 | 0x00010002 | |
| 0xD0F00014 | 0x02D20500 | |
| 0xD0F00018 | 0x00FA00FA | value after a reset, never written |
| 0xD0F00020 | 0x00000080 | |
| 0xD0F00024 | 0x0000002B | read only |
| 0xD0F00028 | 0x00000303 | read only, 0 without pictures |
| 0xD0F00034 | 0x00000001 | read only? 0 without pictures |
| 0xD0F00038 | 0x00000006 | 1 without pictures |
| 0xD0F00080 | 0x00000020 | |

The registers of the I²C block and of the scalers have not been read yet.

## To be measured on the camera

| Question | How |
|---|---|
| Is the I²C table right? | on the running original read 0xC00B0000 to 0xC00B0028; expected +0x10 = 0x10, +0x14 = 0xCF, bits 3:0 of +0x00 = 2 |
| Does a single read work? | registers 0x0A and 0x0B: 0x08, 0x48 |
| Which values are needed in bright sun and after an hour of filming? | leave out the ones with "nothing visible" together, compare |
| How does a picture with 30 per second look? | line value 960, look for stripes and noise in the dark |
| What is still in the sensor after its clock was off? | stop, start with 12=04 only |
| Current with 12=44 and with the clock off | power meter in the USB line |
| Pins 0x20 and 0x39 | follow the traces on the opened board; do not switch them |
| What do the flags in +0x80 of the receiver mean? | without the pulse of register 0x48 it reads 0x08 and 0x28 instead of 0x20, with a settle time of 36 0x26 |
