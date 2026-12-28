# Hardware reference

What a program has to know about the chip and the board of the camera (model 211737, Generalplus GPCV2247F) to run on it.
The kernel and the drivers of the new firmware are written **only** from these pages.

## How these pages are made

There is no public manual for this chip. So two separate roles are kept apart:

1. **Describing.** Somebody observes the camera and studies how the hardware is driven, and writes down facts about the hardware in their own words: addresses,
   meaning of bits, order of steps, waiting times, values that a part needs.
2. **Writing.** Somebody else, who has not seen the manufacturer's program, writes from these pages everything that has to know the hardware: kernel, drivers, file system, USB, music and films.

Rules for these pages:

- Facts about the hardware only. No listings, no translated functions, no texts, pictures, sounds, tables or names of the manufacturer's program.
- One exception: values that a part needs, for example the [start values of the image sensor](camera.md#starting-the-sensor) and the [start sequence of the screen](display.md#start-sequence).
  They belong to these parts, not to the program, and we know no public data sheet that lists them. The lists shall become as short as possible: whoever finds out on a camera that a value is not needed, please take it out.
- Names of registers and bits are our own.
- Say how sure a statement is: **measured** (seen on the running camera), **derived** (follows from how the hardware is driven), **guess**.
- If two ways lead to the same result, describe what the hardware needs, not how somebody else has solved it.

## Pages

How to write programs for this chip, step by step and with examples: [programming/](../programming/README.md).

| Page | |
|---|---|
| [overview.md](overview.md) | all parts of the camera, the chip, all addresses, interrupts and pins in one place |
| [boot-rom.md](boot-rom.md) | what happens after a start, help over USB when nothing starts any more, RAM controller |
| [system.md](system.md) | memory map, clock, cache, interrupts, timers, DMA, pins, watchdog |
| [power.md](power.md) | switching on and off, charging, battery, keys, clock, alarm |
| [display.md](display.md) | screen, light, projector lamp |
| [flash.md](flash.md) | the chip that contains the firmware, header for the boot ROM |
| [card.md](card.md) | memory card |
| [camera.md](camera.md), [camera-isp.md](camera-isp.md) | image sensor; how its dots become a picture |
| [jpeg.md](jpeg.md), [scaler.md](scaler.md) | packing and unpacking photos; changing the size of pictures |
| [sound.md](sound.md) | speaker and microphone |
| [usb.md](usb.md) | the camera as a drive or a webcam |

What is written there is also built into a model of the camera on the PC: `tests/machine.py` and the files `tests/parts*.py`. The same program runs in the model and on the camera.
If both behave differently, the page and the model are wrong, not the camera.

## Conventions

- All numbers with 0x are hexadecimal. Registers are 32 bits wide and are accessed with 32 bit reads and writes, unless a page says something else.
- `bit 3`, `bits 7:4`: bit 0 is the lowest one. "w1c" = writing a 1 clears the bit.
- SYSCLK is the clock of the processor and of the peripherals: 144 MHz in normal operation.
- Pin numbers: port × 16 + bit, port 0 is A. Pin 0x26 is IOC6.
