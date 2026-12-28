# Flash chip and boot header

[The chip](#the-chip) · [Reading through the window](#reading-through-the-window) · [Clock and pins](#clock-and-pins) · [Registers](#registers-base-0xc0010000) ·
[Sending a command](#sending-a-command) · [Commands of the chip](#commands-of-the-chip) · [Rules while writing](#rules-while-writing) · [Cache](#cache) ·
[Boot header](#boot-header) · [State at the start of the program](#state-at-the-start-of-the-program) · [Older boot format](#older-boot-format) · [Still to be measured](#still-to-be-measured)

## The chip

| | | |
|---|---|---|
| Type | PUYA P25D64SH, SPI | *measured (label and id)* |
| Id (command 0x9F) | `85 60 17` | *measured* |
| Size | 8 MB = 0x800000, 3 address bytes | *measured* |
| Write unit | page of 256 bytes, starts at a multiple of 256 | *derived* |
| Erase units | 4 KB, 64 KB, whole chip; erased bytes are 0xFF | *derived* |
| Data lines | 1 line works everywhere below. 2 lines: probably possible. 4 lines: the D in the name stands for two lines, so do not try | *guess* |

## Reading through the window

The controller shows the chip as memory. No command is needed, just read. Words and [DMA](card.md#dma) (memory to memory) are proven: the boot ROM loads the program this way. Bytes and half words
should work as in any other memory. *measured / derived*

| Address | |
|---|---|
| 0x30000000 + offset | through the cache |
| 0xB0000000 + offset | past the cache, always the real content of the chip |

The window needs no set-up of its own. It works after a reset as soon as the pins, the clock and bit 0 of register +0x2C are set, and the boot ROM has done all three
before our program starts. It reads with command 0x03, one line, no dummy clocks. *measured: ROM boots; the window also works while the original firmware runs; register values see
[below](#sending-a-command)*

It does not work while a single command is sent or while the chip erases or writes.

## Clock and pins

| What | Where | |
|---|---|---|
| Clock of the flash line | 0xD000005C bits 13:9 = n: **2 × SYSCLK / (n + 1)** | *derived; not checked with an oscilloscope* |
| n after the boot ROM | 6 → 41.1 MHz at SYSCLK 144 MHz (window, command 0x03) | *derived* |
| n in the original firmware | 11 → 24 MHz, set before the first single command | *measured* |
| Pins | IOD0 to IOD5: CS = IOD0, clock probably IOD3, the rest data | *CS derived, clock guess* |
| Pins belong to this controller | 0xC0000108 bit 30 = 0 (1 = they belong to SPI port 0) | *measured value 0* |
| Attribute of IOD3 | 0xC000006C bit 3 = 1 | *measured* |
| Controller connected | 0xC001002C bit 0 = 1 | *derived* |

0xD000005C also contains the multiplier of SYSCLK (bits 5:0): change only bits 13:9. The boot ROM leaves pins and connection ready, so a program only has to set the
divider. (Not if the ROM has found no program and waits on USB: then the attribute of IOD3 is 0, see [boot-rom.md](boot-rom.md#the-flash-chip-in-this-mode). A program that can be started from there sets all
three bits of this table itself.) Recommended: n = 11, the value the original has been writing with for years. If SYSCLK is lowered, the flash clock goes down with it, which does no harm.

## Registers, base 0xC0010000

| Offset | Name here | Bits |
|---|---|---|
| +0x00 | CTRL | see below |
| +0x04 | CMD | bits 7:0 command byte. Bit 9 = 1: nothing follows the command byte. Bit 8 = 0. Bit 13 = 0 (only needed with 4 lines and a mode byte). **Writing this register starts the transfer, so it always comes last** |
| +0x08 | PARA | bits 7:0 mode byte (0), bits 11:8 number of dummy clocks between address and data, bit 12 = 1: no address, bit 13 = 1: no data, bit 14 = 1: no mode byte. Leave the bits above as they are |
| +0x0C | | address bits 15:0 |
| +0x10 | | address bits 31:16 |
| +0x14 | | byte to send, written by the CPU (not used by the original) |
| +0x18 | | received word, first byte in bits 7:0 |
| +0x1C | | number of bytes to send |
| +0x20 | | number of bytes to receive |
| +0x24 | | timing. 0x700, also before any program has written it *(measured)*; bits 2:0 can be chosen (meaning unknown) |
| +0x2C | PORT | bit 0 = connected. Bits 15:8 = 0xFF: 4 address bytes, 0: 3 address bytes (needed only for chips above 16 MB) |
| +0x30 | | address in RAM of the data to send; the controller fetches them itself. 4-byte aligned |

*derived; the meaning of the single bits of CMD and PARA follows from the combinations in the table below*

CTRL:

| Bit | |
|---|---|
| 0 | read: 1 = ready. Has to be 1 before any other register is changed |
| 1, 9 | options, meaning unknown. 0 while the boot ROM waits at the USB cable *(measured)*; the original clears them once at the start |
| 3:2 | lines for data: 0 = 1 line, 1 = 2 lines, 2 = 4 lines |
| 5:4 | lines for address, same values |
| 7:6 | lines for the command byte, same values |
| 8 | 1 = one single command, received bytes go to +0x18. 0 = window, and also 0 if the data to send come from RAM |
| 10 | 1 = data to send come from RAM (+0x30) |
| 13 | read: 1 = all data have been fetched from RAM. Also 1 while nothing is being sent *(measured)* |
| 14 | read: 1 = no received word there yet |
| 15 | "byte has been sent", w1c. Write a 1 before every transfer |

*derived*

## Sending a command

Kinds of transfers and the values they need:

| Transfer | CMD bits 13, 9, 8 | PARA bits 14, 13, 12 | CTRL bits 10, 8 | +0x1C | +0x20 |
|---|---|---|---|---|---|
| command | 0, 1, 0 | any | 0, 1 | 0 | 0 |
| command + address | 0, 0, 0 | 1, 1, 0 | 0, 1 | 0 | 0 |
| command + address + send | 0, 0, 0 | 1, 0, 0 | 1, 0 | n | 0 |
| command + address + receive | 0, 0, 0 | 1, 0, 0 | 0, 1 | 0 | n |
| command + send | 0, 0, 0 | 1, 0, 1 | 1, 0 | n | 0 |
| command + receive | 0, 0, 0 | 1, 0, 1 | 0, 1 | 0 | n |
| window with command 0x03 | 0, 0, 0 | 1, 0, 0 | 0, 0 | 0 | 32 |

*derived; the last row measured, and with it bit 14 for "command + address", because the original leaves it as it is in window mode*

Before the first command: read CTRL, CMD, PARA and PORT once and keep them. They are the values of the window mode. In the running original and also in the rescue mode of the boot ROM they are
**CTRL = 0x2001, CMD = 0x03, PARA = 0x4000, PORT = 1** and +0x24 = 0x700 *(measured)*; +0x1C = 0 and +0x20 = 32 belong to them *(derived)*. If the kept values are ever lost, these can be
written instead.

One transfer:

| Step | |
|---|---|
| 1 | wait until CTRL bit 0 = 1 |
| 2 | write CTRL with bit 15 = 1, everything else unchanged (clears the old flag) |
| 3 | write +0x0C, +0x10 (address, 0 without one), +0x30 (only if sending), PORT, +0x1C, +0x20 |
| 4 | write PARA, then CTRL (lines, bits 8 and 10), then CMD |
| 5a | sending: wait until CTRL bit 13 = 1, then **another 2 ms** like the original. The last bytes are still on their way, and because the bit is 1 before the start as well, it may not say much on its own |
| 5b | receiving, for each word, (n + 3) / 4 of them: wait until bit 0 = 1, wait until bit 14 = 0, write 0 to +0x18, read +0x18 |
| 5c | neither of them: nothing to do, step 1 of the next transfer waits |

Back to the window after the last transfer (wait for CTRL bit 0 = 1 first): write the kept CTRL and PARA, +0x1C = 0, +0x20 = 32, the kept PORT, and the kept CMD last.

*derived, order as the original uses it*

- **Time limits:** the original gives up a wait after 16 million reads of CTRL (several seconds). 100 ms is more than enough for every wait in this table. *guess*
- **Received bytes:** the original always asks for a multiple of 4 and throws away what it does not need. *derived*
- **Sending without RAM access** (+0x14): CTRL bits 10 = 0 and 8 = 1; per byte: write +0x14, wait until bits 0 and 15 are both 1, clear bit 15 by writing CTRL with bit 15 = 1.
  *derived from a way that the original contains, but never uses. Try it out before relying on it*

## Commands of the chip

| Command | Transfer | |
|---|---|---|
| 0x9F id | command + receive, 4 bytes | the first three are `85 60 17` |
| 0x05 status | command + receive, 4 bytes | first byte: bit 0 = 1 busy, bit 1 = 1 writing allowed. Bits 6:2 not 0 = parts of the chip are write protected *(general rule for such chips)* |
| 0x03 read | command + address + receive | the original reads 256 bytes with each command. The upper limit of n is unknown, so stay with 256 |
| 0x06 allow writing | command | needed before **every** erase, write and status write; the chip takes it back afterwards by itself |
| 0x04 forbid writing | command | |
| 0x20 erase 4 KB | command + address | address = multiple of 0x1000 |
| 0xD8 erase 64 KB | command + address | address = multiple of 0x10000 |
| 0x60 erase everything | command | |
| 0x02 write a page | command + address + send | 256 bytes at a multiple of 256. Can only turn ones into zeros, so erase first |
| 0x01 write status | command + send, 1 byte | not needed. The original only contains it to switch on 4 lines in bit 6, and on this chip bit 6 is something else (probably write protection) |
| 0x4B serial number | command + receive, 20 bytes | the first 4 bytes are dummies, the other 16 are the number |
| 0xB9 sleep ("deep power-down") | command | after it the chip only listens to 0xAB. 0.3 µA instead of 10 µA. The original never uses it. *data sheet, not tried* |
| 0xAB wake up | command | *data sheet.* A chip that is awake does not mind it *(measured)* |

*derived, id measured*

Erase or write, complete:

1. read the status until bit 0 = 0
2. 0x06
3. the command (for writing: put the 256 bytes in RAM, 4-byte aligned, then do the [cache](#cache) step "before a page is sent")
4. read the status until bit 0 = 0. The original looks about every 1 ms and has no time limit. For own limits: page 20 ms, 4 KB 1 s, 64 KB 3 s, whole chip 200 s *(guess, generous)*
5. window mode again, cache, then compare through 0xB0000000

Faster reading (not tested by anybody): command 0xBB, address and data with 2 lines, 4 dummy clocks (PARA bits 11:8 = 4), also as window mode with CTRL bit 8 = 0. The original
contains this setting, but never uses it. *derived/guess*

## Rules while writing

- Between "kept values away" and "window mode again" nobody may read the window: no code that runs in it, no data, no DMA, no interrupt handler that uses it. Code in RAM and
  interrupts may go on; the original leaves them on and only makes sure that one task at a time uses the chip. *derived*
- Between two steps, when the chip has finished and the window mode is back, everybody may read again. So a long erase can be cut into pieces of 4 KB or 64 KB.
- The watchdog has to be fed while a lot is erased.
- The first 4 KB contain the boot header: write them last, see [boot-rom.md](boot-rom.md).

## Cache

16 KB for code and data together, 4 ways of 4 KB, lines of 16 bytes. Addresses 0x00000000 to 0x3FFFFFFF go through it. The flash window can also be read past it at + 0x80000000; whether this
works for the RAM as well is a guess. Base 0xFF000000, more in [system.md](system.md#cache). *derived*

| Offset | |
|---|---|
| +0x00 | bit 0 = cache on, bit 1 = write buffer on, bit 2 = write back. The original uses 3: every write also goes to RAM (write-through) |
| +0x04 | 0 |
| +0x10 | write 1 after every operation of this table, if bits 1:0 of +0x00 are both 1: waits until everything has been written |
| +0x18 | a whole way w (0 to 3): 0x80000001 + 4 × w = forget, 0x80000002 + 4 × w = write back |
| +0x1C | length of a range in bytes, multiple of 16 |
| +0x20 | write after +0x1C: (address & 0x3FFFFFF0) + 0x80000001 = forget the range, + 0x80000002 = write the range back |

| When | |
|---|---|
| after erase or write | forget the changed range (address 0x30000000 + offset), or read only through 0xB0000000 |
| before a page is sent from RAM | write-through mode: +0x10 = 1, which empties the write buffer (a precaution, the original does nothing here). Write-back mode: write the 256 bytes back |
| switching on for the first time | +0x00 = 0, +0x04 = 0, forget all four ways, then +0x00 = 3 |

## Boot header

The ROM reads the header at offset 0 of the chip (through 0xB0000000), up to 10 times until it is valid. Numbers are little-endian. *derived; the values in the last column
are read out of the camera's chip = measured*

| Offset | Size | Meaning | Camera |
|---|---|---|---|
| 0x00 | 4 | sign | 0x49495053 |
| 0x04 | 4 | where the program is: address in the window, any offset is allowed | 0x30000200 |
| 0x08 | 4 | target. 0x20000000 = start of the RAM = address 0. Same value as at 0x04: nothing is copied | 0x20000000 |
| 0x0C | 4 | start address | 0x00000000 |
| 0x10 | 4 | length in bytes. Bit 31 = 0: copied by DMA in bursts of 8 words, so use a **multiple of 32** (the ROM only rounds up to 4; what happens with an incomplete burst is unknown). Bit 31 = 1: copied byte by byte by the CPU (slow) | 0x000B5400 |
| 0x14 | 4 | check value = value at 0x04 XOR 0x49495053 | 0x79495253 |
| 0x18 | 1 | not read by this ROM | 0x10 |
| 0x19 | 1 | number of entries in the list from 0x20 on | 5 |
| 0x1A | 1 | 0 = jump to the start address (0x0C); other = jump to the target (0x08) | 0 |
| 0x1B | 1 | 1 = the ROM switches to 144 MHz (flash divider n = 6) and starts the RAM. Other values: neither of them, then the list has to do it | 1 |
| 0x1C | 1 | kind of RAM: 0 = SDRAM, 1 = DDR, other = no start of the RAM and no clock change | 1 |
| 0x1D | 1 | size of the RAM: 1 = 2 MB, other = 8 MB | 0 |
| 0x1E | 1 | 1 = raise the voltage of the RAM before it is started (bits 3:0 of 0xD00000AC = 0xF) | 1 |
| 0x1F | 1 | not read | 0 |
| 0x20 | 8 each | list of register values: address, then value | see below |

Only the sign and the check value are tested. There is no checksum of the program and no check of length or addresses. A wrong length or a broken program is started all the same.

**Order of the ROM:** watchdog off → header → RAM voltage → 144 MHz → RAM → list → copy → jump.

The list is carried out by the ROM with 32-bit writes. Entries of the camera:

| Address | Value | Effect |
|---|---|---|
| 0xD0667802 | 5 | special entry: wait 5 ms |
| 0xD0000088 | 0xA12B | key 1 of the watchdog |
| 0xD000008C | 0x2495 | key 2 of the watchdog |
| 0xD0000028 | 0x8005 | switches the **watchdog on** (bit 15), period 5 (bits 2:0), see [system.md](system.md) |
| 0xD00000AC | 0x104 | normal voltage of the RAM again *(guess)* |

For an image of our own the whole header can be used with the same values, only the length changes. There is room for 60 entries if the program starts at 0x200.

**Watchdog:** with these entries it already runs while the program is being copied. The 742 KB of the camera (calculated: about 0.16 s) are copied in time *(measured: it starts)*; for much larger programs
this is not known. Without the entries for 0xD0000088, 0xD000008C and 0xD0000028 it stays off: the ROM writes 0 to 0xD0000028 right after the reset, and there is no sign that it ever feeds the watchdog, although
its USB rescue mode runs without end *(derived)*. That is practical for first tests. In a finished image keep them: a program that hangs is then restarted.

Special addresses in the list (all others are written as registers, 0 and 0xFFFFFFFF are skipped). *derived; only the first one in this table is used by the camera*

| Address | Value |
|---|---|
| 0xD0667802 | wait this many ms |
| 0xD0667801 | waiting loop, this many rounds |
| 0xD0667803 | jump to this address |
| 0xD0667806 | call the program at this address |
| 0xD0667807 | end of the list |
| 0xD0667808 | nothing |
| 0xD066780A | clock (4 × MHz) and start of the DDR RAM |
| 0xD0667813 | only the clock (4 × MHz) |
| 0xD0667814, …15 | only start the DDR RAM / the SDRAM |
| 0xD0667816 | calibrate the DDR RAM |
| 0xD0667818 | timing registers of the RAM |

**Limits:** the ROM keeps its own data and stack inside of the chip (0xF8000000 to 0xF8000F8C and 0xF8400000 to 0xF840001F), never in the RAM. So all 8 MB of RAM can be the target.
Header plus program have to fit in the chip, the program in the RAM.

**Resume instead of boot:** after the list the ROM looks at 0xC015000C bit 19. If it is set and the four battery-backed bytes A0 to A3 contain 0x12345678, it wakes up a sleeping RAM and jumps
to address 0 without loading anything. Programs that never write these bytes never see this. *derived*

## State at the start of the program

| | | |
|---|---|---|
| Processor | ARM code (not Thumb, whatever bit 0 of the address says), supervisor mode, IRQ and FIQ off | *derived* |
| Stack | SP still points into the chip-internal RAM, a little below 0xF8000F84. Set own stacks for all modes first | *derived* |
| Cache | off; content undefined, so forget all four ways before switching it on | *derived* |
| RAM | runs; visible at 0x00000000 and 0x20000000, see [system.md](system.md#memory-map). Do not rely on the content of anything outside of the copied program | *derived* |
| Exception vectors | the first 8 words of the RAM, so the program has to start with them if it is loaded to address 0 | *derived* |
| SYSCLK | 144 MHz. In general 13.5 MHz + 4.5 MHz × bits 5:0 of 0xD000005C (29) | *value measured in the running camera* |
| Flash | window mode, n = 6 (41.1 MHz), 0xC001002C bit 0 = 1. All other registers of the controller as after a reset | *derived* |
| Interrupt controller | 0xD0100038 = 1 (everything blocked) | *derived* |
| DMA | control registers of the channels 0 to 3 = 0x200 (stopped) | *derived* |
| Timer | 16-bit timer at 0xC00200A0 was used and is stopped (0) | *derived* |
| SD controllers | 0xC0250018 and 0xC0260018 = 0 (off) | *derived* |
| Supply | 0xD0000064 bit 0 = 1: the camera stays on when the POWER key is released | *derived* |
| Debug serial port | 0xC0070008 and 0xC007000C = 0 (off) | *derived* |
| Watchdog | **running**, if the list contains the entries of the camera. Feed it from the very beginning (0xD000002C = 0xA005), also while the memory is being cleared; the original does it with its first action. Without the entries: off | *register measured, order derived* |
| Everything else | see [system.md](system.md#state-at-the-first-instruction) | |

## Older boot format

If the header is not valid, the ROM connects the same chip (and two other pin positions) to SPI port 0 and looks for this header. We do not need it; it is listed so that nobody creates it
by accident. *derived*

| Offset | Size | |
|---|---|---|
| 0x00 | 10 | `50 47 70 73 73 69 69 70 70 73` |
| 0x0C | 4 | target |
| 0x10 | 2 | number of blocks of 512 bytes, this header included |
| 0x12 | 1 | number of list entries, up to 59 |
| 0x13 to 0x17 | 1 each | start the RAM; kind of RAM; kind of jump; size; voltage |
| 0x18 | 4 | start address |
| 0x28 | 8 each | list as above |
| 0x200 | | program |

## Still to be measured

| What | How |
|---|---|
| Values of the window mode after a normal start from the flash chip, before anything was written | first thing in a program that starts from the chip. In the rescue mode of the boot ROM they are the same as in the running original |
| Is the 2 ms wait after sending necessary? | read CTRL again and again directly after writing CMD: when do bits 0 and 13 become 0 and 1? Then write a page without the 2 ms and compare |
| Meaning of CTRL bits 1 and 9 and of +0x24 | leave as they are |
| Status byte | bits 6:2 should be 0 |
| Times for page, 4 KB, 64 KB, whole chip | measure at the first use |
| Does the watchdog stay off without its three entries in the list? | image without them and a program that does not feed it |
| Largest program that is copied before the watchdog restarts the camera | only if a program becomes larger than about 700 KB |
