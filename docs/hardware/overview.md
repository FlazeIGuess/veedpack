# Overview of the camera

Everything that is built into the "Video Projector Camera", model 211737, on one page: the parts, what the chip can do, all addresses, interrupts, DMA requests and pins, how a picture travels, how fast
everything is, and what nobody knows yet. How to use a unit is described on its own page; the tables here lead there. How to write programs: [programming guide](../programming/README.md).

[The parts](#the-parts) · [Block diagram](#block-diagram) · [The chip](#the-chip) · [What the chip does not have](#what-the-chip-does-not-have) · [Address map](#address-map) · [Interrupts](#interrupts) ·
[DMA requests](#dma-requests) · [Pins](#pins) · [Clocks](#clocks) · [The way of a picture](#the-way-of-a-picture) · [The way of sound](#the-way-of-sound) · [How fast it is](#how-fast-it-is) · [Still unknown](#still-unknown)

**How sure is it?** As on all pages of this reference: *measured* = seen on the running camera, *derived* = follows from how the hardware is driven, *guess*. In a table without such a mark in the row
the linked page has it.

## The parts

| Part | Type | Connected to the chip through | Page |
|---|---|---|---|
| Chip | Generalplus **GPCV2247F**: processor, 8 MB of RAM and all units | | [below](#the-chip), [system.md](system.md) |
| Flash chip | PUYA **P25D64SH**, 8 MB, id `85 60 17`. Contains the firmware, the settings and some photos | controller of its own, pins 0x30 to 0x35. Looks like memory at 0x30000000 | [flash.md](flash.md) |
| Screen | 240 × 320 dots, 65536 colours, mounted sideways, so the picture is 320 × 240. Controller NV3030A (*derived*) | 8 data lines, pins 0x00 to 0x07, and three control lines, 0x11 to 0x13. Its pulse for tearing-free pictures (TE) is external interrupt 0 | [display.md](display.md) |
| Light of the screen | on or off | pin 0x25 | [display.md](display.md#light-lamp-off-and-on) |
| Projector | throws the picture of the same screen onto the wall. It has a lamp of its own, which is on or off and cannot be dimmed (*measured*) | pin 0x26 | [display.md](display.md#light-lamp-off-and-on) |
| Image sensor | SOI **JX-H63P**, 1280 × 720 dots, 10 bits each, 25 pictures per second | pictures over MIPI with one data lane, orders over I²C (address 0x40), pins 0x14 and 0x15. Clock 24 MHz from pin 0x3C, chosen with pin 0x24 | [camera.md](camera.md) |
| Memory card | SD, SDHC, SDXC | controller 1, one data line: pins 0x3A, 0x3B, 0x3D | [card.md](card.md) |
| Speaker | one, with an amplifier. No switch for the amplifier is known | sound output of the chip, pins of its own | [sound.md](sound.md) |
| Microphone | one | analog input of the chip, pins of its own | [sound.md](sound.md) |
| Six keys | OK, PROJECTOR, LEFT, RIGHT, SHUTTER and POWER | the first five share line 1 of the analog converter, each has its own voltage. POWER has an input of its own, bit 0 of 0xD0000068 | [power.md](power.md#keys) |
| LED | one, on or off | pin 0x27 | [system.md](system.md#on-this-board) |
| Battery | its voltage is seen on the same line as the keys. The charger works without the program | line 1 of the analog converter | [power.md](power.md#battery) |
| USB-C | the camera is a device, never a host. High speed (480 Mbit/s) | unit of its own, pins of its own | [usb.md](usb.md) |
| Clock and alarm | a counter with 32768 Hz inside of the chip that runs on while the camera is off | slow bus inside of the chip | [power.md](power.md#always-on-part) |

The amplifier, the charger and the parts for the supply have not been identified. Nothing depends on them: no program can switch them (*derived*).

## Block diagram

```
 outside                             the chip GPCV2247F
 ───────                             ──────────────────────────────────────────────────────────────────────────
 image sensor ═══ MIPI, 1 lane ════> MIPI receiver ─> front end ─> colour processor ─> scaler 1 ──────>┐
 JX-H63P      <── I²C 0, 24 MHz ──── I²C 0, sensor clock                                               │
                                                                                                       │
 screen       <══ 8 data lines ═════ display block <───────────────────────────────────────────────────┤
 240 x 320    ─── TE ──────────────> external interrupt 0            rotator, a quarter turn <────────>│
                                                                                                       │
 light, lamp, LED <── 3 pins ─────── ports A to E                    JPEG 0 and JPEG 1 <──────────────>│
                                                                     scaler 0 <───────────────────────>│
 memory card  <══ clock, CMD, D0 ══> card controller 1 <──┐                                            │
 speaker      <── amplifier ──────── sound output <───────┤                                           RAM
 microphone   ─────────────────────> analog part, receiver┴───────── DMA, 4 channels <────────────────>│ 8 MB
                                                                                                       │
 flash chip   <══ 6 pins ══════════> flash controller, window 0x30000000 ─────────┐                    │
 USB-C        <════════════════════> USB device with DMA of its own <─────────────│───────────────────>│
                                                                                  v                    │
 5 keys, battery ── 1 line ────────> converter, line 1               ARM7TDMI ── cache 16 KB <────────>┘
 POWER        ── input of its own ─> system block: clock, supply,    144 MHz     code and data
                                     watchdog, clock gates
                                     always on: counter 32768 Hz     boot ROM 32 KB, inner RAM, timers,
                                     with alarm, spare bytes         interrupt controller
```

Everything meets in the RAM. The units on the right side of the middle column fetch and write the RAM themselves; for card, sound and microphone the DMA does it. The processor looks at the same RAM through its
cache, and the units do not know that cache. That is the most important trap of this chip, see [system.md](system.md#cache).

## The chip

| | | |
|---|---|---|
| Processor | ARM7TDMI, architecture ARMv4T, ARM and Thumb code | *in use* |
| Clock | 144 MHz for processor, RAM and units; 13.5 + 4.5 × N MHz can be set | *144 measured, formula derived* |
| Cache | 16 KB for code and data together, 4 ways, lines of 16 bytes, write-through with a write buffer | *on: measured, the rest derived* |
| RAM | 8 MB, DDR. Programs run from address 0 | *size measured, kind derived* |
| RAM inside of the chip | at least 8 KB at 0xF8000000, at least 32 bytes at 0xF8400000. The boot ROM uses them; afterwards they are free | *8 KB measured* |
| Boot ROM | 32 KB. Loads the program from the flash chip, or waits for a PC on USB | *measured* |
| Interrupts | controller with 64 numbers for IRQ; four of them could use FIQ. 3 external inputs | *derived* |
| Timers | 8 with 16 bits, 3 slow time bases, a clock with seconds, minutes and hours, a watchdog | *derived, timers 0, 3 and 4 and watchdog in use* |
| Always on | counter with 48 bits at 32768 Hz, alarm, 16 spare bytes | *derived, counter in use* |
| DMA | 4 channels: RAM, flash window and units; fills memory, copies rectangles | *in use except rectangles* |
| Image sensors | 2 MIPI receivers (one in use), parallel inputs, one colour processor: white balance, gamma, colour matrix, noise, edges, statistics for exposure and white balance | [camera-isp.md](camera-isp.md) |
| Pictures | 2 scalers with cropping and conversion of formats, 2 JPEG units for packing and unpacking, 1 rotator, 1 display block that sends pictures to the panel | [scaler.md](scaler.md), [jpeg.md](jpeg.md), [display.md](display.md) |
| Sound | output with 2 channels of 16 bits and a volume control, analog input with adjustable gain, 3 more sound units | [sound.md](sound.md) |
| Memory cards | 2 controllers for 1 or 4 data lines, one in use | [card.md](card.md) |
| Flash chip | controller that shows the chip as memory and sends single commands | [flash.md](flash.md) |
| USB | device, high speed; drive and webcam are possible at least | [usb.md](usb.md) |
| Converter | 12 bits, 8 lines | [power.md](power.md#converter) |
| Other ports | 2 serial ports, 2 SPI, 2 I²C (one for the image sensor); all others are not used on this board | [system.md](system.md#which-unit-uses-which-pin) |
| Pins | 5 ports, A to E, with up to 16 pins each | [below](#pins) |

There is no public manual for this chip. All that is known stands on these pages.

## What the chip does not have

| It does not have | So a program has to |
|---|---|
| floating point | calculate with integers. A sine from a table, 65536 = 1.0 and the like, see `src/ui/maths.c` |
| a division instruction | call a function for it (`src/kernel/fast.S`; the compiler does that by itself). In the inner loop of a picture use shifts and multiplications instead |
| a cache that knows what the units do | empty the write buffer before a unit reads, and forget the range before the processor reads what a unit has written, see [system.md](system.md#cache) |
| memory protection, as far as is known | be careful: a wrong pointer can overwrite everything, and reading a register of a unit whose clock is off can stop the whole chip ([boot-rom.md](boot-rom.md#usb-rescue-mode)) |
| single bytes at any place | read and write words at multiples of 4 and half words at multiples of 2. An ARM7TDMI does not stop at a word at another address, it reads something wrong |
| an instruction for sleeping | run in a loop when there is nothing to do. No register that stops the processor was found either (*derived*). To save power switch off light, lamp and sensor |
| a reset line for the screen | send the complete start sequence after every start (*derived*) |
| a pin that says "a card has been put in" | ask from time to time (*derived*) |
| a second program that helps when the first one hangs | feed the watchdog, but only if the program is still all right |

## Address map

All registers have 32 bits and are read and written with 32 bits. Unit numbers count from 0.

| Address | Size | | | Page |
|---|---|---|---|---|
| 0x00000000 | 8 MB | RAM, through the cache | *measured* | [system.md](system.md#memory-map) |
| 0x20000000 | 8 MB | the same RAM once more, through the cache. The boot ROM uses it. The cache takes both for different memory, so use only one of them | *derived* | |
| 0x30000000 | 8 MB | flash chip, only for reading, through the cache; for DMA, too | *measured* | [flash.md](flash.md#reading-through-the-window) |
| 0x80000000 | 8 MB | RAM past the cache | *guess* | [system.md](system.md#still-to-be-measured) |
| 0xB0000000 | 8 MB | flash chip past the cache | *derived* | [flash.md](flash.md#reading-through-the-window) |
| **0xC0000000** | 5 × 0x20 | pins, ports A to E | *measured* | [system.md](system.md#pins) |
| 0xC0000108, 0xC000010C | | which unit uses which pins | *measured* | [system.md](system.md#which-unit-uses-which-pin) |
| 0xC0000114 | | debug port, bit 0 = 0 gives its pins back | *derived* | |
| 0xC0000110, 0xC000017C | | interrupt when a pin changes; not used | *derived* | |
| 0xC0000124, 0xC0000130 | | unknown | | |
| 0xC0000140 | | strap pins, read by the boot ROM | *derived* | [boot-rom.md](boot-rom.md) |
| 0xC0010000 | | flash controller | *measured* | [flash.md](flash.md#registers-base-0xc0010000) |
| 0xC0020000 | 8 × 0x20 | timers 0 to 7 | *measured* | [system.md](system.md#timers) |
| 0xC0030000 | 3 × 4 | time bases A, B, C | *derived* | [system.md](system.md#timers) |
| 0xC0040000 | | clock with seconds, minutes, hours | *measured* | [power.md](power.md#clock-unit-optional) |
| 0xC0050000 | | slow bus to the always-on part: clock, alarm, spare bytes | *derived, in use* | [power.md](power.md#always-on-part) |
| 0xC0060000, 0xC0070000 | | serial ports 0 and 1; not used | *derived* | |
| 0xC0090000, 0xC00A0000 | | SPI 0 and 1; not used | *derived* | |
| 0xC00B0000 | | I²C 0, image sensor | *derived, in use* | [camera.md](camera.md#serial-bus-to-the-sensor) |
| 0xC00C0000 | | I²C 1; not used | *derived* | |
| 0xC00D0000 | | converter for keys and battery | *measured* | [power.md](power.md#converter) |
| 0xC00D0040 | 0x40 | analog part of the microphone | *measured* | [sound.md](sound.md#microphone-registers) |
| 0xC00E0000 | | sound output | *measured* | [sound.md](sound.md#speaker-registers) |
| 0xC0150000 | | values written at the factory of the chip | *measured* | [power.md](power.md#values-fixed-in-the-chip) |
| 0xC01B0000 | | unknown; the boot ROM writes 0 | *derived* | |
| 0xC0200000 | | sound unit 0, receives the microphone | *measured* | [sound.md](sound.md#microphone-registers) |
| 0xC0210000, 0xC0220000, 0xC0230000 | | sound units 1 to 3; not used | *derived* | |
| 0xC0240000 | | rotator | *measured* | [display.md](display.md#rotator) |
| 0xC0250000 | | card controller 0; not used | *guess* | |
| 0xC0260000 | | **card controller 1**, the slot of this camera | *measured* | [card.md](card.md#registers-base-0xc0260000) |
| **0xD0000000** | 0x100 | system block: clock, clock gates, supply, POWER key | *measured* | [system.md](system.md#system-block-0xd0000000) |
| 0xD0000028, 0xD000002C, 0xD0000088, 0xD000008C | | watchdog | *measured* | [system.md](system.md#watchdog) |
| 0xD0100000 | | interrupt controller; +0x20: external interrupts | *measured* | [system.md](system.md#exceptions-and-interrupts) |
| 0xD0200080 to 0xD02000EC | | who gets the RAM first | *measured* | [system.md](system.md#bus-priorities) |
| 0xD0200300 | | RAM controller | *derived* | [boot-rom.md](boot-rom.md#ram-controller) |
| 0xD0300000 | 4 × 0x40 | DMA, channels 0 to 3; 0xD03001F0 to 0xD03001FC for all | *measured* | [system.md](system.md#dma) |
| 0xD0400000 | | JPEG 1 | *measured* | [jpeg.md](jpeg.md#registers) |
| 0xD0500000 | | display block | *measured* | [display.md](display.md#display-block) |
| 0xD0500238, 0xD050023C, 0xD0500240 | | first input for image sensors | *measured* | [scaler.md](scaler.md#sensor-input-units) |
| 0xD0500244 | | clock for the image sensor | *measured* | [camera.md](camera.md#sensor-clock) |
| 0xD0500404, 0xD0500408, 0xD050040C | | second input for image sensors | *derived* | [scaler.md](scaler.md#sensor-input-units) |
| 0xD0700000 | | JPEG 0 | *measured* | [jpeg.md](jpeg.md#registers) |
| 0xD0800000 | 0x600 | colour processor | *measured* | [camera-isp.md](camera-isp.md) |
| 0xD0800600 | | its front end: window | *measured* | [camera-isp.md](camera-isp.md#front-end) |
| 0xD0800800 | | its tables | *derived* | [camera-isp.md](camera-isp.md) |
| 0xD0F00000 | | MIPI receiver of the image sensor | *measured* | [camera.md](camera.md#mipi-receiver) |
| 0xD1000000 | | second MIPI receiver; not used | *derived* | |
| 0xD1100000 | 0x5A0 | USB device | *measured* | [usb.md](usb.md#registers) |
| 0xD1300000 | 0x100 | scaler 0, RAM to RAM | *measured* | [scaler.md](scaler.md) |
| 0xD1400000 | 0x100 | scaler 1, camera to RAM; without a live picture also RAM to RAM | *measured* | [scaler.md](scaler.md) |
| **0xF0000000** | 32 KB | boot ROM; repeats every 0x8000 | *measured* | [boot-rom.md](boot-rom.md) |
| 0xF7000000 | | tags of the cache, only for tests | *derived* | [system.md](system.md#cache) |
| 0xF8000000 | at least 8 KB | RAM inside of the chip | *measured* | [system.md](system.md#memory-map) |
| 0xF8400000 | at least 32 bytes | small RAM; 0xF840001C to 0xF840001E tell how the camera was started | *derived* | [system.md](system.md#state-at-the-first-instruction) |
| 0xF8500000 | | nowhere: what a unit writes there disappears. For units that have to write but shall not | *derived, in use* | [camera-isp.md](camera-isp.md#switching-on) |
| 0xFF000000 | | cache controller | *measured* | [system.md](system.md#cache) |

How VeedPack divides the RAM and the flash chip: [design.md](../design.md).

## Interrupts

Number n is read from 0xD0100028. Its mask bit (1 = blocked): numbers 1 to 0x20 in 0xD0100054, bit 0x20 − n; numbers 0x21 to 0x40 in 0xD0100030, bit 0x40 − n. How to handle them:
[system.md](system.md#exceptions-and-interrupts), [own-driver.md](../programming/own-driver.md#interrupts).

| No. | Unit | In VeedPack | | No. | Unit | In VeedPack |
|---|---|---|---|---|---|---|
| 0x0E | I²C 1 | | | 0x28 | I²C 0 **°** | |
| 0x0F | second sensor input | | | 0x29 | timer 3 | |
| 0x11 | clock: second, minute, hour **°** | | | 0x2A | timer 2 | free, see [fade.c](../../examples/fade.c) |
| 0x13 | time base C | | | 0x2C | colour processor and front end **°** | camera.c |
| 0x14 | time base B | | | 0x2F | converter, automatic mode **°** | |
| 0x15 | external interrupt 2 | | | 0x30 | MIPI receiver **°** | |
| 0x16 | external interrupt 1 | | | 0x31 | timer 1 | |
| 0x17 | timer 7 | | | 0x32 | timer 4 | |
| 0x18 | timer 6 | | | 0x34 | JPEG 1 **°** | picture.c, unpacking |
| 0x1B | second MIPI receiver | | | 0x35 | USB device **°** | |
| 0x1C | timer 5 | | | 0x37 | JPEG 0 | picture.c, packing |
| 0x1F | scaler 1 **°** | camera.c | | 0x38 | DMA, all four channels **°** | dma.c |
| 0x20 | scaler 0 **°** | picture.c | | 0x39 | timer 0 **°** | kernel, 1000 times per second |
| 0x21 | clock: alarm, regular signal | | | 0x3A | first sensor input | |
| 0x22 | time base A | | | 0x3B | display block: picture is sent **°** | lcd.c |
| 0x23 | always-on part: alarm **°** | | | 0x3D | converter, single conversion **°** | |
| 0x26 | external interrupt 0: TE of the screen **°** | lcd.c | | 0x3E | sound output, right **°** | |
| 0x27 | a pin has changed | | | 0x3F | sound output, left **°** | |
| | | | | 0x40 | rotator **°** | lcd.c |

*The numbers are derived.* **°** = was open on the running original (*measured*). The interrupt number of the card controllers is unknown; it is not needed, the DMA tells when the data are there.
Never seen in use: 1 to 0x0D, 0x10, 0x12, 0x19, 0x1A, 0x1D, 0x1E, 0x24, 0x25, 0x2B, 0x2D, 0x2E, 0x33, 0x36, 0x3C.

## DMA requests

The request tells the DMA when a unit can take or deliver data. The number goes into 0xD03001F4 and 0xD03001F8, see [system.md](system.md#dma).

| No. | Unit | Register | |
|---|---|---|---|
| 0x00, 0x01 | serial port 0, out and in | 0xC0060000 | *derived* |
| 0x02, 0x03 | serial port 1, out and in | 0xC0070000 | *derived* |
| 0x06, 0x07 | SPI 0, out and in | 0xC0090008, 0xC0090010 | *derived* |
| 0x08, 0x09 | SPI 1, out and in | 0xC00A0008, 0xC00A0010 | *derived* |
| **0x0A** | sound output, left; in mono and stereo everything goes through it | 0xC00E0004 | *measured* |
| 0x0B | sound output, right | 0xC00E0024 | *derived* |
| 0x0C | card controller 0, out and in | 0xC0250000, 0xC0250004 | *derived* |
| 0x0D | converter, automatic mode | 0xC00D0010 | *derived* |
| 0x0E, **0x0F** | sound unit 0, out and in. In = microphone | 0xC0200004, 0xC0200014 | *0x0F measured* |
| 0x10 to 0x15 | sound units 1, 2, 3, out and in | the same offsets at 0xC0210000, 0xC0220000, 0xC0230000 | *derived* |
| **0x18** | card controller 1, out and in | 0xC0260000, 0xC0260004 | *measured* |

No request is needed for RAM and flash window. **These units fetch and write the RAM themselves**, without a DMA channel: display block, rotator, both JPEG units, both scalers, colour processor (statistics), USB, and the
flash controller when it sends a page to the chip.

## Pins

Number = port × 16 + bit, port A = 0. So pin 0x26 is bit 6 of port C, called IOC6. Registers of a port: [system.md](system.md#electrical).

| Pin | Name | Connected to | Direction and use | |
|---|---|---|---|---|
| 0x00 to 0x07 | IOA0 to IOA7 | screen, data D0 to D7 | output | *derived, levels fit* |
| 0x10 | IOB0 | meant as the read line of the screen, never used. Reads 0 although it drives 1, so something else holds it | output 1 | *measured* |
| 0x11 | IOB1 | screen, RS: 0 = command, 1 = data | output | *derived, levels fit* |
| 0x12 | IOB2 | screen, CS, active low | output | *derived, levels fit* |
| 0x13 | IOB3 | screen, WR: it takes the byte when the line goes from 0 to 1 | output | *derived, levels fit* |
| 0x14 | IOB4 | image sensor, I²C clock | pull-up, stronger output | *measured* |
| 0x15 | IOB5 | image sensor, I²C data | pull-up, stronger output | *measured* |
| 0x20 | IOC0 | **unknown** | output 0 from the start on, never touched | *derived* |
| 0x24 | IOC4 | image sensor: 1 = the one of this camera, 0 = another one that other models have | output 1 while the camera runs | *derived, 1 measured* |
| **0x25** | IOC5 | light of the screen, 1 = on | output | *measured* |
| **0x26** | IOC6 | lamp of the projector, 1 = on | output | *measured* |
| **0x27** | IOC7 | LED, 1 = on | output | *derived, output measured* |
| 0x2D, 0x2E, 0x2F | IOC13 to IOC15 | card D3, D1, D2: these pins belong to the controller; whether they reach the slot is unknown | not used | *derived* |
| 0x30 to 0x35 | IOD0 to IOD5 | flash chip: 0x30 is CS, 0x33 probably the clock, the others data. **Never touch them** | belong to the flash controller | *CS derived, clock guess* |
| 0x39 | IOD9 | **unknown** | output 0 from the start on, never touched | *derived* |
| 0x3A | IOD10 | card, CMD | pull-up | *measured* |
| 0x3B | IOD11 | card, clock | floating | *measured* |
| 0x3C | IOD12 | image sensor, clock 24 MHz | belongs to the clock output | *measured* |
| 0x3D | IOD13 | card, data D0 | pull-up | *measured* |

| Without a number | |
|---|---|
| TE of the screen | external interrupt 0. Which pin it is, is unknown; it needs no preparation |
| POWER | bit 0 of 0xD0000068, 1 = pressed |
| USB plug | bit 2 of 0xD0000068, 1 = something with 5 V is connected |
| Keys, battery | line 1 of the converter |
| MIPI, USB data, speaker, microphone, crystal | have pins of their own that nobody has to set up |

Other pins were never used on this camera. Do not switch the unknown ones: nobody knows what hangs on them.

## Clocks

| Clock | Calculated from | Usual value | |
|---|---|---|---|
| **SYSCLK**, for processor, RAM and most units | 13.5 MHz + 4.5 MHz × N, N in bits 5:0 of 0xD000005C | N = 29: **144 MHz**, set by the boot ROM. 54 MHz after a reset | *measured, formula derived* |
| Timers | SYSCLK ÷ 2, SYSCLK ÷ 256, or 32768 Hz and parts of it | 72 MHz, 562.5 kHz | *562.5 kHz measured* |
| Flash chip | 2 × SYSCLK ÷ (n + 1), n in bits 13:9 of 0xD000005C | 41.1 MHz after the boot ROM, 24 MHz in operation | *n measured, formula derived* |
| Memory card | SYSCLK ÷ (2 × (d + 1)) | 400 kHz for the start (d = 179), then 24 or 36 MHz (d = 2 or 1) | *measured* |
| Image sensor | fixed | 24 MHz | *derived* |
| MIPI | made by the sensor | 432 Mbit/s = 43.2 million dots per second | *derived* |
| I²C of the sensor | SYSCLK ÷ (2 × (n + 1)), n = 719 | 100 kHz | *derived* |
| Speaker | timer 4, SYSCLK ÷ 4 ÷ rate = 36 000 000 ÷ rate counts | 2250 counts for 16 kHz | *measured* |
| Microphone | SYSCLK ÷ 64 ÷ (v + 1), v in bits 9:0 of 0xD0000070 | v = 140: 15957 samples per second for "16 kHz" | *measured* |
| Bus of the screen | probably SYSCLK ÷ 3 | 48 MHz | *guess* |
| Always-on part | crystal | 32768 Hz | *derived* |

All of them except sensor, MIPI and always-on part follow SYSCLK. That is why VeedPack never changes it while the camera is working.

## The way of a picture

**From the lens to the screen.** This goes on all the time while the live picture is shown, 25 times per second, and the processor does nothing for it except handing out buffers.

| | Unit | What it does with the picture |
|---|---|---|
| 1 | image sensor | sends 1280 × 720 dots under a colour filter, 10 bits each, line by line, a new picture every 40.000 ms (*measured*) |
| 2 | MIPI receiver | makes dots out of the bits on the data lane |
| 3 | front end | cuts out a window: 960 × 720 from the middle (4:3) or everything (16:9) |
| 4 | colour processor | black level, white balance, gamma, colours, noise, edges. Counts brightness and colours; from that the program calculates the exposure and the gain for the next pictures |
| 5 | scaler 1, first output | 320 × 240 dots in RGB565, 153 600 bytes, into the RAM |
| | scaler 1, second output | the same picture in full size as 4:2:0, 1.5 bytes per dot, into the RAM; only when a photo or a film wants it |
| 6 | processor | effects, words and symbols, drawn into the picture in the RAM. Not needed for a plain picture |
| 7 | rotator | a quarter turn into another buffer, because the panel is mounted sideways |
| 8 | screen, TE | gives a pulse when it is between two pictures of its own. Now the transfer starts, so no picture is torn |
| 9 | display block | fetches the picture from the RAM and sends 153 600 bytes over 8 lines into the memory of the panel. The panel keeps it until the next one comes |

No unit stores a whole picture before step 5; the dots flow through while they arrive.

**To the wall.** The projector shows the same panel. It needs no other picture, only its lamp: pin 0x26 = 1. Light of the screen and lamp may be on at the same time (*derived*).

**Into a photo.**

| | Unit | |
|---|---|---|
| 1 | scaler 1, second output | 960 × 720 as 4:2:0: 1 036 800 bytes in the RAM; 1280 × 720: 1 382 400 bytes |
| 2 | JPEG 0 | packs it, a file of some 100 KB appears in the RAM. The program has written the header before |
| 3 | processor | finds a place on the card (file system) |
| 4 | DMA and card controller | write it |

A **film** is the same 25 times per second, with two large buffers in turn and the sound of the microphone in between.

**From a file to the screen.**

| | Unit | |
|---|---|---|
| 1 | card controller and DMA | bring the file into the RAM, large files in pieces |
| 2 | JPEG 1 | unpacks it into blocks of 32 lines, 2 bytes per dot |
| 3 | scaler 0 | takes one block while the next one is being unpacked, changes the size and makes RGB565. So even a very large photo needs only two blocks of memory |
| 4 | rotator, display block | as above, steps 7 to 9 |

| Layout of a picture | Bytes per dot | Who uses it |
|---|---|---|
| RGB565 | 2 | screen, rotator, everything that the processor draws; result of the scalers |
| 4:2:0 in lines | 1.5 | second output of the camera, source for packing |
| packed 4:2:2 | 2 | result of unpacking, source for scaler 0 |

Where which byte lies: [jpeg.md](jpeg.md#pictures-in-ram). The scalers cannot read RGB565 (*measured: all codes were tried*).

## The way of sound

| | Speaker | Microphone |
|---|---|---|
| 1 | the program calculates or reads samples, 16 bits | analog part with adjustable gain, converter |
| 2 | DMA channel, request 0x0A, paced by the FIFO of 16 samples | receiver 0xC0200000, one sample per word, on one of two channels, [by chance](sound.md#microphone-left-or-right) |
| 3 | sound output, volume 0 to 63, analog, amplifier | DMA channel, request 0x0F |
| 4 | speaker | the program picks the right channel and removes the offset |

Timer 4 is the clock of the speaker, a divider at 0xD0000070 that of the microphone. Both can run at the same time.

## How fast it is

Everything in this table is *measured* on a camera at 144 MHz, nearly all of it with the drivers of VeedPack.

| What | |
|---|---|
| Start of a program in RAM until the screen is ready | 228 ms, most of it waiting for the panel |
| Screen, whole pictures without tearing | 47.9 per second at most |
| Image sensor | a picture every 40.000 ms |
| Camera: `camera_start` | takes 60 ms; the first picture is there 219 ms after it |
| Scaler, 640 × 480 → 320 × 240 | 2.65 ms from packed 4:2:2, 3.43 ms from 4:2:0 in lines; averaging costs nothing |
| Scaler, any size | about 8 to 11 ns for a dot of the source or 9 ns for a dot of the result, whatever is more |
| JPEG, packing 640 × 480 | 2.45 ms (one colour) to 3.37 ms (many details, 59 KB) |
| JPEG, packing 640 × 480 enlarged to 1280 × 960 | 10.9 ms |
| JPEG, unpacking 640 × 480 | 3.85 to 4.65 ms for a 4:2:0 file, 4.83 ms for 4:2:2, 6.97 ms for 4:4:4 |
| Flash chip, reading | 256 KB in 103 ms = 2.5 MB/s |
| Memory card, ready after it was switched on | 175 ms |
| Memory card, reading | 1 MB in 236 ms = 4.4 MB/s; 4.5 MB/s is the limit of one data line with 36 MHz |
| Speaker | 7999, 15999 and 48000 samples per second for 8, 16 and 48 kHz |
| Microphone | 15957 samples per second for 16 kHz |
| USB, rescue mode of the boot ROM | full speed, about 0.9 MB/s |
| USB, original firmware as a drive | high speed, about 5 MB/s |

| Useful to know | |
|---|---|
| Time for one live picture | 40 ms, that is 5.76 million cycles of the processor or 75 cycles for each dot of the screen |
| Bytes of one screen picture | 153 600 |

## Still unknown

Each page ends with a list of open questions and with a way to answer each of them. This is the summary. How to find something out: [finding-out.md](../programming/finding-out.md).

Three programs are ready and only have to be started on a camera: [watch.c](../../examples/watch.c) measures the rotator and the transfer to the screen, [timebase.c](../../examples/timebase.c) the slow time bases, [speed.c](../../examples/speed.c) processor and memory.

| | Unknown | List |
|---|---|---|
| Chip | how long the times of the watchdog are; whether the RAM keeps its content over a restart; which clock gate belongs to which unit; the steps of the start that are not needed; whether 0x80000000 shows the RAM without the cache; unit of the time limit of the DMA; whether the write-back mode of the cache works; the rates of the slow time bases; how many cycles a word out of the RAM costs | [system.md](system.md#still-to-be-measured) |
| Supply | whether the supply stays on during a restart without a key; whether plugging in or the alarm switches the camera on; volts of the battery value; current when off and when running; whether the spare bytes survive | [power.md](power.md#still-to-be-measured) |
| Pins | what 0x10, 0x20 and 0x39 are connected to; which pin TE is; whether the slot has four data lines | [display.md](display.md#to-be-measured-on-the-camera), [card.md](card.md#still-to-be-measured) |
| Screen | how long the rotator and the transfer take; clock of its bus; whether it can sleep; whether command 0x36 can replace the rotator; other directions of the rotator | [display.md](display.md#to-be-measured-on-the-camera) |
| Image sensor | which rows of its start table are needed; 15, 20 and 30 pictures per second; mirroring; when a new exposure becomes visible | [camera.md](camera.md#to-be-measured-on-the-camera) |
| Colour processor | how raw dots are packed; parts of the noise filter; format of the histogram; white things in daylight | [camera-isp.md](camera-isp.md#to-be-measured-on-the-camera) |
| JPEG, scalers | how the decoder writes a grey file without help; up to which width the encoder can make pictures twice as large; some control bits | [jpeg.md](jpeg.md#to-be-measured-on-the-camera), [scaler.md](scaler.md#to-be-measured-on-the-camera) |
| Sound | how the amplifier is switched, if at all; decibels of the gain; automatic gain; highest rate of the microphone | [sound.md](sound.md#still-to-be-measured) |
| Flash chip | how long erasing and writing take; whether two data lines work | [flash.md](flash.md#still-to-be-measured) |
| USB | drive and webcam work; which steps of the start are really needed, and many details | [usb.md](usb.md#still-to-be-measured) |
| Other models | whether cameras with the same number on the box have the same board | |
