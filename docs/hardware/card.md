# Memory card and DMA

[Overview](#overview) · [Pins](#pins) · [Registers](#registers-base-0xc0260000) · [Clock](#clock) · [Switching the controller on](#switching-the-controller-on) ·
[Sending a command](#sending-a-command) · [Starting a card](#starting-a-card) · [Reading](#reading) · [Writing](#writing) · [Waits and errors](#waits-and-errors) ·
[Is a card in the slot?](#is-a-card-in-the-slot) · [DMA](#dma) · [For a model on the PC](#for-a-model-on-the-pc) · [Still to be measured](#still-to-be-measured)

Only what is special on this chip is described here. Everything else is the general SD protocol (commands, states of the card, fields of CSD, SCR and so on).

## Overview

| | | |
|---|---|---|
| Controller | 0xC0260000. A second one of the same kind is probably at 0xC0250000, not used on this board | *measured / guess* |
| Bus | **1 data line**, 36 MHz at most = 4.5 MB/s without pauses | *measured* |
| 4 data lines | the controller can do it (CONTROL bit 8). D1 would be IOC14, D2 IOC15, D3 IOC13. The original never uses them, and nobody knows whether they are connected to the slot on this board. Start with one line; for a test see [below](#still-to-be-measured) | *derived; the card itself reports a bus of 1 line = measured* |
| Cards | SD (byte addresses) and SDHC/SDXC (block addresses). MMC would be possible, too, and is left out here | *SDHC measured, SD derived* |
| Data | with DMA (request number 24) or word by word by the CPU | *measured / derived* |
| Card detect pin, switch for the power of the card | none found | *derived* |

## Pins

First prepare the pins, then give them to the controller.

| Pin | Line | Direction 0xC0000068 | Attribute 0xC000006C | Output 0xC0000064 | Drive strength 0xC0000070 |
|---|---|---|---|---|---|
| IOD11 | clock | bit 11 = 0 | bit 11 = 1 | | bit 11 = 0 |
| IOD10 | command | bit 10 = 0 | bit 10 = 0 | bit 10 = 1 (pull-up) | bit 10 = 0 |
| IOD13 | data D0 | bit 13 = 0 | bit 13 = 0 | bit 13 = 1 (pull-up) | bit 13 = 0 |

Then 0xC0000108 bits 24:23 = 2. *All of it measured in the running camera: 0xC0000064 = 0x2401, 0xC0000068 = 0x0200, 0xC000006C = 0x0A08, 0xC0000070 = 0x1000, 0xC0000108 = 0x01000200.*

- Change only the bits of these three pins. The same registers contain the pins of the flash chip (IOD0 to IOD5).
- IOD9 is an output with value 0 from the start on, purpose unknown. It could switch the power of the card: leave it at 0. *measured / guess*
- IOC13 and IOC14 are also selected for SPI port 0 (0xC0000108 bits 10:9 = 1, see [system.md](system.md#which-unit-uses-which-pin)). That port is never switched on, so it does not disturb. *derived*
- Bits 24:23 = 1 would be another position (IOB1 clock, IOB2 command, IOB3 data). These pins belong to the screen on this board. *derived*
- Clocks of the chip: the running camera has 0xD0000010 = 0x7FFF, 0xD0000014 = 0xEFFF and 0xD00000E0 = 0x193E. Which bits belong to the card controller and to the DMA is unknown.
  *measured*

## Registers, base 0xC0260000

| Offset | Name here | Bits |
|---|---|---|
| +0x00 | SEND | data word to the card, first byte in bits 7:0 |
| +0x04 | RECEIVE | data word from the card, first byte in bits 7:0. Reading it clears STATUS bit 7 until the next word is there |
| +0x08 | COMMAND | see below |
| +0x0C | ARGUMENT | 32 bits |
| +0x10 | ANSWER | 32 bits of the answer. Can be read only once: after the original has read it, it shows 0 and STATUS bit 6 is 0 *(measured)* |
| +0x14 | STATUS | see below |
| +0x18 | CONTROL | see below |
| +0x1C | | interrupt enable, 0 = none. The number of the interrupt is unknown; not needed |
| +0x20 | | 0 |
| +0x24 | | 3 = time limit on *(guess)* |
| +0x28 | | time limit in units of 65536 SYSCLK (455 µs): 219 = 100 ms *(value measured, meaning derived)* |

COMMAND:

| Bits | |
|---|---|
| 5:0 | number of the command |
| 6 | stop the running transfer. Write 0x40 alone; reads 1 until it is done |
| 7 | start. Always reads 0 *(measured)* |
| 8 | 1 = with data |
| 9 | data direction: 0 = from the card, 1 = to the card |
| 10 | 1 = several blocks: goes on until it is stopped with bit 6 |
| 11 | send 74 clocks without a command. Write 0x800 alone |
| 14:12 | kind of answer: 0 none, 1 short, 2 long, 3 short without checksum (OCR), 6 short with the address of the card, 7 short, then the card may be busy |

*derived*

STATUS. Writing 0xFFFF clears the remembered bits:

| Bit | Meaning | |
|---|---|---|
| 0 | 1 = controller is busy. **Must be 0 before a command is sent or CONTROL is changed.** Stays 1 while a transfer of several blocks is open | *measured* |
| 1 | 1 = card is busy (D0 is low). Only follows the line while the clock runs | *measured / derived* |
| 2 | 1 = command finished (for commands with data: when the answer is there, not at the end of the data) | *measured* |
| 3 | 1 = a block of data finished | *guess* |
| 4, 5, 9 | errors of the command: no answer in time, checksum, wrong number in the answer. Which one is which is a guess; treat them all the same (mask 0x230) | *derived / guess* |
| 6 | 1 = a word of the answer is waiting in ANSWER | *derived* |
| 7 | 1 = a data word is waiting in RECEIVE | *measured* |
| 8 | 1 = SEND can take a word. Also 1 when nothing is going on and while reading | *measured* |
| 10 | 1 = error in the data (checksum) | *derived* |
| 12 | 1 in all four snapshots, always with a card in the slot. Perhaps "card is there" | *measured / guess* |
| 13 | another flag, not used by the original | *guess* |

CONTROL:

| Bits | |
|---|---|
| 7:0 | DIV, see clock |
| 8 | 1 = 4 data lines |
| 9 | always 1 in the original (perhaps requests to the DMA; it stays 1 when the CPU reads the data) |
| 10, 12 | options, always 0 |
| 11 | 1 = controller on |
| 27:16 | length of a data block in bytes: 512, or 8 and 64 for some commands at the start |

*derived; value of the running camera: 0x02000A01 (measured)*

## Clock

Clock of the card = SYSCLK / (2 × (DIV + 1)). Change it only while STATUS bit 0 = 0. *derived; DIV = 1 measured*

| For | DIV at SYSCLK 144 MHz | Clock |
|---|---|---|
| starting a card | 179 | 400 kHz |
| cards without high speed (25 MHz) | 2 | 24 MHz |
| cards switched to high speed (50 MHz) | 1 | **36 MHz**, the highest one used *(measured)* |

If SYSCLK is changed, DIV and register +0x28 have to be calculated again.

## Switching the controller on

| Step | |
|---|---|
| 1 | pins, see above |
| 2 | STATUS = 0xFFFF |
| 3 | if STATUS bit 0 and CONTROL bit 11 are both 1, a transfer is still open: COMMAND = 0x40, wait until its bit 6 = 0 |
| 4 | +0x1C = 0, CONTROL = 0x020002B3 (512 bytes, 400 kHz), ARGUMENT = 0, COMMAND = 0, STATUS = 0xFFFF |
| 5 | +0x24 = 3, +0x28 = 219 |
| 6 | CONTROL bit 11 = 1, so 0x02000AB3 |

*derived*

Switching off to save power: wait for STATUS bit 0 = 0, clear CONTROL bit 11. The card keeps its state. To go on: steps 5 and 6. *derived*

## Sending a command

| Step | |
|---|---|
| 1 | wait until STATUS bit 0 = 0 |
| 2 | STATUS = 0xFFFF |
| 3 | ARGUMENT |
| 4 | COMMAND = value from the table + 0x80 |
| 5a | answer 1, 3, 6, 7: wait until STATUS bit 6 = 1, read ANSWER once |
| 5b | answer 2: four times: wait until bit 6 = 1, read ANSWER. The first word contains bits 127:96, the last one bits 31:0 with checksum and end bit |
| 5c | answer 0: nothing, step 1 of the next command waits |
| 6 | if one of the STATUS bits 4, 5, 9 is 1 during a wait or after it: error, stop waiting |

*derived; the content of ANSWER is measured with a real card, the checksums of CSD and CID fit*

| Command | Value | | Command | Value |
|---|---|---|---|---|
| CMD0 | 0x0000 | | CMD17 read one block | 0x1111 |
| CMD2 | 0x2002 | | CMD18 read several | 0x1512 |
| CMD3 | 0x6003 | | CMD24 write one block | 0x1318 |
| CMD6 (64 bytes of data) | 0x1106 | | CMD25 write several | 0x1719 |
| CMD7 select | 0x7007 | | CMD55 | 0x1037 |
| CMD7 deselect, argument 0 | 0x0007 | | ACMD13 (64 bytes of data) | 0x110D |
| CMD8 | 0x1008 | | ACMD41 | 0x3029 |
| CMD9 | 0x2009 | | ACMD51 (8 bytes of data) | 0x1133 |
| CMD12 | 0x100C | | 74 clocks | 0x0800, **without** 0x80 |
| CMD13 | 0x100D | | stop | 0x0040, **without** 0x80 |

*derived. Others follow the same pattern, for example CMD16 = 0x1010; the original does not use them.*

**Command finished** (needed for the 74 clocks and for commands with data): wait until STATUS bit 2 = 1 **or bit 0 = 0**, then look at the error bits 4, 5, 9. The original accepts both, so a program that insists on
bit 2 could wait in vain. *derived; bit 2 = 1 is measured after CMD13 and CMD18, not after the 74 clocks*

**74 clocks:** steps 1 and 2, COMMAND = 0x800, wait until the command is finished.

## Starting a card

Everything up to step 10 runs at 400 kHz. *derived, order of the original*

| Step | | Result |
|---|---|---|
| 1 | 74 clocks, CMD0, 74 clocks, CMD0, 74 clocks | |
| 2 | CMD8 with 0x1AA | answer 0x1AA: new card. No answer: old card or no card |
| 3 | CMD55 with 0, then ACMD41 with 0x40200000 (new card) or 0x00200000 (old card). Again and again until bit 31 of the answer = 1, up to 1 s | bit 30 = 1: block addresses |
| 4 | CMD2, CMD3 | address of the card = bits 31:16 |
| 5 | CMD7 select | |
| 6 | block length 8, CMD55, ACMD51, receive 2 words | bits 3:0 of the first byte = version |
| 7 | version 2 or higher: block length 64, CMD6 with 0x00FFFF01, receive 16 words | byte 13 bit 1 = 1: high speed is possible |
| 8 | if so: CMD6 with 0x80FFFF01, receive 16 words | the card is now in high speed |
| 9 | CMD7 deselect, wait 1 ms, CMD9 | capacity, and the highest clock in bits 7:0 of the first word: 0x32 = 25 MHz, 0x5A = 50 MHz |
| 10 | set the clock, CMD7 select, block length 512 | ready |

- From step 5 on the argument of CMD7, CMD9, CMD13 and CMD55 is the address of the card in bits 31:16.
- No card is there if both CMD8 and CMD55 get no answer. Then give up at once; the original goes on trying and needs more than a second.
- Receiving the few words of steps 6 to 8: see [reading without DMA](#without-dma). It is what the original does, too.
- If anything after step 4 fails, the original tries steps 5 to 10 a second time without high speed (steps 7 and 8). Starting again from step 1 without them is the safer way *(own recommendation)*.
- Old cards of 2 GB may use blocks of 1024 bytes on their own; CMD16 with 512 after step 10 makes sure *(general rule, the original does not do it)*.

## Reading

### With DMA

| Step | |
|---|---|
| 1 | wait until the card is not busy, see [below](#waits-and-errors) |
| 2 | read RECEIVE; if STATUS bit 7 is still 1, read it again (removes old data) |
| 3 | CMD17 (one block) or CMD18 (several), argument = number of the block, for cards with byte addresses × 512 |
| 4 | wait until the command is finished, [see above](#sending-a-command). Do not read ANSWER |
| 5 | DMA from 0xC0260004 to RAM, 128 words for each block, see [DMA](#dma) |
| 6 | wait for the end of the DMA |
| 7 | CMD17: wait until STATUS bit 0 = 0. Check bit 10 = 0 |
| 8 | only CMD18: COMMAND = 0x40, wait until its bit 6 = 0, then CMD12 |

*derived. In step 7 the original only waits for STATUS bit 8, which is 1 all the time while reading. Waiting for bit 0 is our own addition: the checksum of the last block arrives after its
data.*

- The DMA is started after the command, and that is early enough: while nobody takes the data the controller stops the clock of the card. *measured: an open CMD18 waits for any length of time
  with one word in RECEIVE*
- For the same reason one open CMD18 can be read with several DMA runs, one after the other. *derived*
- The original does not read the answer of commands with data. It stays in ANSWER *(measured)* and does not disturb the next command *(derived)*. Reading it is allowed, too *(guess)*.

### Without DMA

Steps 1 to 4 as above. Then for each word: wait until STATUS bit 7 = 1, read RECEIVE. Then steps 7 and 8. *derived: the original reads 8 and 64 bytes this way; for 512 bytes it contains the same way, but
only for MMC cards*

## Writing

| Step | |
|---|---|
| 1 | wait until the card is not busy |
| 2 | CMD24 (one block) or CMD25 (several), argument as for reading |
| 3 | wait until the command is finished, [see above](#sending-a-command) |
| 4 | DMA from RAM to 0xC0260000, 128 words for each block |
| 5 | wait for the end of the DMA |
| 6 | wait until STATUS bit 8 = 1. CMD24: also wait until bit 0 = 0, 500 ms at most, then go on in any case. Check bit 10 = 0 |
| 7 | only CMD25: COMMAND = 0x40, wait until its bit 6 = 0, then CMD12 |
| 8 | wait until the card is not busy: now the data are safe |

*derived. For single blocks the original does step 8 only before the next command, and in step 6 it does not wait for bit 0. That is our own addition: the card confirms a block only after its
checksum, and step 8 clears STATUS, so an error has to be looked for before.*

**Without DMA:** instead of steps 4 and 5 for each word: wait until STATUS bit 8 = 1, write SEND. *guess: the original never does this*

## Waits and errors

**Wait until the card is not busy:** repeat { 74 clocks, then look at STATUS bit 1 } until it is 0. The bit only changes while the clock runs, so looking at it alone is not enough.
If the 74 clocks themselves fail because STATUS bit 0 stays 1, that also only means "still busy": go on until the whole time is over. *derived*

| Wait | Time limit of the original |
|---|---|
| STATUS bit 0 = 0 | 4.8 ms |
| short answer, bit 6 | 5.3 ms |
| long answer, each word | 4.8 ms |
| 74 clocks, bit 2 | 0.8 ms |
| command with data finished, bit 2 | 115 ms reading, 2.7 ms writing |
| data word by the CPU, bit 7 | 91 ms |
| STATUS bit 8 at the end | 2.7 ms |
| COMMAND bit 6 = 0 after 0x40 | 9.6 ms reading, 2.7 ms writing |
| card not busy before a transfer | 2.5 s |
| card not busy after CMD12 | 750 ms |

*derived*

After an error: COMMAND = 0x40, wait, CMD12, wait until not busy, try again. If that fails too: switch the controller on again and start the card again. *own recommendation, built from the steps
above*

## Is a card in the slot?

There is no pin for it. The original asks the card. *derived*

| Situation | What it does |
|---|---|
| no card so far | complete start of a card, again and again |
| start successful | waits another 100 ms before the card is used (contacts) |
| card in use | from time to time CMD13. The card is there if an answer comes and its bits 12:9 = 4 |

Our own `card_present()` can therefore not be a simple look at a register, unless STATUS bit 12 turns out to be one (see [below](#still-to-be-measured)). A pulled card is noticed by the missing
answer.

## DMA

This chapter contains everything that the card needs. The same block for all other purposes (sound, pictures): [system.md](system.md#dma).

Block 0xD0300000. One block for all purposes: memory to memory, memory to device, device to memory. **Four channels**, n = 0 to 3, each at 0x40 × n. *measured: addresses for more channels exist
in the scheme, but nothing answers there*

| Offset | Bits |
|---|---|
| +0x00 | control, see below |
| +0x04 | source address, a multiple of the unit. RAM at 0x00000000 and at 0x20000000 both work; the addresses past the cache (0x80000000 and up) have not been seen here |
| +0x08 | target address, same rules. Shows the current position while it runs and the end address afterwards *(measured)* |
| +0x0C | count in units, 24 bits. Counts down to 0 *(measured)* |
| +0x10 | 0. (Bits 9:0 = width of a line for copying rectangles, not needed here) |
| +0x14 | 0 |
| +0x18 | bits 11:4 = time limit, unit unknown, 0 = none. Write the whole register, for example 0xFF0 |

Control:

| Bits | |
|---|---|
| 0 | start |
| 1 | read: 1 = running *(measured)* |
| 2, 14 | 1 = wait for the requests of a device |
| 3 | interrupt at the end *(guess)*. Always 1, also in the boot ROM, which only looks at the flag |
| 8 | always 1, meaning unknown |
| 6, 10 | 1 = the target is a device, its address stays the same |
| 7, 11 | 1 = the source is a device, its address stays the same. Bit 7 alone: source is one word in memory, for filling |
| 9 | reset of the channel: write 0x200 alone, reads 0 afterwards |
| 13:12 | unit: 0 = 1 byte, 1 = 2 bytes, 2 = 4 bytes |
| 17:16 | units at once: 0 = 1, 1 = 4, 2 = 8. The count has to be a multiple of it |

*derived if not marked*

| Common register | |
|---|---|
| 0xD03001F0 | 0 (only for rectangles) |
| 0xD03001F4 | bits 4n+3:4n = bits 3:0 of the request number of channel n |
| 0xD03001F8 | bit 8 + n = bit 4 of the request number of channel n. Bit 0 = 1 always (set once at the start; purpose unknown) |
| 0xD03001FC | bit n = channel n has finished, bit 4 + n = ended by the time limit (then bit n is set as well). Write 1 to clear. Bit 8 + n = channel n is running *(measured)* |

Values for control:

| Use | Control | Request number |
|---|---|---|
| card to RAM, source 0xC0260004 | 0x2698D | 24 |
| RAM to card, target 0xC0260000 | 0x2654D | 24 |
| RAM to RAM or flash window to RAM, 4-byte units, count a multiple of 8 | 0x22109 | none |
| the same, count a multiple of 4 / any count | 0x12109 / 0x2109 | none |

*Number 24 measured (0xD03001F4 = 0x765432A8, 0xD03001F8 = 0x101 for channel 0), 0x22109 is also what the boot ROM uses, the rest derived.*

One transfer with channel n:

| Step | |
|---|---|
| 1 | control = 0x200; write bits n and 4 + n to 0xD03001FC |
| 2 | source, target, count, +0x10 = 0, +0x14 = 0, +0x18 |
| 3 | request number, if a device takes part |
| 4 | cache, see [system.md](system.md#cache). RAM is the source: 0xFF000010 = 1 in write-through mode (a precaution, the original does nothing here), else write the range back. RAM is the target: forget the range. Buffers have to start at a multiple of 16 and be a multiple of 16 long, and nobody may touch them until the end |
| 5 | control = value from the table |
| 6 | wait until bit n in 0xD03001FC = 1: by looking at it, as the boot ROM does, or with interrupt 56 |
| 7 | bit 4 + n = 1: error |
| 8 | write bit n to 0xD03001FC, control = 0x200 |

*derived; step 6 without interrupt is proven by the boot ROM*

- **A copy from RAM to RAM or out of the flash window must not be broken off,** or the card gets no DMA any more: [system.md](system.md#dma). Breaking off a transfer of the card is harmless. *measured*
- All channels share interrupt number 56 (see [system.md](system.md)). It is active until the flags are cleared. *derived; its mask bit is open in the running camera (measured)*
- Once at the start of the firmware: step 1 for all channels, 0xD03001F0 = 0, 0xD03001F4 = 0x76543210, 0xD03001F8 = 1. *derived*
- **If the card is pulled out** no more requests come and the DMA never finishes on its own. The original relies on the time limit in +0x18: 0x400 for fewer than 256 blocks, 4 × blocks up to 1000
  blocks, else 0xFF0. Because its unit is unknown, use a time limit of our own as well, then control = 0x200. *derived*

Other request numbers, for later use. *derived; 10 and 15 measured*

| Number | Device register | Number | Device register |
|---|---|---|---|
| 0, 1 | 0xC0060000 out, in | 12 | second card controller 0xC0250000 / 0xC0250004 |
| 2, 3 | serial port 0xC0070000 out, in | 13 | 0xC00D0010 (converter) |
| 6, 7 | SPI port 0: 0xC0090008 out, 0xC0090010 in | 14 to 21 | 0xC0200004, 0xC0200014, 0xC0210004, 0xC0210014, 0xC0220004, 0xC0220014, 0xC0230004, 0xC0230014 |
| 8, 9 | SPI port 1: 0xC00A0008 out, 0xC00A0010 in | 24 | card controller 0xC0260000 / 0xC0260004 |
| 10, 11 | sound output 0xC00E0004, 0xC00E0024 | | |

## For a model on the PC

What the controller does in answer to the program. "Sure" says how well it is known.

| The program does | The controller | Sure |
|---|---|---|
| nothing | STATUS = 0x1104 after a finished command (bits 12, 8, 2), 0x1100 after clearing | *measured / derived* |
| STATUS = 0xFFFF | clears bits 2, 3, 4, 5, 9, 10, 13. Bits 0, 1, 7, 8, 12 show a state and stay | *guess, but it has to work like this for the order above* |
| never reads an answer (commands with data) | it stays in ANSWER with bit 6 = 1, and is gone at the latest when the next command starts | *derived: otherwise the original would read old answers; after a CMD13 ANSWER is empty (measured)* |
| COMMAND + 0x80, no data | bit 0 = 1 at once. At the end bit 2 = 1, bit 0 = 0 and, with an answer, bit 6 = 1. Duration: 100 to 250 clocks of the card | *derived* |
| reads ANSWER | value, then bit 6 = 0. Long answer: bit 6 = 1 again for the next word, four in all | *measured / derived* |
| reads COMMAND | last value without bit 7 | *measured* |
| command with data from the card | after the answer bit 2 = 1, bit 0 stays 1. Then bit 7 = 1 for each word until it is read. After the last block of a CMD17 (also CMD6, ACMD13, ACMD51): bit 0 = 0 | *measured for CMD18, else derived* |
| CMD18 or CMD25 is open | bit 0 = 1 until COMMAND = 0x40. Snapshot of an open CMD18: STATUS = 0x118F, COMMAND = 0x1512 | *measured* |
| COMMAND = 0x40 | bit 6 of COMMAND reads 1 for a short time, then 0. STATUS bit 0 = 0. An old word may stay in RECEIVE with bit 7 = 1, that is why step 2 of reading exists | *derived* |
| COMMAND = 0x800 | bit 0 = 1; after 74 clocks bit 2 = 1, bit 0 = 0, and bit 1 = 1 if the card is busy | *derived* |
| writes a block | bit 8 = 1 whenever a word can be taken. After the last word the card is busy for some ms: bit 1 | *derived* |
| DMA with request 24 | moves words as if the CPU read RECEIVE or wrote SEND. At the end: count = 0, target = end address, flag in 0xD03001FC | *measured (end values)* |

**No card in the slot:**

| The program does | The controller | Sure |
|---|---|---|
| 74 clocks, CMD0, CMD7 deselect (no answer expected) | the same as with a card: bit 2 = 1, bit 0 = 0. Bit 1 = 0, because D0 has a pull-up | *derived* |
| command with an answer | bit 6 never becomes 1. What else happens is **not known**: probably bit 4 = 1 and bit 0 = 0 after a while, but it is also possible that nothing comes and bit 0 stays 1 | *guess* |

So a model should be able to do both, and a driver has to pass both: it ends on an error bit **or** after its own 5.3 ms, and it uses step 3 of [switching on](#switching-the-controller-on)
if bit 0 stays 1 after that.

Answers of a real card (SDHC, 16 GB) for the model. *measured, if not marked; read out of the memory of the camera, without the serial number*

| Command | Answer |
|---|---|
| CMD8 | 0x000001AA *(general protocol)* |
| ACMD41 | 0xC0FF8000 when ready. Before that bit 31 = 0 *(general protocol)* |
| CMD2 | four words, any content |
| CMD3 | 0x0007 in bits 31:16 |
| CMD9 | 0x400E005A, 0x5B590000, 0x751F7F80, 0x0A4000DB after the switch to high speed: 30703616 blocks, 50 MHz |
| CMD6 | byte 13 = 0x03 *(derived: the card has switched to 50 MHz)* |
| ACMD51 | `02 35 80 03 01 00 00 00` |
| ACMD13 | `00 00 00 00 04 00 00 00 04 00 90 01 00 AA 1F 00`, then 48 × `00` |
| CMD13, CMD17, CMD18, CMD24, CMD25 | 0x00000900 (state 4, ready) *(measured for CMD18)* |

Worth a complaint of the model: a command or a new clock while bit 0 = 1; a clock above 400 kHz before step 10; a data command with the wrong block length; a DMA count that does not match the
blocks or is no multiple of 8; a buffer that is not aligned to 16 bytes; a CMD18 or CMD25 that is never stopped; a block number beyond the end.

## Still to be measured

| What | How |
|---|---|
| STATUS without a card, above all bit 12 | read 0xC0260014 in the running original with and without a card |
| Which error bit comes without a card, and after what time | send CMD8 without a card, read STATUS every 0.1 ms |
| Does bit 0 go back to 0 after an error? | same test |
| Reading 512 bytes by the CPU | first real test: start of the card, CMD17 block 0 at 400 kHz, the last two bytes are `55 AA` |
| End of a CMD24 | read STATUS again and again after the DMA: when do bits 0, 1, 3 change? |
| Is the last block of a CMD25 complete if 0x40 follows directly after bit 8 = 1? | write several blocks, read them back |
| Writing by the CPU with bit 8 | only if somebody needs it |
| Unit of the DMA time limit | start a DMA from the card without a command, measure the time until bit 4 + n |
| Which clock gate bits belong to the card controller and the DMA | clear them one by one in a test program |
| 4 data lines | only when one line works, and only by **reading**, so that the camera does not drive the unknown pins: prepare IOC13 to IOC15 like D0, CMD55 + ACMD6 (0x1006) with 2, CONTROL bit 8 = 1, read a block and compare it. It would be four times as fast |
| IOD9 | follow the line on the board first. The original never sets it to 1, so nobody knows what else depends on it |
