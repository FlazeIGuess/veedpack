# Where everything is in the firmware, and how to change it

For everybody who wants to change VeedPack itself: which file does what, and how a page, a setting or an effect gets into it. The ideas behind it: [design.md](../design.md). The rules for contributions: [CONTRIBUTING.md](../../CONTRIBUTING.md).

[Five layers](#five-layers) · [From switching on to the home screen](#from-switching-on-to-the-home-screen) · [All files](#all-files) · [What do I have to change for ...?](#what-do-i-have-to-change-for-) ·
[How a page works](#how-a-page-works) · [A new page](#a-new-page) · [A new setting](#a-new-setting) · [A new effect](#a-new-effect) · [Letters and symbols](#letters-and-symbols) · [Tests](#tests) ·
[Installing it](#installing-it)

## Five layers

| | Folder | Knows | Does not know |
|---|---|---|---|
| 5 | [src/ui](../../src/ui) | what the user sees: pages, lists, effects. Draws into pictures | registers |
| 4 | [src/services](../../src/services) | photos, films, music, settings, installing | the screen: nothing is drawn here |
| 3 | [src/files](../../src/files) | FAT16 and FAT32 | what the drive is made of. It gets three functions: read, write, flush |
| 2 | [src/drivers](../../src/drivers) | the registers, one file for each part of the camera | what they are used for |
| 1 | [src/kernel](../../src/kernel) | threads, time, interrupts, memory, log | everything else |

Each layer calls only those below it. In the other direction there are messages (`key_queue`) and functions that were handed over (`fill` of the speaker, `take` of the microphone).

[src/recovery](../../src/recovery) is a second, small program made of the same parts.

## From switching on to the home screen

| | | |
|---|---|---|
| 1 | boot ROM | copies the first program of the flash chip to address 0 and jumps there: [boot-rom.md](../hardware/boot-rom.md) |
| 2 | `src/kernel/start.S` | vectors, stacks, variables to 0, clock and watchdog (`system_init`), then `main_thread` in a thread |
| 3 | `src/recovery/main.c` | this first program is the recovery. Only a charger was plugged in: off again. SHUTTER is held: its menu. Otherwise it looks for the newest undamaged system in the flash chip |
| 4 | `src/recovery/jump.S` | puts the system to address 0, where the recovery itself was, and starts it |
| 5 | `src/kernel/start.S` | once more, now for the system |
| 6 | `src/main.c` | the main thread of the system |
| 7 | `home()` in `src/ui/home.c` | the main program: start picture, home screen, and from there every page. It never returns |

`home()` calls the pages one after the other in the main thread. A page is a function that returns when the user leaves it. If something urgent happens, the variable `leave` tells the main program where to go next: off, camera, USB.

What runs besides the main thread:

| Thread | Priority | Started by | Does |
|---|---|---|---|
| `sound` | 12 | `sound_init` | calls `fill` and `take` |
| `usb` | 10 | `usb_drive_start`, `webcam_start` | talks to the computer while the camera is a drive or a webcam |
| `keys` | 9 | `input_init` | looks at keys and battery every 10 ms |
| `pack`, `write` | 5 | `film_start` | recording: one makes JPEG files, the other one writes them on the card |
| `film` | 5 | `reel_open` | watching a film: reads ahead |
| `music` | 5 | `tune_start` | music: reads and decodes ahead |
| `program` | 4 | the page "Programs" | a program from the card; the main thread (4) sleeps meanwhile |
| `usb` | 2 | `usb_watch` | looks whether a computer is connected |

Settings → About VeedPack → RIGHT, RIGHT shows those that are running, with their stack and time.

## All files

**src/ui**

| File | |
|---|---|
| `home.c` | main program, home screen, the lists "Extras" and "Tools", switching off |
| `ui.c`, `ui.h` | what all pages use: pictures, `key`, lists, questions, fields with numbers; the time until the screen goes dark |
| `gfx.c`, `gfx.h` | letters, boxes, symbols, colours |
| `loop.c`, `maths.c` | the feedback effect of the VeedPack pages; sine, colours, random numbers |
| `assets.c` | letters and symbols as numbers. Made by `tools/make_assets.py`, never edit it |
| `show.c` | start picture and good-bye |
| `camera.c` | live picture, effect menu, photos, films, webcam |
| `effects.c`, `delay.c`, `effects.h` | the effects of the live picture |
| `album.c`, `player.c` | album and effect show; watching films |
| `music.c` | music |
| `programs.c` | programs from the card: loading them, and the table of functions that they get |
| `tools.c`, `alarm.c` | stopwatch, countdown, calculator, calendar; alarm clock |
| `setup.c`, `about.c` | settings; version, keys, live values |
| `install.c` | installing firmware from the card, saving the chip |
| `usb.c` | what happens when a computer is connected |
| `panic.c` | the page after a crash |

**src/services**

| File | |
|---|---|
| `settings.c` | what the camera remembers. 16 blocks of the flash chip in turn, a power failure never damages the old values |
| `storage.c`, `store.c` | the memory card comes and goes; the internal store in the flash chip (drive `D:`) |
| `media.c` | names and lists of photos and films: `DCIM/100VEED/VEED0001.JPG` |
| `photo.c` | writes a photo with date and time |
| `film.c`, `avi.c` | recording films; the file format AVI, also reading and repairing |
| `reel.c` | playing films: reads ahead, the sound is the clock |
| `tune.c`, `mp3.c`, `mp3_synth.c`, `mp3_tables.c` | playing music; the MP3 decoder |
| `audio.c` | mixes signals (key, shutter, alarm) with the running music or film |
| `listen.c` | loudness and beat for the effects |
| `image.c` | layout of the flash chip, checking and installing firmware |
| `usb.h`: `usb_drive.c`, `webcam.c` | the camera as a drive or as a webcam |

**src/files**: `files.h` is for everybody, `fat.h` only for this folder, with an explanation of how it works at its top. `volume.c` drives and free space, `folder.c`, `names.c`, `file.c`, `format.c`.

**src/drivers**: `drv.h` is for everybody. `system.c` `gpio.c` `dma.c` `lcd.c` `power.c` `adc.c` `keys.c` `rtc.c` `flash.c` `card.c` `camera.c` `picture.c` `sound.c` `rescue.c`; `usb.c` with `usb_unit.h` for the two USB services; `reg.c` contains `reg_change`. Each one names its page in `docs/hardware/` in the first
lines.

**src/kernel**: `kernel.h` is for everybody, `internal.h` only for this folder. `start.S` `thread.c` `irq.c` `heap.c` `log.c` `lib.c` `fast.S`.

**The rest**

| | |
|---|---|
| `src/system.ld`, `src/loader.ld` | what lies where in the memory: [tools.md](tools.md#where-everything-lies) |
| `sdk/`, `programs/` | for programs from the card: [card-programs.md](card-programs.md) |
| `tools/pack.py` | recovery and system become one file for the flash chip |
| `tools/card.py` | prepares a memory card for the first installation, if there is a good copy of the original |
| `tools/program.py` | makes a program for the card |
| `tools/ram.py`, `tools/rescue.py` | run a program out of the RAM; help when nothing starts any more. Both over USB: [on-the-camera.md](on-the-camera.md) |
| `tools/make_assets.py` | letters and symbols: [below](#letters-and-symbols) |
| `tests/` | [below](#tests) |

## What do I have to change for ...?

| | |
|---|---|
| the version | `VERSION` in `make.py`, the only place |
| colours of the menus | `AMBER`, `ORANGE` ... in `gfx.h` |
| the start picture | `hello` in `show.c` |
| the home screen | `choose` and `loop_window` in `home.c` |
| what a held key means everywhere | `key` in `ui.c` |
| how fast a held key repeats, voltages of the battery symbol | the constants at the top of `src/drivers/keys.c` |
| the values of new settings | `defaults` in `settings.c` |
| brightness, colours, noise of the live picture | the constants at the top of `src/drivers/camera.c`, and [camera-isp.md](../hardware/camera-isp.md) |
| quality of photos and films | `QUALITY` in `photo.c`; `BEST` and `WORST` in `film.c` |
| names of folders and files | `media_new` in `media.c` |
| the sounds of the keys | the tables at the top of `audio.c` |
| what programs from the card can do | `offer` in `programs.c` **and** `struct veedpack` in `sdk/veedpack.h`. Only add something at the end |
| what lies where in the flash chip | `image.h` and `tools/pack.py`, and the [table](../design.md#flash-chip-8-mb) in design.md. Cameras that are already in use have to get along with it |

## How a page works

[examples/page.c](../../examples/page.c) contains a small page, a counter, and a `main_thread` that starts only this page. So it can be tried without the rest of the firmware:

```c
static u32 count;                                           /* a static variable: the page finds it again when it is opened the next time */

static void counter(void)
{
    char s[12];
    for (;;) {
        u32 k = page_key(20);                               /* waits for at most 20 ms, and does what every page has to do: light, lamp, switching off */
        u16 *p;
        if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;                      /* GONE: end at once, the main program knows why */
        if (k == (KEY_PRESS | KEY_OK)) count++;
        if (k == (KEY_PRESS | KEY_LEFT) && count) count--;
        if (k == (KEY_REPEAT | KEY_LEFT)) count = 0;
        if (!(p = page(500))) continue;                     /* nothing to draw: the screen is dark, or nothing has changed for a while */
        head(p, "Counter", 0, 0);
        fmt(s, sizeof s, "%u", count);
        text_center(p, 160, 70, s, NUMBERS, WHITE);
        foot(p, "OK: one more    LEFT: one less");
        show(p);
    }
}
```

```
> python examples/run.py page -s 5 -k 500:OK 800:OK 1100:OK 1400:LEFT 4500:POWER -p 4000:page.png
build/examples/page.bin: 56160 bytes, 65312 in RAM
0.001 started by a restart (83)
0.002 the clock has lost the time
4.635 the counter was at 2
---- 4640 ms: the program has given the camera back
```

![The screen: Counter, a large 2, below it: OK: one more, LEFT: one less](images/page.png)

What `ui.h` offers for it:

| | |
|---|---|
| `page_key(ms)` | the next event, 0 = none, `GONE` = return at once. SHUTTER leads to the camera, as everywhere |
| `key(ms)` | the same, but SHUTTER belongs to the page |
| `page(ms)` | a black picture to draw in. 0 = do not draw now: the screen is dark, or nobody has pressed a key for 3 seconds and the last picture is younger than `ms`. So a page that stands still is not drawn again all the time |
| `picture()`, `show(p)` | always a picture; puts it on the screen |
| `last` | the picture that is on the screen now, for effects. 0 = none yet |
| `head(p, title, i, n)`, `foot(p, "OK: ...")` | the lines at the top (with "3 / 7" if n is not 0) and at the bottom |
| `list(title, lines, n, &place)` | a whole page with a list; returns the chosen line, `n` = back, or `GONE` |
| `ask(title, a, b, "Delete")` | a question; 1 = yes, 0 = no, or `GONE` |
| `note(title, a, b)` | a message |
| `fields(title, fields, n, extra)` | numbers or names that are changed one after the other, like date and time |
| `moved(k, i, n)` | the new place in a list after LEFT or RIGHT |
| `busy()`, `wake()` | the camera must not switch itself off; the screen stays on, too. At least once per second |
| `volume_key(k)`, `draw_volume(p)` | the volume in a page that plays something |
| `with_card()` | true = there is a card that can be used. Otherwise it has already told the user |

The rules for all pages:

- LEFT and RIGHT move, OK opens or confirms, POWER goes one step back.
- **After `GONE` return at once**, also out of functions that were called: `if (k == GONE) return ...`. After calling another page look at `leave`: if it is not 0, return, too.
- No waiting longer than a second without `key`.
- Everything a page has taken (memory, files, sound, camera) it gives back before it returns. Pages that are not open cost nothing but their `static` variables.
- Texts in English and short: the screen is 320 dots wide, that is about 35 letters in `MEDIUM` or 23 in `LARGE`.

## A new page

The counter becomes a part of the firmware in four steps:

| | |
|---|---|
| 1 | `src/ui/counter.c`: `#include "ui.h"` and the function, now without `static`: `void counter(void)` |
| 2 | `ui.h`, behind the other pages: `void counter(void);` |
| 3 | `tools` in `home.c`: `{ "Counter", 0 }` at the end of the table `l`. The second value is a hint that stands at the bottom of the list, 0 = none |
| 4 | in the same function `counter` at the same place of the table `run` |

`make.py` finds new files by itself if their folder is in `PROGRAMS`.

## A new setting

As an example a grid over the live picture that can be switched on and off.

| | File | |
|---|---|---|
| 1 | `services/settings.h` | a new field **at the end** of `struct settings`: `u8 grid;` |
| 2 | `services/settings.c` | its first value in `defaults`. Without a line there it is 0, here "off" |
| 3 | `ui/setup.c` | a line in the table `items`: `{ "Grid", "Lines over the live picture.", 0, &settings.grid, on_off, COUNT(on_off) },` |
| 4 | where it matters | `if (settings.grid) ...` |

In step 4, for example, in `live` of `ui/camera.c`:

```c
static void grid(u16 *p)
{
    u32 i;
    for (i = 1; i < 3; i++) { box(p, W * i / 3, 0, 1, H, WHITE); box(p, 0, H * i / 3, W, 1, WHITE); }
}
```

The page writes the settings into the flash chip when the user leaves it, and only if something has changed. **New fields only at the end**: a camera with an older version has stored a shorter record. What is missing in it keeps the value from `defaults`, everything before
stays at its place. For the same reason the meaning of a stored number never changes.

Other values than "on" and "off" need a table of their own, for example `static const struct choice timer[] = { { 0, "off" }, { 3, "3 s" }, { 10, "10 s" } };`.

## A new effect

An effect is a function that changes the picture before it is shown: 76 800 dots, 25 times per second. [examples/effect.c](../../examples/effect.c) is made for trying a new one, on the PC and on the camera:

```c
static void poster(u16 *pic, u32 t)                         /* t: time in 1/100 s, for everything that moves */
{
    static const u32 keep[] = { 0xE71CE71C, 0xC618C618, 0x84108410 };               /* the highest 3, 2 or 1 bits of red, green and blue, for two dots */
    u32 *p = (u32 *)pic, *end = p + W * H / 2, mask = keep[strength];
    u32 y = t * 2 % H;
    while (p < end) { p[0] &= mask; p[1] &= mask; p[2] &= mask; p[3] &= mask; p += 4; }
    fill_words(pic + y * W, 0xFFFFFFFF, W * 2);
}
```

```
> python examples/run.py effect -s 6 -k 2500:RIGHT 5000:POWER -p 2400:effect.png
build/examples/effect.bin: 49732 bytes, 56992 in RAM
0.001 started by a restart (83)
2.513 strength 1: 1989 us for a picture
4.513 strength 2: 1882 us for a picture
---- 5115 ms: the program has given the camera back
```

![The screen: the test chart with only a few brightness steps and a bright line near the bottom](images/effect.png)

**The time.** Between two pictures there are 40 ms = 5.76 million cycles, 75 for each dot. The camera page needs a part of them for signs, sound and films. So: two dots at a time, no division and no function call for each dot, tables instead of calculations.
The time in the model is only an estimate; on the camera the same line of the log is a measurement.

Into the firmware:

| | File | |
|---|---|---|
| 1 | `ui/effects.h` | `FX_POSTER` in front of `FX_COUNT`, so at the end of the effects: the settings store the number |
| 2 | `ui/effects.c` | the name `"Poster"` at the end of `effect_names` |
| 3 | `ui/effects.c` | the function, with `settings.strength` instead of `strength` |
| 4 | `ui/effects.c` | in `effects`: `case FX_POSTER: poster(pic, t); break;` |

The menu, the keys and the effect show of the album know it now. `level` and `beat` (0 to 255) are loudness and rhythm, if the user has switched the sound on. `need(B_PREV)` gives an effect memory
for a whole picture, for example to keep the last one; if the answer is 0, there is not enough, and the effect has to do without it.

## Letters and symbols

`python tools/make_assets.py` draws the letters and symbols and writes `src/ui/assets.c`; it needs Pillow 10.1 or newer. A new symbol is drawn in this script and gets a name in the `enum` with `SY_CAMERA` in `gfx.h`. `python tools/make_assets.py preview.png` also shows
all of them.

## Tests

`python make.py test` builds everything and runs all tests. Each file in `tests/test_*.py` is also a program of its own; most of them take a word and then run only the checks with this word in their name.

| Test | |
|---|---|
| `test_kernel.py` | threads, time, memory, every kind of crash |
| `test_drivers.py` | screen, flash chip, memory card, DMA |
| `test_input.py` | keys, battery, clock, alarm, switching off |
| `test_camera.py`, `test_picture.py`, `test_sound.py` | image sensor; JPEG and scaler; speaker and microphone |
| `test_rescue.py` | rescue mode and loader |
| `test_files.py` | the file system, also with damaged cards and power failures |
| `test_settings.py`, `test_store.py`, `test_image.py` | power failures at any moment: settings, internal store, installing |
| `test_avi.py`, `test_mp3.py` | films, music |
| `test_effects.py` | every effect: does it stay inside of its memory, how long does it take. `python tests/test_effects.py FOLDER` makes a sheet with pictures of all effects |
| `test_tools.py` | calculator and calendar |
| `test_usb.py`, `test_computer.py` | USB drive and webcam, against a computer that is written strictly after the standard (`computer.py`), and this computer itself |
| `test_system.py`, `test_media.py` | the complete firmware: it starts from the flash chip, somebody presses keys and puts cards in, the power fails |
| `test_monkey.py` | the complete firmware, and somebody who presses keys without looking. `python tests/test_monkey.py 7 10` = other keys, for ten minutes |

A new page gets some lines in `pages` of `tests/test_system.py`. There a `Person` has the camera in the hands: `choose("Counter")` goes to a line of a list and opens it, `expects("Counter")` waits until the word is on the screen, `press("OK")` presses a key.
How the model works: [model.md](model.md).

## Installing it

First let it run in the model, then [out of the RAM of the camera](on-the-camera.md): nothing is installed there. **But the complete firmware writes to the flash chip even then**: the settings to 0x410000 and photos without a card behind it. If the original firmware is in the
chip, that destroys a part of it. A single page or effect, as in the two examples above, writes nothing.

Then the usual way: [install.md](../install.md). An update goes into the free one of the two slots, so the version before is still there if the new one does not start.

Next: [finding something out about the hardware](finding-out.md).
