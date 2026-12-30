# Design

VeedPack 0.1.0-beta is a complete firmware for the "Video Projector Camera" 211737, written from zero. It contains no code, no icons, no texts
and no sounds of the manufacturer's program. What the hardware needs, start values of the sensor and the screen included, is described in [hardware/](hardware/README.md). Kernel and drivers are written from
those pages only, without looking at the manufacturer's program; everything above them (screens, effects, file formats, updates) is our own design.

## Goals

1. **Nothing is lost:** the original firmware is saved and the copy is checked before VeedPack is installed. Who does not want that has to say so.
2. **Cannot be bricked by an update:** an update never touches the part that is running or the part that can repair.
3. **The way back is always open:** any other firmware for this camera, also a copy of the original one, can be written from the card. Nothing of ours stays in the chip.
4. **Honest pictures:** a photo or a film never has more dots than the sensor has given, and the camera shows how many that are.
5. Everything the original can do except its games and its colour filters, and the things people wanted: effects, projector while filming, programs from the card.
6. Small, readable, tested code. One person can understand all of it.

## The parts

```
boot ROM of the chip            fixed, cannot be changed; starts the flash chip or, if that is empty, waits for help over USB
  └ recovery (128 KB)           our first program. Starts the system. With a held key, or if the system is damaged: repair and install menu
      └ system                  the firmware itself, in one of two slots
          ├ kernel              threads, time, interrupts, memory
          ├ drivers             everything that touches registers
          ├ services            files, pictures, sound, settings
          └ programs            home, camera, video, album, music, tools, settings, programs from the card
```

Recovery and system are built from the same kernel and driver sources.

## Flash chip (8 MB)

| Offset | Size | |
|---|---|---|
| 0x000000 | 0x020000 | header for the boot ROM, at 0x100 our own head, from 0x200 on the recovery |
| 0x020000 | 0x1F0000 | slot A |
| 0x210000 | 0x1F0000 | slot B |
| 0x400000 | 0x010000 | not used |
| 0x410000 | 0x010000 | settings: 16 blocks of 4 KB, written in turn |
| 0x420000 | 0x3E0000 | internal store for photos without a card |

A slot starts with a head of 64 bytes: `VPSYSTEM`, format, size and CRC-32 of the program, running number, name of the version, number of the oldest recovery that this system works with, CRC-32 of the head
itself. The program begins at +0x1000; it runs at address 0 of the RAM. A slot is valid if both sums are right. The recovery starts the valid slot with the highest number.

The recovery has the same head, with `VPRECOVR`, at 0x100. It tells every program of ours **whether the chip is ours:** settings and photos are written only if this head is there. When the recovery runs over
USB while the original is still in the chip, or when the original has just been put back, not one byte is written that nobody has asked for.

- **Every file is read completely before anything is erased,** so that a damaged card is noticed in time.
- **Update:** erase the slot that is not running, write the program, read it back, write the first block with the head last. If the power fails at any moment, the old slot
  still starts. The recovery is replaced only if the new system needs a newer one.
- **A new version that does not start:** a counter in memory that survives a restart is raised by recovery and cleared by the system when it has run for ten seconds.
  After three failed starts recovery uses the other slot, after six it shows its menu.
- **A recovery that does not get through:** it counts its own starts in a spare register of the always-on part, before anything else that could fail. At the sixth start in a row that has led
  neither to the system nor to the menu it only starts the rescue mode of the chip, and a computer can help.
- **Save the chip:** all 8 MB into a file on the card, which is then compared with the chip. A copy never replaces an older one. If the firmware in the chip is not ours, the camera installs
  nothing before there is a copy of it on the card.
- **Replace everything** (the saved original, any other firmware, or VeedPack over another firmware): the camera checks the header, asks, writes everything from 0x20000 on and compares it.
  Only then the first 128 KB are replaced, the first 4 KB last. What the file does not contain is empty afterwards (0xFF): the chip is the file and nothing else. For about two seconds a power failure would leave
  the chip without a valid start; then the boot ROM waits on USB, see [hardware/boot-rom.md](hardware/boot-rom.md). After another firmware has been put back, the clock is "never set" again, our notes in the always-on part
  and in the RAM are cleared, and the camera switches off.

The file for the first installation is an image that starts at offset 0. It consists of complete blocks of 4 KB, because the update function of the original firmware works in such blocks. The update function of the original firmware can write it, but it erases the whole chip first. Therefore a copy of the original can only be
made before that, and `tools/card.py` makes the file for the card only if it has seen a good one: [install.md](install.md).

## RAM (8 MB)

| Address | |
|---|---|
| 0x000000 | exception vectors, program, constants, variables |
| behind it | stacks of the exceptions, heap up to 0x7E0000 |
| 0x7E0000 | used by nobody, except for the [rescue mode](hardware/boot-rom.md): the loader for programs that come over USB runs here |
| 0x7FF000 | 4 KB that nobody clears: counter of starts, reason of the last crash, last lines of the log |

## Kernel

- Threads with fixed priorities, preemptive, one tick = 1 ms. A thread that waits costs nothing. Equal priorities take turns every 10 ms.
- `sem` and `queue` of 32 bit messages, both with a time limit, and `mutex` with priority inheritance; waiting for a mutex has no limit, so nobody keeps one for long.
  `sem_post` and `queue_put` may be called from interrupts.
- One heap. Blocks are aligned to 32 bytes, so that DMA and cache do not disturb each other.
- An exception or `panic()` stops everything, stores the reason in the RAM that survives, shows it on the screen and restarts after some seconds.
- The watchdog of the chip is always on and fed by the tick interrupt. The tick also looks for a thread that has been busy for ten seconds without ever waiting: that ends in `panic()` with its name and place.

## Drivers

They hide every register. Programs never see one. Each driver has one source file, a short interface in `drv.h` and a page in `hardware/`.
Waiting is done with semaphores and interrupts where the hardware has them; every wait has a time limit and an error result.

## Programs

A program is one function that runs in the main thread until the user leaves it, plus a line in a table (name, function). Input comes as events: key, card, USB, battery, clock.
Pictures are drawn into a buffer of 320 × 240 dots (RGB565) and handed over with `lcd_show`.

Keys mean the same everywhere: LEFT and RIGHT move, OK opens or confirms, POWER goes back, SHUTTER takes a picture, PROJECTOR held switches the lamp.

## Code

- C11 without a library, ARM state, clang. `make.py` builds everything; no other tools than Python and clang.
- Short functions, plain names, comments that explain why. English everywhere.
- No dynamic memory in drivers after the start. No floating point.
- Everything that does not touch hardware (files, pictures, sound formats, drawing) can also be compiled and tested on the PC.
- `tests/` contains a model of the camera in which the same image runs that is written to the chip.

## Steps

| | | |
|---|---|---|
| 1 | base | start, kernel, clock, pins, keys, battery, screen, lamp, home page |
| 2 | storage | flash chip, card, file system, recovery, update, way back; from here on it can be installed |
| 3 | live picture | sensor, effects, projector |
| 4 | photos | taking, album, internal store |
| 5 | sound and video | speaker, microphone, recording, playing, music |
| 6 | the rest | USB drive, webcam, settings, clock and alarm, calculator, calendar, timers, programs from the card |
