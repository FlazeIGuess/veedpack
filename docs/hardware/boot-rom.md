# Boot ROM and rescue over USB

The chip contains 32 KB of fixed program at 0xF0000000 (it repeats every 0x8000). It runs first after every start and cannot be changed or erased, so whatever is
written to the flash chip, this part stays alive. *measured: read out of the running camera*

## What it does after a start

| Order | Step | |
|---|---|---|
| 1 | reads the strap pins: 0xC0000140, bits 0, 2, 3, 4 | *derived* |
| 2 | straps bits 4:3 = 01 or 11: USB rescue mode at once | *derived; which solder points these are is unknown* |
| 3 | looks for a program header at the start of the flash chip, up to 10 tries. Found and valid: copies the program into RAM and jumps to it. The header is described in [flash.md](flash.md) | *derived, the header format is confirmed by the camera's own chip* |
| 4 | looks for an older kind of header through the SPI port | *derived* |
| 5 | nothing valid found: **USB rescue mode**, see [how long it waits](#how-long-it-waits) | *derived* |

It never starts from a memory card. *derived*

What follows for a firmware:

- **A flash chip without a valid header cannot brick the camera.** It waits on USB. Dangerous is only a valid header in front of a broken program:
  then the ROM starts the broken program every time. So the first 4 KB with the header have to be written last, and what they start has to be small and well tested.
- The ROM checks the header, but not the program (no checksum).

## USB rescue mode

The PC sees a USB drive without a medium: vendor and product number **1B3F:8006**, vendor "GENPLUS", product "USB-MSDC DISK A", revision "1.00", USB 2.0 at **full speed** (12 Mbit/s). About 0.9 MB/s in both directions, so 200 KB take a quarter of a second. *measured*

The original firmware shows itself as **1B3F:8301** while it is running. It also answers "hello" (0xF0F0), but none of the other commands, so look at the numbers and not only at the answer. *measured*

Besides the usual drive commands it understands commands of its own. They are sent as SCSI commands of 16 bytes ("pass-through" on every operating system):

| Byte of the command | |
|---|---|
| 0, 1 | command, high byte first |
| 2 ... 5 | address, highest byte first |
| 6 | 0 |
| 7, 8 | length in blocks of 512 bytes, high byte first |
| 9 ... 13 | 0 |
| 14, 15 | `47 50` ("GP") |

| Command | Data | |
|---|---|---|
| **0xF0F0** | in, 2 bytes | hello. Answer: (sum of the bytes 2 to 8 of the command) XOR 0x4750, high byte first. After it the other commands are allowed |
| **0xF0FF** | none | allows the other commands, too |
| 0xF010 | in, 2 bytes | number of the chip or ROM |
| 0x0001 | in, 1 byte | 0 |
| **0xFF28** | in, length × 512 bytes | read memory. The address has to be a multiple of 512, otherwise the command fails |
| **0xFF2A** | out, length × 512 bytes | write memory, the same rule. 32 KB in one command work |
| **0xFD28** | in, 4 bytes | read one register (32 bits); the answer comes with the highest byte first |
| **0xFD2A** | out, 4 bytes | write one register |
| **0xFFFF** | none | jump to the address (bit 0 set = Thumb code). The status is sent before the jump |
| 0xFF61 | none | byte 6 of the command = milliseconds to wait |
| 0xFF62 | none | clock and RAM in one step. Bytes 6 and 7 (low byte first): 4 × SYSCLK in MHz, 576 for 144 MHz |
| 0xFF63 | none | only the clock, same number |
| 0xFF64 | none | start the RAM and calibrate it |
| 0xFF65 | none | only start the RAM |
| 0xFF66 | none | only calibrate |
| 0xFF67 | none | timing registers for the current clock |
| 0xFF68 | none | byte 6: 0 = SDRAM, 1 = DDR |
| 0xFF69 | none | byte 6: size of the RAM, 1 = 2 MB, 3 = 8 MB |
| 0xFF6A, 0xFF6B, 0xFF6C | none | bytes 6 to 9 (low byte first): value for the refresh, timing and timing 1 register |
| 0xFF6D | none | byte 6: bits 3:0 of 0xD00000AC (voltage of the RAM) |

*Bold: measured, used hundreds of times. The others: derived.* Reading a register or memory of a unit whose clock is off can hang the chip; then only the watchdog or the POWER key helps.

There is no command that writes the flash chip: a tool on the PC has to load a small program into RAM for that. Reading is easier, because the chip appears as memory: "read memory" (0xFF28) with an address
in its window gives all 8 MB in 11.3 s, through 0x30000000 and 0xB0000000 with the same content (*measured*, but only while the mode had been started by a program, see below). Until the RAM is started, only the RAM
inside of the chip at 0xF8000000 exists (at least 8 KB, *measured*), and the ROM uses the first 4 KB itself (*derived*).

### How long it waits

| The mode was started because | and | |
|---|---|---|
| of the straps | | it stays for ever |
| no valid header was found | a PC has recognised the drive | it stays for ever |
| no valid header was found | no PC is there | after about 140 seconds it looks at the flash chip again, and starts what it finds there |

*derived; the 140 seconds are calculated, nobody has stopped them. The mark that says "a PC is there" is the word at 0xF8000168. Measured with a PC: 2*

So if somebody holds a pin of the flash chip to get here: the pin can be let go as soon as the PC has found the drive. The camera does not start the old firmware any more after that.

### The flash chip in this mode

When the ROM has found nothing, it has looked for a header on three different sets of pins, and it does not put everything back. The flash chip is only half connected then: *derived*

| | After the search | Needed to read the chip |
|---|---|---|
| 0xC000006C bit 3, clock pin of the chip | **0** | 1 |
| 0xC0000108 bit 30, whose pins are these? | 0 | 0 |
| 0xC001002C bit 0, controller connected | 1 | 1 |
| IOD10: 0xC0000064 and 0xC0000068 bit 10, 0xC000006C bits 10 and 13 | output, level 1 | does not matter for the flash chip, but this is a line of the memory card: [prepare its pins](card.md#pins) as always |

So write these bits (0xFD2A), ask the chip for its [number](flash.md#commands-of-the-chip) to see that it answers, and only then read 0x30000000. `chip_number()` in [tools/rescue.py](../../tools/rescue.py) does it with
19 register accesses in 13 ms. *Measured in a mode that a program had started, where the pin was connected already.*

### Ways into it

| | |
|---|---|
| the flash chip has no valid header | always |
| the flash chip does not answer while the camera starts: its CS or CLK pin is held | needs the opened camera |
| the flash chip does not answer because it sleeps: a program sends it the [command 0xB9](flash.md#commands-of-the-chip) and lets the watchdog restart the camera | needs nothing but a program. The chip sleeps until it gets the command 0xAB or loses its supply. *not tried* |
| a program calls it | see below |

A running program can start the mode, so that a "rescue mode" entry in a menu is possible. *Measured: it works from any program, again and again, and the content of the RAM stays as it is (only the RAM inside of the chip from 0xF8000000 on is used).* The order that works:

| | Step | |
|---|---|---|
| 1 | supervisor mode, interrupts off, cache off (0xFF000000 = 0), all interrupts masked | |
| 2 | everything quiet that writes into the RAM or makes a noise: timers off, picture units off, amplifier, light and lamp off. Then **wait** until the four DMA channels are over, 200 ms at most | a copy that is broken off leaves the memory card or the RAM in a bad state |
| 3 | USB off the bus: bit 31 of 0xD1100080 = 1, wait 400 ms, so that the PC forgets the drive that was there before | shorter times were not tried |
| 4 | 0xD0000008: bits 15 and 8 = 0 | switches the USB transceiver on |
| 5 | stack at 0xF8000F70. The code that does this must not lie in the first 4 KB of the inner RAM | |
| 6 | the variables of the ROM: copy 0xE8 bytes from 0xF0004910 to 0xF8000000, then 0x91C bytes 0 from 0xF80000E8 on | |
| 7 | call 0xF00024C0 with (0, 0): the timer of the ROM | |
| 8 | call 0xF0003646 with (0x11, 1): USB on | |
| 9 | endless loop: feed the watchdog, call 0xF00030BC, 0xF0000E10 and 0xF000085A, each with (0, 0) | after about one second the PC shows the drive |

All of them are Thumb code (bit 0 of the address = 1 for the jump). The loop may do other things in between as long as it comes back within some milliseconds.

**Tell the PC that the RAM is on:** VeedPack writes 0x83 into the byte 0xF840001E before step 3. After a real restart the ROM writes the state of the POWER key and the USB cable there, and bit 7 is always 0. So a tool on the PC knows what it has in front of
it. If bit 7 is 0, the RAM is probably off: start it first (0xFF6D, 0xFF68, 0xFF69, 0xFF62, then 0xD00000AC = 0x104) and never touch it before that, because nothing would answer. If bit 7 is 1, the RAM is on, and the program that has started
the mode lies in it: do not start the RAM again. *That a program can write this byte and that the ROM leaves it alone during the mode is measured.*

**How to end it:** nobody looks at the POWER key in this mode, so the camera would stay on until the battery is empty. `python tools/rescue.py --restart` wakes the flash chip, writes nine instructions into the RAM inside of the chip (0xF8001000) and jumps there;
they switch the watchdog on and wait until it bites.

"Jump" (0xFFFF) then starts a program that has been written into the RAM, in the state of step 1: supervisor mode, interrupts masked, cache off. USB is still switched on; the program has to switch it off or drive it itself. The watchdog runs.
A program that wants to give the control back jumps into a small loader that does the steps above. It can lie anywhere in the RAM where the other programs do not write; ours lies at 0x7E0000.

## RAM controller

The program is started with the RAM already running; these registers are only needed to start it from the rescue mode. Base 0xD0200300. *derived*

| Register | |
|---|---|
| +0x00 | bits 7:6: 0 = SDRAM, 2 = DDR |
| +0x04 | bit 7 = on, bit 0 = start; write both, bit 0 goes back to 0 when the RAM is ready |
| +0x08 | refresh |
| +0x10 | bits 2:0 size: 1 = 2 MB, 3 = 8 MB |
| +0x28 | timing |
| +0x2C | timing 1 |
| +0x80 | bit 0 = start calibration, goes back to 0 at the end |

*Measured on the running camera:* +0x00 = 0xAE, +0x04 = 0, +0x08 = 0x845B, +0x10 = 3. So +0x04 cannot tell whether the RAM is on. The byte 0xF840001E can, see above.

| SYSCLK | refresh | timing | timing 1 |
|---|---|---|---|
| up to 100 MHz | 0x830C | 0x11053111 | 0x7 |
| up to 133 MHz | 0x8410 | 0x11075111 | 0xA |
| above | 0x845B | 0x11075222 | 0xA |
