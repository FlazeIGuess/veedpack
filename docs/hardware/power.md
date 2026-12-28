# Power, keys, battery, clock

[Overview](#overview) · [Switching on](#switching-on) · [Switching off](#switching-off) · [Restart and watchdog](#restart-and-watchdog) · [USB plug and charging](#usb-plug-and-charging) ·
[Converter](#converter) · [Keys](#keys) · [Battery](#battery) · [Always-on part](#always-on-part) · [Time](#time) · [Alarm](#alarm) · [Spare bytes](#spare-bytes) ·
[Clock unit](#clock-unit-optional) · [Values fixed in the chip](#values-fixed-in-the-chip) · [Still to be measured](#still-to-be-measured)

Watchdog registers, pins and the whole system block 0xD0000000: [system.md](system.md). "The original" is the manufacturer's program.

## Overview

| Part | Supplied by | |
|---|---|---|
| Always-on part: 48 bit counter, alarm, some bytes | the battery, as long as it is not empty | *derived* |
| Everything else: processor, RAM, flash chip, screen | the main supply. On battery it is on while **POWER is pressed or bit 0 of 0xD0000064 is 1** | *derived* |
| | the USB plug very probably keeps the main supply on as well, whatever bit 0 says | *derived from the way the original switches off, see [below](#switching-off)* |
| Charger | the USB plug. It works without software, see [below](#usb-plug-and-charging) | *derived* |

- The boot ROM sets bit 0 of 0xD0000064 directly after every reset. So the camera stays on, and **only our program can switch it off**. No way to force it off by hardware was found, for example a
  long press of POWER. A program that hangs and still feeds the watchdog may run until the battery is empty.
- POWER has an input of its own: 0xD0000068 bit 0, 1 = pressed. The other five keys and the battery share line 1 of the analog converter.
- No register for charging was found.
- In 0xD0000064 change single bits only (read, change, write). The other bits belong to regulators, see the [system block](system.md#system-block-0xd0000000).

## Switching on

| Order | Step | |
|---|---|---|
| 1 | POWER is pressed (or, very probably, USB is plugged in), the main supply comes up, the boot ROM starts | *derived* |
| 2 | the ROM sets 0xD0000064 bit 0 = 1 and copies the low byte of 0xD0000068 to 0xF840001E | *derived* |
| 3 | our program runs after some tenths of a second | *guess* |
| 4 | our program finds out why it was started, and stays on or switches off again | |

**Why was the camera started?**

| Sign | Cause | |
|---|---|---|
| byte 0xF840001E, bit 0 = 1 | POWER key | *derived; the original does not use this byte, it looks at 0xD0000068 bit 0 a little later* |
| a note of our own in RAM or in the [spare bytes](#spare-bytes) | a restart that we wanted, or a crash that we noticed | |
| registers 0x40 and 0x50 of the [always-on part](#always-on-part) both have bit 1 = 1 | alarm. Read them **before** the set-up of the always-on part clears them | *guess* |
| byte 0xF840001E, bit 2 = 1, nothing else | USB or a charger was plugged in, or a watchdog restart while it was plugged in | *guess* |
| nothing | the watchdog, after a program hung | *derived* |

The original stays on only if POWER is pressed when it looks. Otherwise it switches off at once, also after a watchdog restart; with USB plugged in it then waits in the "off" state for the key.
It asks for an armed alarm too, but its own set-up has cleared that bit before. *derived*

POWER is still held when the program starts. Ignore the key until it has been released once, otherwise the start counts as a press.

## Switching off

| Step | | |
|---|---|---|
| 1 | wait until POWER is released. While it is pressed it supplies the camera, and step 7 would take it for a new press | *derived* |
| 2 | finish writing to the card and the flash chip, stop the sound, then lamp 0x26, light 0x25, pin 0x24 (image sensor) and LED 0x27 to 0 | |
| 3 | interrupts off; cache: empty the write buffer, then off ([system.md](system.md#cache)) | *derived* |
| 4 | **0xD0000064 bit 0 = 0.** On battery the supply disappears here, the camera is off | *derived* |
| 5 | The program still runs? Then USB supplies the chip. Now save current: SYSCLK to 6 MHz ([system.md](system.md#clock)), watchdog off, wait 10 ms | *derived* |
| 6 | 0xD0000010 = 0x17, 0xD0000014 = 0xC080, 0xD0000064 bits 10:8 = 0 | *derived* |
| 7 | the camera looks switched off now. Look at 0xD0000068 bit 0 every 10 ms. More than 20 times 1 in a row = the user wants to switch it on | *derived* |
| 8 | watchdog time 3, watchdog on, endless loop: the chip starts again and finds the key pressed | *derived* |

- If the cable is pulled out in step 7, the supply disappears and the camera is really off. *guess*
- The steps 5 to 8 are what the original does. Instead the program can also go on after step 4 and show a page with the state of charging. With bit 0 = 0 the camera then goes off by itself when the cable is pulled out. *guess, not tried*
- At 6 MHz 10 ms are 234 counts of a timer with SYSCLK / 256.
- If an alarm is armed, the original also sets bit 2 of register 0x50 and writes 0x15 to register 0x02 of the always-on part before step 3. *derived; unknown whether it is necessary*

## Restart and watchdog

**Restart on purpose:** interrupts off and an endless loop. Nobody feeds the watchdog any more, the chip goes through the boot ROM and loads the program from the flash chip again. This works with
time value 5. A smaller time value before the loop probably makes it faster; the original has 2 for this, in a function that is never used. *derived*

| Question | Answer | |
|---|---|---|
| Does the main supply stay on during the reset if no key is pressed? | With USB very probably yes. On battery unknown: bit 0 of 0xD0000064 may be 0 for a moment until the ROM sets it again. It was only tried while POWER is held | **open** |
| What decides afterwards whether the camera stays on? | only our program, because the ROM has set the bit again | *derived* |
| What survives? | the always-on part, and very probably the RAM where the program is not loaded to. If the main supply goes off, only the always-on part | *derived* |

- The unused restart of the original arms the [alarm](#alarm) of the always-on part before the watchdog. Either its start would switch off otherwise, or the alarm is meant to bring the supply back. *derived*
- A firmware that wants to come back after a crash just does not switch off when it finds no key. If it starts without a key several times in a row, it should switch off to save the battery.
- **Long press of POWER:** can be done in the program. Look at 0xD0000068 bit 0 in the timer interrupt and restart or switch off after some seconds; that works even if all threads hang.
  8 seconds are a good time. *derived*

## USB plug and charging

| | | |
|---|---|---|
| plugged in | 0xD0000068 bit 2 = 1 | *measured (register reads 0x24 with USB)* |
| interrupt | none known. Look at the bit regularly, the original does it about every 20 ms | *derived* |
| after plugging in | wait 100 ms, then start USB | *derived* |
| computer or charger? | no computer has begun to talk to the camera within 2 seconds after the start of USB: charger | *derived* |
| charging current | no register is touched when the plug comes or goes. The charger is a part of its own or works automatically inside the chip | *derived from the absence* |
| "is charging", "is full" | no signal was found. The original uses the battery value: average 500 or more = full | *derived* |
| bar while charging | (average − 430) / 15, limited to 0 to 5; 5 = full | *derived* |

While the camera is plugged in, the battery line shows the higher charging voltage, so the battery looks fuller than it is.

## Converter

12 bits, 8 lines, base 0xC00D0000. The registers from +0x40 on belong to the microphone, so never clear the whole unit. *derived; values measured*

| Offset | Bits | |
|---|---|---|
| +0x00 | 15 | 1 = on |
| | 10:8 | divider of its clock, 0 to 5 allowed. 4 is used |
| | 14, 7:0 | only for the automatic mode: 0 |
| +0x04 | 2:0 | line − 1 |
| | 5:4 | errors, w1c |
| | 6 | write 1 = start one conversion |
| | 7 | 1 = ready |
| | 14 | 1 = interrupt on |
| | 15 | flag: the conversion is over, w1c |
| +0x08 | 15:4 | result, 0 to 4095 |
| +0x0C | | automatic mode: bits 3:0 filled, 7:4 level for the interrupt, 11 DMA, 14 interrupt on, 15 flag. Write 0 |
| +0x10 | | automatic mode: data |
| +0x18 | n − 1 | 1 = line n is an analog input |
| +0x1C | | 0x807, unknown, perhaps the time for sampling. +0x20 to +0x3C read the same without being written |

| Line | |
|---|---|
| 1 | keys and battery, *measured* |
| 8 | not connected, drifts up when the chip gets warm, *measured* |
| others | unknown |

**Set-up** (after 0xD0000064 bits 10:8 = 1, the supply of the analog part)

| Step | |
|---|---|
| 1 | +0x00 = 0, +0x0C = 0, +0x04 = 0 |
| 2 | +0x00 = 0x8000 |
| 3 | +0x18 = 0, +0x1C = 0x807 |
| 4 | +0x00 = 0x8400 (divider 4) |
| 5 | +0x18 bit 0 = 1 (line 1 analog), +0x04 bits 2:0 = 0 (line 1) |

**One conversion** (always read, change, write, so that the line in bits 2:0 stays)

| Step | |
|---|---|
| 1 | +0x04: write 1 to bits 15, 5 and 4, that clears the old flags. Then set bit 14 if the interrupt is wanted. Then set bit 6 |
| 2 | wait for interrupt 0x3D or for bit 15 = 1 |
| 3 | bits 5:4 not 0, or bit 7 = 0: the result is wrong, go back to step 1 |
| 4 | write 1 to bit 15, read +0x08 and shift it right by 4, clear bit 14 |

*derived. Measured between two conversions: +0x00 = 0x8400, +0x04 = 0x80, +0x08 = 0x1FF0 (= 511), +0x18 = 1*

- One conversion every 10 ms is known to work. How fast it can go is unknown.
- Interrupt 0x3D belongs to single conversions, 0x2F to the automatic mode, which samples in time with a timer. The camera does not need it.
- The converter has no adjustment: neither the program nor the ROM uses one. The values at 0xC0150000 are for other parts. *derived*

## Keys

| Raw value of line 1 | |
|---|---|
| 0 | no value yet |
| 1 to 1399 | no key, the value is the battery |
| 1400 and more | a key pulls the line up |

| Key | Raw value − 1400, measured | The original takes it for this key | c |
|---|---|---|---|
| PROJECTOR | 372 | up to 500 | 0.543 |
| RIGHT | 722 | up to 1000 | 0.816 |
| LEFT | 1071 | up to 1500 | 1.206 |
| OK | 1538 | up to 2000 | 2.095 |
| SHUTTER | 2302 | up to 2500 | 8.131 |

*measured on one camera with a full battery.* POWER is not in this list, it is bit 0 of 0xD0000068.

Each key connects the line to the supply through a resistor of its own. *c* is its conductance, the rest of the line is 1. So the value for several keys together can be calculated:

**raw = (idle + 4095 × sum of c) / (1 + sum of c)**, idle = value without a key

- LEFT with SHUTTER should give 2348 and was measured as 2350 (both − 1400). The other pairs are only calculated. Only SHUTTER + PROJECTOR and SHUTTER + RIGHT cannot be told apart, they are 10 steps away from each other.
- Noise ±6 (standard deviation). *measured*
- An emptier battery lowers the values a little, for LEFT about 35 steps between full and empty. *calculated*
- Convert every 10 ms and take a key after 3 or 4 equal looks; the original does the same. One look can fall into the moment when the key is just closing and show another key.

## Battery

The same line without a key. Use only values from 1 to 1399 and take the average of 20. *derived; the limits are those of the original*

| Average | Level |
|---|---|
| below 435 | 0, empty |
| 435 to 454 | 1 |
| 455 to 464 | 2 |
| 465 to 484 | 3 |
| 485 to 494 | 4 |
| 495 and more | 5 |
| 500 and more, plugged in | full |

| Rule of the original | |
|---|---|
| change of the level | five averages in a row give the same new level, and the value is more than 2 steps beyond the limit |
| without a plug | the level can only fall. It can rise only while the camera is plugged in |
| level 0 without a plug | message, off after 3 seconds |
| first value after the start below 415 (and not 0) | off at once, before anything big is switched on |

- 511 was measured with a full battery and USB plugged in, 504 in photo mode. *measured*
- Lamp, light and speaker will pull the voltage down while they are on. How far is unknown. *guess*
- **Volts are unknown.** If 511 were 4.2 V, a step would be 8.2 mV: 495 = 4.07 V, 435 = 3.58 V, 415 = 3.41 V. That would fit a lithium cell. *guess*

## Always-on part

A small circuit of its own with 8 bit registers behind a slow serial bus. The unit 0xC0050000 does the transfers. *Everything in this chapter is derived, nothing was read on the camera.*

| Offset | |
|---|---|
| +0x00 | bit 0 = bus on (the ROM has already set it) |
| +0x04 | number of the register |
| +0x08 | byte to write |
| +0x0C | command: write 2 = read. For writing set bit 0 and leave the other bits as they read |
| +0x10 | bit 0 = 1: ready |
| +0x14 | byte that was read |
| +0x2C | 0x20, written once. Speed of the bus? *guess* |

| Step | Read a register | Write a register |
|---|---|---|
| 1 | +0x04 = number | +0x04 = number, +0x08 = byte |
| 2 | +0x0C = 2 | +0x0C: set bit 0 |
| 3 | wait until +0x10 bit 0 = 1 | wait until +0x10 bit 0 = 1 |
| 4 | byte = +0x14 | only for 0x00, 0x10 to 0x15, 0x40, 0x50, 0x60, 0x62 to 0x66, 0x68: read register 0x00 until its bit 4 = 0 |

- The original looks once per ms and gives up after 100 looks, for step 3 and for step 4. The real duration is unknown.
- Two transfers must not mix: use a mutex, and keep interrupt 0x23 blocked meanwhile if its handler uses the bus.

**Registers**

| Number | |
|---|---|
| 0x00 | control: 0x15 is written at every start. Bit 4 reads 1 while a write is still being taken over |
| 0x02 | a free byte that tells whether the supply was lost: the ROM writes 0xA5 when it had to prepare everything again. The original writes 0x15 at every start |
| 0x03 | bit 4 = 0 before bits 3:0 of 0xD0000050 are set to 0xC ([start order](system.md#start-order), step 15). Belongs to a regulator |
| 0x04, 0x05, 0x06 | 0x12, 0x34, 0x56, signs of the ROM. If 0x02, 0x04, 0x05 and 0x06 are all 0, it prepares the whole part again. **Leave them** |
| 0x08, 0x09, 0x61 to 0x66 | adjustment of the 32768 Hz oscillator, done by the ROM. Leave them |
| 0x10 to 0x15 | write: new value of the counter, lowest byte first |
| 0x21 to 0x25 | alarm: bits 15:8 to 47:40 of the counter value |
| 0x30 to 0x35 | read: counter, lowest byte first |
| 0x40 | flags: bit 1 alarm, bit 2 regular signal, bit 0 unknown. Cleared by writing 0 |
| 0x50 | interrupts on, same bits |
| 0x60 | bits 3:0 are set to 1 at every start. Bit 3 is read again before USB starts: 1 = high speed, 0 = only full speed. Says that the crystal runs? *guess* |
| 0x68 | unknown |
| 0x81, 0x82 | 0x55 and 0xAA are written after an alarm was set. Permission to switch the supply on? *guess* |
| 0xA0 to 0xAF | [spare bytes](#spare-bytes) |

**Set-up at the start**

| Step | |
|---|---|
| 1 | +0x00 bit 0 = 1, +0x2C = 0x20 |
| 2 | register 0x00 = 0x15 |
| 3 | register 0x60: set bits 3:0; register 0x03: bit 4 = 0 |
| 4 | read 0x40 and 0x50 and keep them (cause of the start) |
| 5 | read 0x02: 0xA5 = the supply was lost, the time is wrong. Write 0x15 |
| 6 | register 0x50 = 0, then 0x40 = 0 |
| 7 | open interrupt 0x23 if the alarm is used |

**Interrupt 0x23:** read 0x40 and 0x50, then write 0x40 = 0. The bits that were 1 in both have happened. The bus is slow, so let a thread do it.

## Time

The counter has 48 bits and counts 32768 times a second: **bits 47:15 are seconds**, bits 14:0 the fraction. It runs until the battery is empty. *derived; how exact it is was not measured*

| | |
|---|---|
| read | registers 0x30 to 0x35. Nothing shows that they are frozen while they are read. So read all six twice and take the value if the seconds (bits 47:15) are equal, otherwise again. Do not compare the lower bits, they change all the time |
| set | registers 0x10 to 0x15 in this order, each with the wait for bit 4. With 0 in bits 14:0 at least one second passes before a carry can disturb the higher bytes |
| what second 0 means | the hardware does not care. Count from a fixed midnight, for example 1 January 2020, and calculate the date in the program |
| is the time valid? | register 0x02, see step 5 of the set-up |

- The original counts from 1 January of the year in which the clock was set, and keeps the year somewhere else. So it only used small numbers up to now: test the high bits. If we count from a midnight too,
  the time of day stays right when the user changes between the two firmwares, the date does not. *derived*
- For a clock on the screen read it once at the start and then once a minute, and count with the system tick in between.

## Alarm

| Step | |
|---|---|
| 1 | seconds of the alarm in the same count as the time, × 32768 |
| 2 | registers 0x21 to 0x25 = bits 15:8, 23:16, 31:24, 39:32, 47:40 |
| 3 | register 0x50: set bit 1 |
| 4 | 0x81 = 0x55, 0x82 = 0xAA, 0x02 = 0x15 |
| 5 | when it is time: bit 1 of register 0x40 and interrupt 0x23 |

Off: register 0x50 bit 1 = 0. *derived*

**Can the alarm switch the camera on?** The steps 3 and 4 and what the original does before switching off look like it. But the original switches itself off again when it starts without the key, so nobody has seen it. **open**

## Spare bytes

Registers 0xA0 to 0xAF of the always-on part, 16 bytes. The ROM uses them to wake up a RAM that kept its content while the chip was off, so they should survive switching off. The original does not use them. *derived, not tried*

- Never write 78 56 34 12 to 0xA0 to 0xA3. The ROM takes this number (0x12345678) as "wake up a sleeping RAM", though only if 0xC015000C bit 19 = 1, which is 0 on this camera.
- Good for: counter of failed starts, wish for the next start (recovery, update). Unlike a note in RAM this also survives a loss of the main supply.
- VeedPack uses 0xA8: 0x50 + number of starts in which the recovery has not got through, see [design.md](../design.md).

## Clock unit (optional)

0xC0040000 counts seconds, minutes and hours while the camera is on and gives an interrupt for each. It has no days and loses its values with the main supply. A system tick does the same job. *derived; values measured*

| Offset | |
|---|---|
| +0x00, +0x04, +0x08 | seconds, minutes, hours, binary |
| +0x10, +0x14, +0x18 | alarm: seconds, minutes, hours |
| +0x50 | control: 0x8200 = runs. Bit 10 alarm on; bit 8 regular signal on, its rate in bits 2:0; bit 4 adjustment |
| +0x54 | flags, w1c: 1 second, 2 minute, 3 hour, 8 regular signal, 10 alarm. 0 (half a second?) and 4 are unknown |
| +0x58 | interrupts on, same bits |
| +0x5C | read: 1 = a write is still being taken over. Bit 15 for +0x00, bit 14 for +0x04, bit 13 for +0x08 |

Start: +0x50 = 0, then 0x8000, then 0x8200. Set: minutes, hours, seconds; after each write wait until its bit in +0x5C is 0. Interrupts: 0x11 for second, minute and hour, 0x21 for alarm and regular signal.

## Values fixed in the chip

0xC0150000, read only, written at the factory of the chip. The boot ROM uses them, a program does not need them. *values measured on one camera, meaning derived*

| Register | Value | Used for |
|---|---|---|
| +0x04 | 0x00D0025A | bits 23:21 → register 0x09 of the always-on part. Bit 20 = 1: the other values come from +0x08 |
| +0x08 | 0x58000014 | registers 0x08, 0x63, 0x64 of the always-on part; bits 20:19 and 6 → 0xD000004C bits 6:4 |
| +0x0C | 0 | bit 19: waking up a sleeping RAM is allowed |
| +0x20, +0x24 | 0x8C, 0x0C | unknown |

## Still to be measured

| Question | How |
|---|---|
| **Does the supply stay on during a watchdog restart without a key?** | restart from a program after POWER was released, on battery, without USB |
| **Does USB keep the main supply on when bit 0 of 0xD0000064 is 0?** | with the cable in: bit 0 = 0, then let the LED blink. Pull the cable out |
| Does plugging in start the camera while it is off? | plug in; keep 0xF840001E and 0xD0000068 in RAM or in the spare bytes, and stay on without a key |
| Does the alarm start the camera? Are 0x81, 0x82 and bit 2 of 0x50 needed? | alarm one minute ahead, switch off; the program must stay on without a key |
| Does a long press of POWER cut the supply? | a program that feeds the watchdog and ignores the key; hold POWER for 20 seconds |
| Do the spare bytes survive switching off? | write a pattern, switch off and on, read |
| Register 0x40: is a flag cleared by writing 0 or by writing 1? | let the alarm happen, read, write 0, read |
| Does the alarm need the exact time or also fire later? Is 0x20 the register for bits 7:0? | alarm in the past; read 0x20 |
| High bits of the counter | set a time with bits 47:46 = 1, read it back |
| Duration of one transfer to the always-on part | free running timer |
| Bit 5 of 0xD0000068 | read it with and without the cable |
| Volts of the battery value | multimeter at the battery, at least three points |
| Speed of the converter, effect of the divider | time from the start to the flag |
| Does the converter need 0xD0000064 bits 10:8 = 1? | set them to 0 and convert |
| Current when off, and when running with a lower clock | multimeter |
