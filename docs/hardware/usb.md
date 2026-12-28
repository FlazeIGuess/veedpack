# USB device

[Overview](#overview) · [Shortest way to a drive](#shortest-way-to-a-drive) · [Registers](#registers) · [Switching on](#switching-on) · [Off, computer or charger](#off-computer-or-charger) ·
[Speed](#speed) · [Events](#events) · [Endpoint 0](#endpoint-0) · [Bulk endpoints](#bulk-endpoints) · [The drive](#the-drive) · [The webcam](#the-webcam) ·
[Other endpoints](#other-endpoints) · [Check list](#check-list) · [For a model on the PC](#for-a-model-on-the-pc) · [Still to be measured](#still-to-be-measured)

Only what is special on this chip is described here. USB itself, "bulk only" drives, SCSI and UVC are public standards.

Two programs drive this unit: the **original** (drive and webcam, with interrupts) and the **ROM** (its [rescue mode](boot-rom.md#usb-rescue-mode), without interrupts).
*Both* marks what the two do in exactly the same way: the best kind of *derived*. The registers of the running original were read, see the [check list](#check-list); they agree with this page.
No own program has used the unit yet, except for the start of the rescue mode.

## Overview

| | | |
|---|---|---|
| Unit | 0xD1100000, registers of 32 bits. Device only, no sign of a host mode | *both* |
| Speed | high speed (480 Mbit/s) or full speed (12 Mbit/s), see [Speed](#speed) | *measured* |
| Transceiver | inside the chip, switched by 0xD0000008 bits 15 and 8 | *both; live value measured* |
| Clocks | **no PLL, divider or clock gate is touched.** The original runs with SYSCLK = 144 MHz. All gates are open, see [system.md](system.md#system-block-0xd0000000); which one belongs to USB is unknown | *derived* |
| Pins, regulators | none is touched | *derived from the absence* |
| Interrupt | number 0x35, mask 0xD0100030 bit 11 (1 = blocked), see [system.md](system.md#exceptions-and-interrupts) | *derived; open in all states = measured* |
| DMA | the unit has its own, four channels. The DMA controller of the chip is not involved | *both* |
| Requests | **the unit itself answers all standard requests except GET_DESCRIPTOR** | *both* |
| Endpoints | fixed numbers: 0 control (64 bytes), **1 IN bulk (0x81), 2 OUT bulk (0x02)**, 5 IN isochronous (0x85), 3 IN interrupt (0x83), and [some more](#other-endpoints) | *0x81, 0x02 measured, others derived* |

| Where they differ | ROM: simpler | Original: surely complete |
|---|---|---|
| Work | looks at the flags in a loop | the interrupt clears the flag and passes the event on, one per call; a thread does the rest |
| Transceiver | only bit 8 of 0xD0000008 | bits 8 and 15, and six [adjustment values](#fine-adjustment) |
| After a bus reset | cleans bulk pair 1 | pairs 1 and 2 |
| One DMA | always 512 bytes | up to 16 384 (drive), 204 800 (webcam) |
| Sending by the processor | at most 64 bytes in full speed, 512 in high speed: **correct** | always up to 512: wrong in full speed if there are more than 64 |

Advice: switch on like the original, split packets like the ROM. A loop is enough for a small rescue mode: the unit keeps the computer waiting (NAK) until the program is ready.

## Shortest way to a drive

| Step | |
|---|---|
| 1 | Cable in: 0xD0000068 bit 2 = 1. Wait 100 ms, see [power.md](power.md#usb-plug-and-charging) |
| 2 | [Order for switching on](#order). It ends with LINK bit 31 = 0: the computer sees the camera |
| 3 | From now on look at the flags. Flag A0, bus reset: [clean up](#after-a-bus-reset). Comes once or more often |
| 4 | Flag A2, setup packet: read 8 bytes. GET_DESCRIPTOR: [send it](#endpoint-0). Any other standard request: **do nothing** |
| 5 | Flag A18, configured: [wait for one bulk packet](#the-four-transfers) |
| 6 | A2 again, class request 0xFE (number of drives): send one byte 0 |
| 7 | Flag A7: 31 bytes command. Then data by DMA, 13 bytes status by the processor, wait for the next command, see [The drive](#the-drive) |

## Registers

Names are our own. *derived, most of it both.* `|=` means read, set the bits, write.

| Offset | Name | |
|---|---|---|
| +0x00, +0x04 | DMA1, ADDR1 | [DMA](#dma-of-the-unit) channel 1: bulk pair 1 in both directions, video |
| +0x08 to +0x1C | DMA2, ADDR2 ... DMA4, ADDR4 | channel 2: sound to the computer, channels 3 and 4: bulk pairs 2 and 3 |
| +0x20, +0x24 | TUNE, TUNEDATA | [fine adjustment](#fine-adjustment) of the transceiver |
| +0x80 | LINK | bit 18: 1 = reset the unit, goes back to 0. **Bit 31: 1 = disconnected, 0 = connected** (pull-up). Bits 15:0 are set to 1, unknown why |
| +0x84, +0x88 | ON_B, FLAG_B | enable bits and [flags](#events), group B |
| +0x140 | VFIFO | bit 1: 1, then 0 = empty the video FIFO. Bit 0 = 0 for a drive |
| +0x144 to +0x150 | VHEAD, VSTATE, VTIME, VMODE | video, see [The webcam](#the-webcam). VMODE (+0x150) bit 0 = 0 for a drive |
| +0x160 | OWNER | bit 0: DMA1 sends to 0 = bulk endpoint, 1 = video endpoint |
| +0x174 | ALT | read only: alternate setting of interface n in bits 4n+3 : 4n, kept by the unit |
| +0x330 | BULK | pair 1, bits see below |
| +0x334 | BULK2 | bit 0 = 1 for every transfer (double buffer? *guess*). Bit 2: which buffer holds the packet to be read |
| +0x340, +0x354 | MASK0, DATA0 | endpoint 0: valid bytes, data port |
| +0x348 | SETUP | setup packet: read twice, bytes 0–3, then 4–7 |
| +0x34C | EP0 | endpoint 0, bits see below |
| +0x350 | COUNT0 | endpoint 0, number of bytes: written before sending, read after receiving |
| +0x358 | | bit 2 = 1 while switching on |
| +0x39C, +0x3A0 | | length of a received bulk packet, low byte and high byte, if BULK2 bit 2 = 0 |
| +0x368, +0x36C | | the same if BULK2 bit 2 = 1 |
| +0x370, +0x398 | DATA1, MASK1 | pair 1: data port for both directions, valid bytes |
| +0x3B0 | SET1 | bits 5, 4, 2 = 1. Bit 0: 1 only while the webcam is set up |
| +0x3B4 | MODE | bit 0 = 1. **Bit 4: 1 = only full speed.** Bit 2: 1 only while the webcam is set up |
| +0x3B8 | SPEED | read only, bit 1: 1 = full speed, 0 = high speed. Valid after a bus reset |
| +0x3BC | STALL | bit 0 endpoint 0, bit 1 bulk IN, bit 2 bulk OUT: 1 = answer with STALL. Bits 8, 9, 10: end the stall, start again with DATA0 (*guess*). Bits 12, 13: other endpoints |
| +0x3C0 | SET2 | 1 |
| +0x3F4 | ADDRESS | read only: bits 6:0 = address given by the computer |
| +0x400, +0x404 | FLAG_A, ON_A | group A |
| +0x410, +0x414 | FLAG_D, ON_D | group D |
| +0x420, +0x424 | FLAG_C, ON_C | group C, only for endpoints that a drive does not need |

| Bit | EP0 (+0x34C) | BULK (+0x330) |
|---|---|---|
| 0 | direction of the next packet: 1 = to the computer | 1 while bits 11:8 are changed to 0 |
| 1 | 2:1 not 0 = a setup packet is waiting | set to 0 only when a transfer is aborted |
| 2 | | 1 for every transfer |
| 3 | write 1: the packet is complete, send it | write 1: the received packet has been read, buffer free |
| 4 | 1 = the packet was not sent yet | write 1: the packet is complete, send it |
| 5 | write 1: throw away what was received, buffer free | |
| 6 | 1 = data have been received | |
| 8 | 1 = on. Set for every packet, cleared after its flag | 1 = sending on |
| 9 | | 1 = receiving on. Bits 11:10 are only ever cleared |

The bits with "write 1" are commands. Nobody clears them, so they must go back by themselves.

**Bytes and words:** before *every* access to a data port the mask is written, 0xF for a whole word. The first byte is in bits 7:0. A rest of 1, 2 or 3 bytes is one more word with the mask 1, 3 or 7. *both*

### DMA of the unit

| Bits of DMAn | |
|---|---|
| low bits | length in bytes. At least 18 bits, 204 800 is used. **Counts down to 0** *(derived: the length is only ORed in, and different lengths follow each other)* |
| 27 | 0x08000000 alone is the start value before receiving. Both write it before every command, so the bit is also 1 while data are sent. Meaning unknown |
| 28 | 0 = RAM → computer, 1 = computer → RAM |
| 29, 30 | bit 29 = 1: abort and empty the channel, bit 30 = 1: this is done. Nobody clears bit 29 |
| 31 | 1 = start. Setting it to 0 stops |

| | |
|---|---|
| Bulk | address a multiple of 4, **length a multiple of 512**, also in full speed: the unit cuts the data into packets of 64 or 512 bytes. *both check this* |
| Video | any number of bytes |
| Memory | RAM, and the RAM inside of the chip at 0xF8000000 (the ROM has its buffers there) |
| Cache | sending: if the processor has written the buffer, empty the write buffer first. Receiving: buffer aligned to 16 bytes, forget the range before the processor reads it. See [system.md](system.md#cache) |

## Switching on

### Order

Several writes in one row: from left to right. The same in both programs, except where noted.

| Step | What | |
|---|---|---|
| 1 | 0xD0000008 bit 8 = 0, then bit 15 = 0 | transceiver on. ROM: only bit 8 |
| 2 | wait 10 ms | only in one of two places of the original, never in the ROM. Costs nothing |
| 3 | LINK \|= 0x00040000, wait until bit 18 = 0 | reset |
| 4 | LINK \|= 0x80000000 | stay disconnected |
| 5 | VFIFO bit 1 = 1, then 0 | |
| 6 | DMA1 bit 31 = 0, bit 29 = 1, wait until bit 30 = 1, DMA1 = 0x08000000 | |
| 7 | SET1 \|= 4 · ON_B = 0 · SET2 = 1 · SET1 \|= 0x34 · MODE \|= 1 | |
| 8 | MODE bit 4 = 0 or 1 | [speed](#speed) |
| 9 | EP0 = 0x20 · STALL = 0x3700 · COUNT0 = 0 · BULK \|= 4 · +0x358 \|= 4 | |
| 10 | FLAG_B = 0xFFFFFFFF · ON_B = 0x0F000000 | ROM: 0x0D000000, see [Events](#events) |
| 11 | FLAG_A = 0xFFFFFFFF · ON_A = 0 · ON_A = 0x00070005 | |
| 12 | LINK \|= 0x0000FFFF · SET2 \|= 1 | |
| 13 | bit 0 = 0 in VFIFO, VMODE, OWNER | |
| 14 | FLAG_D = 0xFFFFFFFF · ON_D = 0 · ON_D \|= 0x303 | |
| 15 | BULK = 0 · BULK2 = 0 · SET1 bit 0 = 0 | |
| 16 | **LINK bit 31 = 0** | **connected.** Have everything ready: the first request can come some 100 ms later |
| 17 | [fine adjustment](#fine-adjustment) | only the original |
| 18 | install the handler, open interrupt 0x35 | only the original. Flags that came before are kept |

### Fine adjustment

Six registers of 8 bits inside the transceiver, written by the original after each connecting, in this order. *derived; what they do is unknown*

| Register | 0x01 | 0x0C | 0x0E | 0x15 | 0x16 | 0x18 |
|---|---|---|---|---|---|---|
| Value | 0x3B | 0x83 | 0x79 | 0x0C | 0x00 | 0x05 |

Write: TUNEDATA = register << 8 | value, TUNE = 7, wait until TUNE bit 0 = 0.
Read: TUNEDATA = register << 8, TUNE = 5, wait until TUNE bit 0 = 0, the value is in TUNEDATA bits 7:0.
(TUNE: bit 0 = start, bit 1 = write, from bit 2 on the number of the part, always 1.)

## Off, computer or charger

| What | How | |
|---|---|---|
| Is a cable there? | 0xD0000068 bit 2, look regularly. The unit has no known flag for it | *measured* |
| Computer or charger? | connect and wait for the first setup packet (A2): computer; the original disconnects at once then. None within 2 s: charger. The ROM takes the first bus reset (A0) as the sign | *derived* |
| Disconnect | LINK bit 31 = 1. To come back as another device wait before connecting again; our test programs wait 400 ms | *derived* |
| Off | block interrupt 0x35, disconnect, 0xD0000008 bit 8 = 1, then bit 15 = 1 | *derived* |
| On again | the whole [order](#order), with the reset. The original does this after its check for a computer, and then is a drive or a webcam | *derived* |

## Speed

| | | |
|---|---|---|
| Choose | MODE bit 4 before connecting: 0 = high speed if the computer can do it, 1 = **force full speed** | *both* |
| Result | SPEED bit 1 after the bus reset | *both* |
| Change later | not seen. Disconnect and do the whole order again | *derived* |
| The original | asks bit 3 of the always-on register 0x60: 1 = high speed, 0 = only full speed, see [power.md](power.md#always-on-part). Normally 1 | *derived* |
| Normal at a PC | high speed: the packet size in the configuration in RAM is 512, and 5 MB/s are reached. Our own drive reads the card with 3.9 MB/s in pieces of 64 KB (the card alone: 4.4), with 2.6 MB/s in pieces of 4 KB. Our own webcam sends 25 pictures per second in 640 × 480 and in 1280 × 720, none of about 400 damaged | *measured* |
| The ROM | **the [rescue mode](boot-rom.md#usb-rescue-mode) uses full speed**, although its descriptor says USB 2.0. 0.9 MB/s are reached. High speed only if the straps 4:3 are both 1 | *speed measured, straps derived* |
| Descriptors | packet size of both bulk endpoints = 512 or 64 according to SPEED, looked up at every request. Type 7 (other speed) gets the opposite. 64 bytes for endpoint 0 in both speeds | *both* |

## Events

Four groups of flags, each with enable bits at the same positions. The interrupt comes as long as `flag & enable` is not 0 in any group. *derived*

| Rule | |
|---|---|
| clear | write 1 to the flag, only this bit (w1c) |
| order of looking | A, B, C, D; within A: 0, 16, 17, 18, 2, 4, 3, 7, 15, 6. One event per look, the rest follows at the next look. *both* |
| always enabled | A0, A2, A16, A17, A18 (0x00070005) and D0, D1, D8, D9 (0x303) |
| **transfer flags work once** | before a transfer: clear the flag, **then** set the enable bit, **then** start. When it comes: enable bit off, clear the flag. So an old flag cannot be mistaken for a new one |
| shared registers | BULK, EP0, STALL and ON_x are changed by read, change, write. Do it in the handler, or with the interrupt blocked |

| Flag | Event | |
|---|---|---|
| A0 | **bus reset** | [clean up](#after-a-bus-reset) |
| A2 | **setup packet** | only if EP0 bits 2:1 are not 0, else ignore |
| A3 | endpoint 0: packet received | only if EP0 bit 6 = 1, else ignore |
| A4 | endpoint 0: packet sent | only if EP0 bit 4 = 0, else ignore |
| A6 | bulk: packet written by the processor was sent | |
| A7 | bulk: **packet received** | |
| A15 | bulk: **DMA to the computer finished** | |
| B25 | bulk: **DMA from the computer finished** (channel 1) | |
| A18 | **configured**: the unit has done SET_CONFIGURATION | arm the bulk endpoint |
| D8 | the unit has done SET_ADDRESS, see ADDRESS | nothing to do |
| D9 | the unit has done SET_INTERFACE, see ALT | the webcam starts and stops with it |
| D0 | the unit has done another standard request? The original reads SETUP and does nothing | *guess* |
| A16, A17 | suspend? resume? Both programs clear them and do nothing | *guess* |
| A24, A21 | video: DMA finished, FIFO empty | |
| A10, A11 | bulk IN, OUT: the computer has asked in vain? Never enabled | *guess* |
| A14, A20, A22, A23, A25, B29, B30, group C | [other endpoints](#other-endpoints) | |
| A1, A9, A19, D1 | unknown. One of them may be start of frame | *guess* |
| B24, B26, B27 | enabled, but nobody clears them: if they came, the original would hang in its interrupt. So they do not come. Still, an own handler should clear and switch off every flag that it does not know | *derived* |

**Suspend, resume, start of frame:** neither program does anything for them, and the original is used as a drive at a PC without trouble. So: clear A16 and A17, go on. The camera has a battery and need not save power.

### After a bus reset

| Step | What | |
|---|---|---|
| 1 | FLAG_A = 1, then the [prepare step](#the-four-transfers) for BULK | *both* |
| 2 | DMA1 = 0x08000000, bit 29 = 1, wait until bit 30 = 1 | *both* |
| 3 | pair 2: +0x500 bit 0 = 1, bits 10:7 = 0, bit 0 = 0; DMA3 like step 2 | only the original, not needed without pair 2 |
| 4 | ON_A = 0x00070005 | *both* |
| 5 | forget in the program: control transfer, command, data, "configured" | |

Nothing else is written again: MODE, STALL, SET1, SET2, ON_B, ON_D, the fine adjustment and the connection stay. The bulk endpoint is armed at A18, not earlier.

## Endpoint 0

64 bytes in both speeds. All steps *both*. **Setup packet** (A2): clear the flag, check EP0 bits 2:1, read SETUP twice, also for requests that are ignored.
The reading may come later: the original does it in a thread, long after the flag was cleared.

| Step | Send one packet, 0 to 64 bytes | Wait for one packet, data or status |
|---|---|---|
| 1 | EP0 \|= 1 · COUNT0 = 0 | EP0 \|= 0x20 · EP0 bit 0 = 0 |
| 2 | each word: MASK0, write DATA0. Then COUNT0 = number of bytes. Not for length 0 | |
| 3 | FLAG_A = 0x10 · ON_A \|= 0x10 | FLAG_A = 8 · ON_A \|= 8 |
| 4 | EP0 \|= 0x108 | EP0 \|= 0x100 |
| 5 | A4: ON_A bit 4 = 0 · FLAG_A = 0x10 · EP0 bit 8 = 0 | A3: ON_A bit 3 = 0 · FLAG_A = 8 · EP0 bit 8 = 0 |
| 6 | | if it was data: length = COUNT0, each word: MASK0, read DATA0. Then EP0 \|= 0x20 |

| Transfer | Order |
|---|---|
| data to the computer | packets of 64, the next one at each A4, never more than wLength. If the length is a multiple of 64 and smaller than wLength: one packet of length 0 at the end. After the last A4 wait for one packet (status) |
| data from the computer | wait for one packet, A3, read, until wLength is there. Then send a packet of length 0 (status) |
| no data | do it, send a packet of length 0 |
| not supported | STALL \|= 1. Nobody takes it back, so the next setup packet ends it (*derived*) |
| a new A2 in the middle | forget the old transfer, start with the new one |

**Who answers what:**

| Request | Who | The program |
|---|---|---|
| GET_DESCRIPTOR: 1 device, 2 configuration, 3 string, 6 qualifier, 7 other speed | program | sends it |
| GET_DESCRIPTOR: other types, unknown strings (Windows asks for string 0xEE) | program | stall. The original sends rubbish for unknown strings |
| SET_ADDRESS | **unit** | nothing, no delay to care about |
| SET_CONFIGURATION | **unit** | A18: arm the bulk endpoint. **No status packet** |
| SET_INTERFACE | **unit** | D9: look at ALT |
| GET_STATUS, SET_FEATURE, CLEAR_FEATURE (also: end of a stall), GET_CONFIGURATION, GET_INTERFACE | **unit** | nothing |
| class requests | program | drive: 0xFE and 0xFF, see [The drive](#the-drive). Webcam: see [there](#the-webcam) |
| vendor requests, unknown class requests | program | stall. The original ignores vendor requests |

*derived: neither program answers these standard requests, not even with a status packet, and still the original works at the PC.*
Whether A2 also comes for them is unknown. So be ready for it and stay silent: a packet or a stall for a request that the unit answers itself would get in the way.
There is no tight timing: the computer waits up to some seconds.

## Bulk endpoints

Pair 1: endpoint 1 to the computer, endpoint 2 from the computer. Packets of 512 bytes (high speed) or 64 (full speed). FIFO sizes are unknown, at least one packet of 512 each; receiving probably has two buffers (two length registers).

### The four transfers

**Prepare step:** BULK bit 0 = 1, then BULK bits 11:8 = 0, then BULK bit 0 = 0, three separate writes. It does not empty the FIFO: a received packet is read after it.

| Step | Receive one packet | Receive with DMA | Send one packet by the processor | Send with DMA |
|---|---|---|---|---|
| for | commands, length not known before | multiple of 512, exactly what the computer will send | 1 byte up to one packet | multiple of 512 |
| 1 | prepare step | prepare step | prepare step | prepare step |
| 2 | DMA1 = 0x08000000 | DMA1 = 0x08000000, bit 29 = 1, wait until bit 30 = 1 | | OWNER bit 0 = 0 |
| 3 | BULK2 \|= 1 · BULK \|= 4 | BULK \|= 4 · BULK2 \|= 1 | BULK \|= 4 · BULK2 \|= 1 · BULK \|= 0x100 | BULK \|= 4 · BULK \|= 0x100 · BULK2 \|= 1 |
| 4 | | ADDR1 = address · DMA1 \|= length · DMA1 \|= 0x10000000 | each word: MASK1, write DATA1 | ADDR1 = address · DMA1 \|= length · DMA1 bit 28 = 0 |
| 5 | FLAG_A = 0x80 · ON_A \|= 0x80 | FLAG_B = 0x02000000 · ON_B \|= 0x02000000 | FLAG_A = 0x40 · ON_A \|= 0x40 | FLAG_A = 0x8000 · ON_A \|= 0x8000 |
| 6 | BULK \|= 0x200 | DMA1 \|= 0x80000000, **then** BULK \|= 0x200 | BULK \|= 0x10 | DMA1 \|= 0x80000000 |
| 7 | **A7** | **B25** | **A6** | **A15** |
| 8 | ON_A bit 7 = 0 · FLAG_A = 0x80 | FLAG_B = 0x02000000 · ON_B bit 25 = 0 | ON_A bit 6 = 0 · FLAG_A = 0x40 | ON_A bit 15 = 0 · FLAG_A = 0x8000 |
| 9 | BULK bits 9:8 = 0 | the same | the same | the same |
| 10 | length (+0x39C or +0x368, see [Registers](#registers)) · prepare step · each word: MASK1, read DATA1 · BULK \|= 8 | | | |

All four are *both*. The order inside of steps 3 and 8 differs from column to column, as in the two programs; whether it matters is unknown. What to know:

- **Receive one packet** is only used for the 31 bytes of a command. If data follow, their first packet may already wait in the second buffer. Nothing has to be done for that. *derived*
- **Receive with DMA:** BULK bit 3 is not written. A short packet in the middle never happens in the two programs, so what it does is unknown.
- **Send by the processor:** the masks tell the length, there is no other register for it. Bulk packets of length 0 are never sent.
- **Send with DMA:** the length field must be 0 before step 4. After an abort do step 2 of "Receive with DMA" first. After A15 both programs start the next transfer at once; whether the last packet is at the computer by then is unknown. So do not let a stall follow a DMA directly, it could cut off that packet: send the last packet by the processor and wait for A6.

### Stall, toggles, abort

| What | How | |
|---|---|---|
| stall | STALL \|= 2 sending, \|= 4 receiving, \|= 6 both | *both* |
| end of the stall | the computer sends CLEAR_FEATURE, the unit does the rest. The program writes nothing | *derived* |
| the same from the program | STALL \|= 0x600, used only for the reset request of a drive | *both* |
| data toggles | kept by the unit, also after SET_CONFIGURATION | *derived* |
| abort | sending: prepare step, DMA1 = 0x08000000, bit 29 = 1, wait until bit 30 = 1. Receiving: BULK \|= 4, bit 1 = 0, DMA1 bit 29 = 1, wait until bit 30 = 1 | *derived, the second from an unused function* |

A waiting DMA gives no sign if the computer gives up. The way out is always A0 (bus reset) or the reset request, so handle both at any time.

## The drive

Both present: class 8, 6, 0x50; endpoints 0x81 and 0x02; self powered, 100 mA; blocks of 512 bytes. Vendor id, product id, serial number and strings: an own firmware needs own ones.

| Step | Data to the computer | Data from the computer |
|---|---|---|
| 1 | [receive one packet](#the-four-transfers), 31 bytes | the same |
| 2 | read the first piece from the card into buffer 1 | receive the first piece with DMA into buffer 1 |
| 3 | **at the same time:** send buffer 1 with DMA, read the next piece from the card into buffer 2. Then swap | **at the same time:** receive into buffer 2, write buffer 1 to the card. Then swap |
| 4 | after the last piece: 13 bytes status by the processor, A6 | the same |
| 5 | wait for the next command | the same |

| | | |
|---|---|---|
| Buffers and pieces | original: 2 × **16 384 bytes**, aligned to 16, the last piece smaller (multiple of 512). ROM: 2 × 512 | *derived* |
| Waiting for the card | the unit answers NAK meanwhile, so it may take its time. The original does all of this in a thread | *derived* |
| Short answers (18, 36 bytes and so on) | by the processor in one packet, then the status | *both* |
| Error, or fewer data than the computer wants | stall endpoint 1 and write the status at once. It goes out after the computer has ended the stall | *both* |
| Data that cannot be taken | stall endpoint 2, send the status. **Not recommended**, see below | *both* |
| Wrong command block | stall both, wait for the reset request. Checked: 31 bytes, signature, drive number, command length 1 to 16 | *both* |
| Class request 0xFE (wValue 0, wLength 1) | one byte: highest drive number, 0 for one drive | *both* |
| Class request 0xFF (wValue 0, wLength 0) | STALL \|= 0x600, wait for a command, status packet of length 0 | *both* |
| Largest request | not limited by the unit | *derived* |
| Speed | 5 MB/s between PC and RAM with requests of 32 KB. The [card](card.md#overview) gives 4.5 MB/s at most, so the card is the limit. The drive of VeedPack reads 4.2 MB/s from the card in pieces of 64 KB, 3.1 MB/s in pieces of 4 KB | *measured* |

**Data that nobody wants: take them and throw them away.** After a stall of endpoint 2 the unit may still contain a packet that came before the stall, and the program would take it for the next command. VeedPack receives everything that
was announced, forgets it, and says in the status how much was missing. In the other direction it fills up with zeros, and stalls endpoint 1 only if there is nothing at all to send.

## The webcam

What the original presents: *derived*

| | |
|---|---|
| Device class | 0xEF, 2, 1 with one interface association over 2 interfaces. No sound |
| Interface 0, control | UVC 1.00, clock 6 MHz. Camera terminal → selector → processing unit (only brightness) → output. Interrupt endpoint 3 IN, 64 bytes, interval 32: never sends anything |
| Interface 1, video | endpoint 5 IN, isochronous, asynchronous, interval 1. Setting 0: no endpoint; 1: 256; 2: 512; 3: **1024 bytes** (changed to 512 in full speed) |
| Format | one: MJPEG, 1280 × 720, 30 pictures per second (333 333 × 100 ns). Largest picture 1 843 200 bytes |
| Probe and commit | format 1, picture size 1, 333 333, largest payload 1024 (high speed) or 512 (full speed) |
| Class requests | 0x81 to 0x87 (current, minimum, maximum, step, length, info, default), 0x01 (set: data from the computer) |
| Start and stop | D9: ALT bits 7:4 not 0 = start the pictures, 0 = stop |
| Packet size | no register is written when the setting changes, so the unit knows the sizes itself. Keep endpoint 5 and the numbers of the settings as they are (*guess*) |

**Switching on:** the [order](#order) with these changes: steps 2 and 4 to 6 are replaced by MODE |= 4, SET1 |= 1. Step 9: STALL |= 0x700.
Step 13 is replaced by +0x28 = 0x80030100, VMODE = 1, VHEAD = 0xC, VTIME = 3, +0x200 = 4. Step 14: ON_D = 0x300. Step 15: only SET1 bit 0 = 0, then MODE bit 2 = 0. *derived*

**Sending a picture:** a complete JPEG file in RAM **in one piece**. The unit cuts it into packets and puts the 12 byte header of UVC in front of each. *derived; the meaning of the bits is a guess*

| Step | |
|---|---|
| 1 | wait until VSTATE bit 1 = 0 (end mark of the last picture is out), with a limit |
| 2 | VFIFO bit 1 = 1, then 0 · VSTATE = 1 (new picture: changes the picture bit in the headers) · OWNER bit 0 = 1 |
| 3 | ADDR1 = address · DMA1 \|= length in bytes · DMA1 bit 28 = 0 · FLAG_A = 0x01000000 · ON_A \|= 0x01000000 · DMA1 \|= 0x80000000 |
| 4 | A24: ON_A bit 24 = 0, clear the flag. FLAG_A = 0x00200000, wait until A21 = 1: FIFO empty. Needs a limit, because nothing comes if the computer has stopped |
| 5 | VSTATE = 2: end of the picture |

| | |
|---|---|
| Registers | VHEAD (+0x144) = length of the header. VSTATE = +0x148. VTIME (+0x14C) bits 1:0 = send both time stamps, bit 2: still picture? VMODE (+0x150) bit 0 = with headers |
| Abort | VFIFO bit 1 = 1, then 0. DMA1 bit 31 = 0, bit 29 = 1, wait until bit 30 = 1 |
| Buffers | 3 × 204 800 bytes: one is sent, one is filled. File header 624 bytes, the rest from the [JPEG unit](jpeg.md#films-and-large-photos), quality 40 |
| Limit | (1024 − 12) bytes every 125 µs = 8.1 MB/s, 270 KB per picture at 30 per second. Full speed: 0.5 MB/s. But the drive gets only 5 MB/s out of the RAM (*measured*), and this is the same DMA, so better count on 200 KB per picture |
| Really sent | the sensor gives [25 pictures per second](camera.md#frame-timing). With about 70 KB each it is 2 MB/s. *guess from the films* |

**Three things that go wrong easily:**

- The computer may choose another setting while a picture is being prepared. So look at D9 with interrupts off right before the start of the DMA: if it is set, do not start.
- Clear A21 in the interrupt of A24, or before the start of the DMA, but not later in the thread: the FIFO may be empty long before the thread runs again. Then it waits for an A21 that has been there already, until its limit.
- After a new setting no picture of the old size may go out, not even one that was finished before.

*VeedPack as a webcam at a PC with Windows (measured): 640 × 480 with 33 KB per picture, 1280 × 720 with 107 KB and 320 × 240 with 9 KB, each 25 pictures per second, none damaged, one size directly after the other. The first picture comes 0.1 to 0.5 s after the start. From the start of the DMA to the empty FIFO a picture of 8 KB needs 2.6 ms, one of 34 KB 5.9 ms and one of 109 KB 15.4 ms, so about 7 MB/s; A21 never was late.*

## Other endpoints

In the original, but never used, so nothing is proven. *derived / guess*

| | Control | Data, mask | Length | Finished |
|---|---|---|---|---|
| Interrupt IN 1, probably endpoint 3 | +0x374 | +0x37C, +0x380 | 64 | A14 |
| Interrupt IN 2 and 3 | +0x100, +0x180 | +0x108, +0x10C; +0x188, +0x18C | 32; 8 | A20; A22 |
| Bulk pair 2 | +0x500, +0x504 | +0x51C, +0x520 | +0x514, +0x518 or +0x50C, +0x510 | C0, C4, C5, B29 |
| Bulk pair 3 | +0x550, +0x554 | +0x56C, +0x570 | +0x564, +0x568 or +0x55C, +0x560 | C6, C10, C11, B30 |
| Sound to the computer | +0x1C0 (bits 0, 3 on; bit 7 = 1, 0 empties) | +0x1CC, +0x1D0; DMA2 | | A23, A25 |
| Sound from the computer | +0x580 bit 0, +0x584 (bit 0 on; bit 3 = 1, 0 empties) | +0x590; DMA1 | +0x588 bits 8:0 | C12 to C14, B25 |

Interrupt endpoints: write the data with masks, enable the flag, clear it, control |= 9. Pair 2 works like pair 1, but its "on" bits are 7 (sending) and 8 (receiving).

## Check list

Measured with the cable in:

| Register | USB drive | Home, photo, video | |
|---|---|---|---|
| 0xD0000008 | 0x00000000 | 0x00000019 | bits 15 and 8 = 0: transceiver on |
| 0xD0000068 | 0x24 | 0x24 | bit 2: plugged in |
| 0xD0100030 | 0xDBFDE650 | 0xDAECE650 | bit 11 = 0: interrupt open |

The unit itself, read while the original was a drive at a PC with high speed. The values were asked for over this same connection, so a command was just being answered. *Measured; all other offsets
from +0x000 to +0x59F read 0, the data ports were left out*

| Offset | Value | |
|---|---|---|
| +0x000, +0x004 | 0x08000000, address of a buffer | DMA1 idle, ADDR1 |
| +0x010, +0x018 | 0x48000000, 0x08000000 | DMA3: bit 30 is still set from the abort, DMA4 idle |
| +0x020, +0x024 | 0x04, 0x1805 | the last [adjustment](#fine-adjustment): register 0x18 = 5. So it is really done |
| +0x028 | 0x00543210 | never written |
| +0x080 | 0x7100FFFF | LINK: connected; bits 30:28 and 24 are set by the unit |
| +0x084 | 0x0D070005 | ON_B. Reads the enable bits of group A, too. Bit 25 is 0 here: it is only on while the program waits for the end of a receiving DMA |
| +0x088, +0x08C | 0x00080E02, 0x00080400 | FLAG_B, reads the flags of group A, too; the next one is never used |
| +0x100 | 1 | never written |
| +0x148, +0x14C | 0x80, 8 | video, never used in this state |
| +0x15C | 0xFD5FFFF3 | never written |
| +0x168, +0x16C | 0xA6, 0x0E | change between two readings, perhaps the number of the frame (*guess*) |
| +0x180, +0x1C0, +0x1CC, +0x200 | 1, 1, 0x6A108400, 0x1D | never written |
| +0x334 | 5 | BULK2: bit 0, and the second buffer was the last one |
| +0x340, +0x344 | 3, 6 | MASK0: the last piece had 2 bytes; the other one unknown |
| +0x34C | 0xC0 | EP0: bit 6, bit 7 unknown |
| +0x374, +0x398 | 1, 7 | unknown; MASK1 |
| +0x3B0 | 0x3C | SET1: 0x34 as written, bit 3 comes from the unit |
| +0x3B4, +0x3B8, +0x3C0 | 1, 0x60, 1 | MODE, SPEED: bit 1 = 0 = high speed, SET2 |
| +0x3C8 | 0xFF | never written |
| +0x3F4 | 0xB9 | ADDRESS: 0x39; bit 7 = 1 is probably "configured" (*guess*) |
| +0x400, +0x404, +0x408 | 0x00080E02, 0x00070005, 0x00080400 | FLAG_A, ON_A exactly as written, the third one is never used |
| +0x410, +0x414 | 0x2080, 0x303 | FLAG_D, ON_D exactly as written |

Start values after a reset are unknown. Offsets that are not named on this page are never touched by the two programs: leave them alone.
Do not read the ports +0x348, +0x354, +0x370, +0x51C, +0x56C, +0x590 for a dump: it takes data away.

## For a model on the PC

| The program or the computer does | The unit | Sure |
|---|---|---|
| LINK bit 18 = 1 | all registers get their start values, the bit goes back to 0 | *derived* |
| TUNE bit 0 = 1 | the bit goes back to 0. After a read the value is in TUNEDATA | *derived* |
| DMAn bit 29 = 1 | stops, length = 0, bit 30 = 1 | *derived* |
| LINK bit 31 from 1 to 0, transceiver on | after some 100 ms bus reset: ADDRESS = 0, ALT = 0, SPEED bit 1 = MODE bit 4, A0 = 1. A PC often resets twice | *derived* |
| writes FLAG_x | the written 1 bits become 0, nothing else. Interrupt 0x35 as long as any flag & enable is left | *derived* |
| setup packet: GET_DESCRIPTOR, class, vendor | STALL bit 0 = 0, EP0 bits 2:1 not 0, A2 = 1. After both reads of SETUP bits 2:1 = 0 | *derived / guess* |
| other standard requests | answered at once. SET_CONFIGURATION: A18; SET_ADDRESS: ADDRESS, D8; SET_INTERFACE: ALT, D9; others D0 | *derived / D0 guess* |
| computer wants data from endpoint 0 | NAK until EP0 bits 8 and 3 are written. Then COUNT0 bytes; EP0 bit 4 = 1 until they are out, then A4 | *derived* |
| computer sends data to endpoint 0 | NAK until EP0 bit 8 = 1 with bit 0 = 0. Then COUNT0, EP0 bit 6 = 1, A3. Writing EP0 bit 5 clears bit 6. For length 0 (status) try both: bit 6 = 1 and 0 | *derived / guess* |
| computer sends a bulk packet | BULK bit 9 = 0 or both buffers full: NAK. Else into the next buffer, length into its registers, BULK2 bit 2 = this buffer, A7 | *derived* |
| BULK bit 3 = 1 | buffer free, BULK2 bit 2 points to the other one | *derived* |
| DMA1 started with bit 28 = 1, BULK bit 9 = 1 | packets go to RAM, also one that was already waiting. Length counts down; at 0 bit 31 = 0, B25 = 1 | *derived* |
| DMA1 started with bit 28 = 0 | OWNER 0: packets of 512 or 64 from endpoint 1; at the end length = 0, bit 31 = 0, A15 = 1. OWNER 1: video, then A24, A21 | *derived* |
| DATA1 written, BULK bit 4 = 1 | one packet, as long as the masks say, then A6 = 1 | *derived* |
| STALL bit 1 or 2 = 1 | STALL to the computer until CLEAR_FEATURE for this endpoint: bit = 0, toggle = 0. Data written meanwhile wait | *derived* |

Worth a complaint of the model: a bulk DMA with a length that is no multiple of 512 or an address that is no multiple of 4; a start with an old length in DMAn; a data port without a mask before it;
more bytes than a packet holds; a flag enabled before it was cleared; an answer to a request that the unit answers itself; bulk armed before A18; a receive buffer that is not aligned to 16 bytes.

What a PC does with a drive: reset, device descriptor (64 bytes wanted, 18 given), reset, SET_ADDRESS, device descriptor, configuration (first 9 bytes, then all), strings, qualifier, SET_CONFIGURATION, 0xFE, commands.
A test should also end a stall, reset in the middle of a DMA and send a wrong command block.

## Still to be measured

| What | How |
|---|---|
| Are the fine adjustment, bit 15 and the 10 ms needed? | first own start after a real cold start (not after the original): once with everything, then leave out one after the other. Repeat with a long cable |
| Does A2 come for requests that the unit answers itself? What is D0? | write every flag and every setup packet into a list in RAM while the PC connects, show it on the screen |
| A16, A17, A1, A9, A19; EP0 bit 6 after a status packet. In the running camera EP0 was 0xC0 (*measured*), so bit 6 seems to be 1 after it: A3 has to handle a packet of length 0, too | the same list, reading FLAG_A in a loop: PC to sleep, awake, cable out. A flag that comes 1000 or 8000 times per second is start of frame |
| Length field, bits 27, 29, 30 | read DMA1 before the start, during a transfer and after A15 and B25 |
| Largest length of a DMA | send 64 KB, 256 KB, 1 MB, compare with a test tool |
| Short packet while a DMA waits | a test tool announces 1024 bytes and sends 100. Which flags come, what is left in DMA1? |
| Two buffers? | arm, let the PC send 3 packets, read nothing: how many are accepted? |
| Is A15 "sent" or "in the FIFO"? | disconnect directly after A15: is the last packet there? |
| Shortest disconnect that the PC notices | 400, 200, 100, 50 ms |
| Which clock gate belongs to USB. Not the two of the image sensor: the drive works while they are closed (*measured*) | last of all: clear one gate after the other while the PC reads |
| Headers and time stamps of the video | record the webcam of the original with a USB recorder on the PC |
