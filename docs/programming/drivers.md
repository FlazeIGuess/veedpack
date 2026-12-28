# The drivers

Screen, keys, clock, card, camera, sound: what a program can call, without knowing a single register. The functions are declared in [src/drivers/drv.h](../../src/drivers/drv.h), drawing in [src/ui/gfx.h](../../src/ui/gfx.h),
files in [src/files/files.h](../../src/files/files.h).

[Rules for all](#rules-for-all) · [Screen](#screen) · [Drawing](#drawing) · [Keys](#keys) · [Battery and charger](#battery-and-charger) · [Light, lamp, LED, pins](#light-lamp-led-pins) · [On and off](#on-and-off) ·
[Clock and alarm](#clock-and-alarm) · [Memory card](#memory-card) · [Files](#files) · [Flash chip](#flash-chip) · [Camera](#camera) · [JPEG and other sizes](#jpeg-and-other-sizes) · [Speaker](#speaker) · [Microphone](#microphone) ·
[Rescue mode](#rescue-mode)

## Rules for all

| Driver | Start it with | Takes how long | Memory |
|---|---|---|---|
| supply | `power_init()`, as early as possible: from then on the camera certainly stays on when POWER is released | nothing | |
| screen | `lcd_init()` | 0.2 s | 154 KB |
| keys, battery | `input_init()` | nothing, the battery is known after 0.2 s | 1 KB |
| clock | `rtc_init()` | nothing | |
| memory card | `card_start()`, after every change of cards | 0.175 s (*measured*), up to 2 s with a bad card | |
| flash chip | `flash_init()` | nothing | |
| camera | `camera_start(960)` | 0.2 s (*measured*), then a picture every 40 ms. 1.5 s if the sensor sends nothing useful | 600 KB |
| sound | `sound_init()` | nothing; the first sound may come 0.2 s later | 3 KB |
| pins, DMA, JPEG, scaler | nothing | | |

- **A program only contains the drivers that it calls.** Leave out what you do not need.
- The result 0 or a positive number means that it has worked, a negative one is an [error](kernel.md#small-library).
- Drivers wait by sleeping, so they belong into threads. In an interrupt only these are allowed: `pin_write`, `pin_read`, `light_set`, `lamp_set`, `reg_change`, `dma_next`, `flash_peek`.
- Several threads may use the same driver. Each function does its work completely before the next one gets its turn.
- Every wait has a limit. A part that is broken or missing leads to an error and never to a camera that hangs.

## Screen

| Function | |
|---|---|
| `lcd_init()` | switches the panel on. The picture is black, the light still off |
| `lcd_show(picture)` | shows 320 × 240 dots, RGB565, upright. It waits until the picture before has been sent, starts the new one and comes back |
| `lcd_wait()` | until the last picture has arrived on the panel |
| `lcd_sleep(true)`, `lcd_sleep(false)` | the panel sleeps and wakes up; waking up takes 0.12 s. Pictures that are shown meanwhile appear afterwards |
| `lcd_show_raw(picture)` | only for `panic`: works without interrupts and in any state |

**A picture belongs to the driver until it has been sent.** So there are two ways:

One picture, for pages that change rarely:

```c
lcd_show(p);
lcd_wait();                                                 /* now p may be changed again */
```

Two pictures in turn, for everything that moves:

```c
for (n = 0; ; n++) {
    u16 *p = buffer[n & 1];                                 /* one is being sent, the other one belongs to us */
    clear(p);
    text(p, 14, 14, "...", MEDIUM, WHITE);
    lcd_show(p);                                            /* waits until the other one has been sent */
}
```

- The driver begins to send when the panel starts to show its memory from the top. So nobody sees parts of two pictures.
- The panel takes at most 47.9 pictures per second (*measured*); the model says 60. `lcd_show` waits, so a program is never too fast. For the speed of a movement always use `now_ms()` and not the number of pictures.
- The panel is mounted sideways. The rotator of the chip turns every picture, a program does not notice it.
- The projector shows the same picture.

[drawing.c](../../examples/drawing.c) moves a ball and counts the pictures:

```
> python examples/run.py drawing -k 2500:POWER
build/examples/drawing.bin: 41708 bytes, 48480 in RAM
0.001 started by a restart (83)
0.856 61 pictures/s
1.389 60 pictures/s
1.923 59 pictures/s
2.456 60 pictures/s
---- 2540 ms: the program has given the camera back
```

How it works inside: [display.md](../hardware/display.md).

## Drawing

A picture is an array of `W * H` = 320 × 240 numbers with 16 bits. `p[y * W + x]` is the dot in column x of line y, (0, 0) is the upper left corner. You can write into it directly, or use these functions. All of them cut off what lies outside.

| Function | |
|---|---|
| `clear(p)` | everything black |
| `box(p, x, y, w, h, color)` | a filled rectangle |
| `frame(p, x, y, w, h, thick, color)` | only its border, drawn inwards |
| `shade(p, x, y, w, h, 1)` | makes what is there half as bright, with 2 a quarter: a dark place for words on a photo |
| `text(p, x, y, "words", font, color)` | x = left edge, y = upper edge. Returns the x behind the last letter |
| `text_right`, `text_center` | the same with the right edge or the middle as x |
| `text_width("words", font)` | in dots |
| `symbol(p, x, y, SY_CAMERA, color)` | `SY_CAMERA` `SY_VIDEO` `SY_CARD` `SY_LAMP` `SY_MIC` `SY_LEFT` `SY_RIGHT` `SY_DOT` `SY_LOCK` |
| `glyph_scaled(p, x, y, SYMBOLS, SY_CAMERA, 512, color)` | a letter or symbol in any size around the point x, y; 256 = as large as it was drawn |
| `battery(p, x, y, level, color)` | battery symbol, 26 × 12 |
| `feed(p, last, angle, scale, x, y)`, `aged_window(...)` | the effect of the VeedPack pages: the picture before, seen from farther away and turned |
| `copy_words(to, from, bytes)`, `fill_words(to, value, bytes)` | fast, only with multiples of 32 bytes and addresses that are multiples of 4 |

| Colours | |
|---|---|
| `RGB(r, g, b)` | from three values of 0 to 255. As a constant it costs nothing |
| `BLACK` `WHITE` `AMBER` `ORANGE` `RED` `EMBER` | the colours of the firmware |
| `hsv(hue, sat, val)`, `rgb565(0xRRGGBB)` | from colour angle, strength and brightness (0 to 255 each) to 0xRRGGBB, and from there to a dot |
| `mix(a, b, t)` | between two colours, t = 0 is a, 32 is b |

| Fonts | Height of a line | |
|---|---|---|
| `SMALL` | 16 | |
| `MEDIUM` | 20 | the usual one |
| `LARGE` | 32 | |
| `NUMBERS` | 79 | only digits, point and colon |

The letters are those of ASCII and `MIDDOT` `DEGREE` `TIMES` `DIVIDE`, which are written like this: `"21 " DEGREE "C"`. Letters with accents in UTF-8 are shown without the accent, everything else as a question mark. Each font takes some KB of
the program, but only if it is used.

`isin(angle)` and `icos(angle)` calculate with integers: 65536 is once around, the result lies between -16384 and 16384. `rnd()` is a random number of 32 bits, always the same row after a start.

## Keys

`input_init()` starts a thread that looks at the keys every 10 ms. The program gets messages from the queue `key_queue`; each one is an event plus a key.

| Event | When |
|---|---|
| `KEY_PRESS` | the key has gone down |
| `KEY_CLICK` | released after a short press |
| `KEY_HOLD` | `KEY_OK`, `KEY_PROJECTOR`, `KEY_SHUTTER`, `KEY_POWER`: down for 0.7 s |
| `KEY_REPEAT` | `KEY_LEFT`, `KEY_RIGHT`: down for 0.4 s, and then every 0.1 s again |
| `KEY_UP` | released after `KEY_HOLD` or `KEY_REPEAT` |

```c
u32 k;
if (queue_get(&key_queue, &k, 100)) {                       /* false = 100 ms without an event */
    if (k == (KEY_CLICK | KEY_OK)) log_line("OK");
    if (k == (KEY_HOLD | KEY_OK)) log_line("OK, for a long time");
}
```

Use `KEY_PRESS` for what has to happen at once, and `KEY_CLICK` where holding means something else. `keys_down()` is the sum of all keys that are down in this moment.

[keys.c](../../examples/keys.c) shows all events. The picture is from the moment when SHUTTER and RIGHT were down:

```
> python examples/run.py keys -s 5 -k 1000:LEFT 1500:OK:1000 3000:SHUTTER+RIGHT:200 3400:PROJECTOR:900 4500:POWER -p 3150:keys.png
build/examples/keys.bin: 41296 bytes, 48064 in RAM
0.001 started by a restart (83)
1.045 PRESS LEFT
1.143 CLICK LEFT
1.550 PRESS OK
2.253 HOLD OK
2.550 UP OK
3.089 PRESS RIGHT
3.106 PRESS SHUTTER
3.254 CLICK RIGHT
3.273 CLICK SHUTTER
3.451 PRESS PROJECTOR
4.155 HOLD PROJECTOR
4.353 UP PROJECTOR
4.539 PRESS POWER
---- 4540 ms: the program has given the camera back
```

![The screen: a list of the six keys, RIGHT and SHUTTER are marked, below it the battery](images/keys.png)

- An event comes about 40 ms after the finger: the driver believes a value only when it has seen it four times, because contacts bounce.
- A key that is already down when the program starts counts only after it has been released.
- Five keys share one input of the converter; the driver tells them apart by their voltage. Two of them at the same time work, three do not. SHUTTER + PROJECTOR looks nearly like SHUTTER + RIGHT, so it is taken for that. POWER has an input of its own.
- **POWER held for 8 seconds switches the camera off**, whatever the program does. The driver does it itself.
- The queue has 32 places. If nobody fetches the events, the newest ones are lost.

Values and voltages: [power.md](../hardware/power.md#keys).

## Battery and charger

| Function | |
|---|---|
| `battery_level()` | 0 (empty) to 4 (full). It changes slowly on purpose |
| `battery_raw()` | the measured value behind it: average of the last 0.2 s, 0 = none yet. A full battery gives about 490; the limits between the levels are 435, 455, 465, 485 |
| `battery_empty()` | true = switch off now. Below 415 and without a charger the chip may fail at any time, also while it is writing |
| `power_charger()` | 1 = something with 5 V is connected |
| `power_charging()` | 1 = the battery is being charged |

They need `input_init()`. The battery can only be measured while no key is down, because it uses the same input.

```c
if (battery_empty()) power_off();                           /* from time to time, and always before something is written to the flash chip */
```

## Light, lamp, LED, pins

| Function | |
|---|---|
| `light_set(on)`, `light_get()` | light behind the screen |
| `lamp_set(on)`, `lamp_get()` | lamp of the projector. **Do not look into it** |
| `pin_write(PIN_LED, on)` | the LED |
| `pin_setup(pin, mode)` | `PIN_OUT`, `PIN_IN`, `PIN_IN_UP`, `PIN_IN_DOWN` (input with a pull resistor to 1 or 0) |
| `pin_write(pin, value)`, `pin_read(pin)` | |

The pins of light, lamp and LED are outputs already when `main_thread` begins, they need no `pin_setup`. The light and the lamp are on or off, there is nothing in between.
The LED can be dimmed by switching it quickly, [fade.c](../../examples/fade.c) shows how.

All known pins are in [overview.md](../hardware/overview.md#pins). Leave the others alone: some belong to the flash chip and the RAM.

## On and off

| Function | |
|---|---|
| `power_init()` | makes sure that the supply stays on, sets the voltage of the regulator, and finds out why the camera was started |
| `power_start_cause()` | `START_KEY`, `START_ALARM`, `START_CHARGER`, `START_RESTART` |
| `power_off()` | switches off as soon as POWER is released. If a cable is plugged in, the supply cannot be cut; then the camera looks switched off and starts again with POWER |
| `system_restart()` | starts again, or goes back to the [loader](on-the-camera.md#how-to-get-back) |
| `power_analog_on()` | supply of the image sensor; `camera_start` does it by itself |
| `system_clock()` | 144 000 000, the clock of the processor in Hz |
| `watchdog_feed()` | only for programs that switch the interrupts off for a long time. Otherwise the kernel does it |

## Clock and alarm

The clock runs on while the camera is off.

| Function | |
|---|---|
| `rtc_init()` | starts it. If the time was lost, for example with an empty battery, it begins with 1 January 2027, 12:00 |
| `rtc_get(&d)` | date and time. Quick, may be called for every picture |
| `rtc_set(&d)` | sets them, years 2000 to 2099. The weekday is not looked at. `E_BAD_DATA` = there is no such date |
| `rtc_alarm_set(&d)`, `rtc_alarm_set(0)` | one single alarm in the future; 0 = none |
| `rtc_alarm_get(&d)` | true = one is set |
| `rtc_alarm_rang()` | true once, when the time has come while the camera is on |

```c
struct date d = { .year = 2027, .month = 3, .day = 14, .hour = 15, .minute = 9 };
rtc_set(&d);
rtc_get(&d);
log_line("%04u-%02u-%02u, day %u of the week", d.year, d.month, d.day, d.weekday);           /* 0 = Monday */
```

The driver also prepares the alarm for switching on a camera that is off (`START_ALARM`). *Whether the chip really does that is still open, see [power.md](../hardware/power.md#alarm).*

[clock.c](../../examples/clock.c) shows the time in large digits.

## Memory card

These functions know nothing about files, they move sectors of 512 bytes. For files see the next chapter.

| Function | |
|---|---|
| `card_present()` | is something in the slot? May be called all the time; it asks the card only now and then |
| `card_start()` | after a card was put in. 0 = ready, `E_NOT_THERE` = nobody answers |
| `card_sectors()` | the size in sectors, 0 = not started |
| `card_read(sector, to, count)` | |
| `card_write(sector, from, count)` | 0 = everything is really on the card |
| `card_flush()` | tells whether the card is still there |

- **One call for many sectors is much faster than many calls for one.** Up to 128 sectors (64 KB) go in one piece.
- Any address in the RAM will do. With a multiple of 32, as `mem_alloc` gives it, nothing has to be copied.
- If the card is pulled out, the answer is `E_NOT_THERE`, and the next card needs a new `card_start()`.
- Before an error is reported, the driver has already tried a second time.

```
> python examples/run.py card -c
build/examples/card.bin: 17044 bytes, 27872 in RAM
0.001 started by a restart (83)
0.169 the card is ready after 165 ms: 131072 sectors = 64 MB
0.170 partition: kind 0c, from sector 2048 on, 63 MB
0.433 1 MB read in 263 ms
---- 434 ms: the program has given the camera back
```

On the camera it was ready after 175 ms and read 1 MB in 236 ms (*measured*, depends on the card). The program: [card.c](../../examples/card.c).

## Files

FAT16 and FAT32 with long names, as cameras and PCs use them. `C:` is the card. The file system does not know the driver of the card, it gets three functions:

```c
static struct disk card = { 0, card_read, card_write, card_flush };
```

```c
r = card_start();
if (r >= 0) { card.sectors = card_sectors(); r = drive_mount(DRIVE_CARD, &card); }
if (r < 0) log_line("no usable card: error %d", r);
```

| Drive | |
|---|---|
| `drive_mount(d, &disk)` | from now on the paths `C:/...` (`DRIVE_CARD`) or `D:/...` (`DRIVE_STORE`) work. `E_BAD_DATA` = no file system that we know |
| `drive_unmount(d, gone)` | writes what is left. `gone` = true: the card has been pulled out already |
| `drive_ready(d)`, `drive_sync(d)` | is it mounted; write everything that is still in memory |
| `drive_get_info(d, &info)` | size, free space, name |
| `drive_format(d, &disk, "NAME")` | a new, empty file system. **Everything on the card is lost** |

| File | |
|---|---|
| `file_open(&f, "C:/DCIM/A.JPG", mode)` | mode: `FILE_READ`, `FILE_WRITE`, plus `FILE_CREATE` (if it does not exist), `FILE_EMPTY` (cut it to 0 bytes), `FILE_APPEND` (start at the end) |
| `file_read(f, to, bytes)` | the number of bytes; fewer than wanted only at the end of the file |
| `file_write(f, from, bytes)` | the number of bytes: all of them, or an error |
| `file_seek(f, position)`, `file_tell(f)`, `file_size(f)` | |
| `file_reserve(f, bytes)` | takes the room in advance, for long recordings |
| `file_sync(f)` | after this a power failure does not lose what was written so far |
| `file_close(f)` | **look at the result:** only now the file is complete |
| `file_remove`, `file_rename`, `file_protect`, `file_info` | all with a path |
| `folder_make(path)` | also fine if it exists already |
| `folder_open(&f, path)`, `folder_next(f, &entry)`, `folder_close(f)` | the content of a folder, one entry after the other: 1 = there was one, 0 = the end |

Writing a file, from [photo.c](../../examples/photo.c):

```c
static int write_file(const char *path, const void *data, u32 bytes)
{
    struct file *f;
    int r = file_open(&f, path, FILE_WRITE | FILE_CREATE | FILE_EMPTY), closed;
    if (r < 0) return r;
    r = file_write(f, data, bytes);
    closed = file_close(f);
    return r < 0 ? r : closed;
}
```

[folder.c](../../examples/folder.c) lists a folder, reads the beginning of a file and adds a line to another one:

```
> python examples/run.py folder -c LICENSE
build/examples/folder.bin: 37124 bytes, 48000 in RAM
0.001 started by a restart (83)
0.002 the clock has lost the time
0.183 card "TEST CARD": 63485 of 63487 KB are free
0.203 LICENSE  1082 bytes  1980-01-01
0.203 HELLO.TXT  41 bytes  2027-01-01
0.204 C:/LICENSE begins with: MIT License  Copyright (c) 2026 The VeedPack contributors  Permission is hereby granted, free of
---- 209 ms: the program has given the camera back
```

- Paths are UTF-8, `/` and `\` mean the same, upper and lower case, too.
- `struct entry` has 272 bytes: get it with `mem_alloc`, not from a small stack.
- Call `rtc_init()` first, otherwise the files get a wrong date.
- Whole sectors go directly between card and program, so large pieces are fast.
- What a power failure can do, and what every error means: the comment at the top of [src/files/fat.h](../../src/files/fat.h).

## Flash chip

8 MB: the firmware, its settings, a store for photos when there is no card. How it is divided: [design.md](../design.md#flash-chip-8-mb).

| Function | |
|---|---|
| `flash_init()` | `E_HARDWARE` = an unknown chip. Reading works all the same, writing is refused |
| `flash_read(at, to, bytes)` | any address, any length |
| `flash_peek(at, to, bytes)` | for interrupts, a few words. `E_BUSY` = the chip is erasing or writing |
| `flash_erase(at, bytes)` | both multiples of `FLASH_BLOCK` = 4096. Afterwards all bits are 1 |
| `flash_write(at, from, bytes)` | the place has to be erased. 0 = compared, everything is there |

**Erasing and writing in the wrong place can make the camera useless.** The firmware begins at address 0. If only a part of it is overwritten, the boot ROM starts the broken program again and again, and only opening the camera helps.
No example writes to this chip. For data of your own use the card.

[chip.c](../../examples/chip.c) reads the header with which the boot ROM finds the program:

```
> python examples/run.py chip --chip
build/examples/chip.bin: 13636 bytes, 25760 in RAM
0.001 started by a restart (20)
0.001 flash_init: 0
0.105 flash_read: 0, 256 KB in 104 ms
0.105 the boot ROM loads 13664 bytes from 30000200 to 20000000 and starts them at 0
0.130 CRC-32 of the first 256 KB: f445433b
---- 1136 ms: the watchdog has restarted the camera
```

On the camera 256 KB take 103 ms (*measured*). Commands and registers: [flash.md](../hardware/flash.md).

## Camera

| Function | |
|---|---|
| `camera_start(960)` or `camera_start(1280)` | starts the image sensor. The number is the width of the large pictures: 960 × 720 (4:3) or 1280 × 720 (16:9). `E_HARDWARE` = the sensor does not answer, or no regular pictures come, not even at the third try |
| `camera_picture(ms)` | waits for the newest live picture: 320 × 240, RGB565, ready for `lcd_show`. 0 = none came in time |
| `camera_zoom(percent)` | 100 to 400: the live picture shows only the middle |
| `camera_mains(hz)` | 50 or 60, the frequency of the mains where the camera is used; 50 at the start. The exposure is a multiple of the time in which lamps flicker, so the picture gets no dark stripes. Also before `camera_start` |
| `camera_large(buffer)` | an order: one of the next pictures goes there in full size |
| `camera_large_ready(ms)` | waits for the oldest order that has been carried out, returns its buffer |
| `camera_get_info(&i)` | number of pictures, lost ones, exposure, gain, colours, brightness |
| `camera_stop()` | sensor off, memory free. Wait with `lcd_wait()` first: the screen may still be sending one of the pictures |

The live picture is short:

```c
r = camera_start(960);
if (r < 0) panic("the image sensor does not answer (%d)", r);
for (;;) {
    p = camera_picture(1000);
    if (!p) continue;
    text(p, 14, 14, "Live", MEDIUM, WHITE);                 /* we may draw in it */
    lcd_show(p);
}
```

- A picture comes every 40 ms, 25 per second (*measured*). Exposure and colours adjust themselves.
- A picture belongs to the program until `camera_picture` returns the one after the next. So one can be sent to the screen while the next one is being drawn, without copying.
- With 1280 the live picture has black bars above and below.
- **Large pictures** are "4:2:0 in lines", 1.5 bytes for each dot: 1 036 800 bytes for 960, 1 382 400 for 1280. That is what `jpeg_encode` wants. The buffer has to start at a multiple of 32. Two orders can wait; for films hand in the next
  buffer while the first one is being filled.
- The zoom does not change the large pictures.

[live.c](../../examples/live.c), with the test chart of the model in front of the camera:

```
> python examples/run.py live -s 6 -k 3000:RIGHT 4500:POWER -p 2500:live.png
build/examples/live.bin: 50104 bytes, 57344 in RAM
0.001 started by a restart (83)
0.551 the first picture
1.031 13 pictures, 0 lost; exposure 563 lines, gain 224/64, brightness 68
2.031 38 pictures, 0 lost; exposure 563 lines, gain 224/64, brightness 67
3.031 63 pictures, 0 lost; exposure 563 lines, gain 224/64, brightness 68
4.031 88 pictures, 0 lost; exposure 563 lines, gain 224/64, brightness 67
---- 4635 ms: the program has given the camera back
```

![The screen: grey background, coloured fields and a white square of the test chart, 1.0 x](images/live.png)

What can be tuned (brightness, colours, noise) stands at the top of [src/drivers/camera.c](../../src/drivers/camera.c). The units behind it: [camera.md](../hardware/camera.md), [camera-isp.md](../hardware/camera-isp.md).

## JPEG and other sizes

The chip has two units for JPEG and one for changing the size. The functions sleep until their work is done.

| Function | |
|---|---|
| `jpeg_encode(&order)` | packs a picture, returns the length of the file. `E_FULL` = the room is too small |
| `jpeg_size(data, bytes, &w, &h)` | looks into a file. 0 = the unit can show it |
| `jpeg_draw(&source, &view)` | unpacks a file and draws it into a picture for the screen, in any size |
| `picture_scale(&job)` | changes size and format of a picture, or cuts out a part |
| `picture_from_rgb(to, rgb, w, h)` | from RGB565 to the format that `jpeg_encode` wants. The processor calculates it |

**Packing**

| Field of `struct jpeg_order` | |
|---|---|
| `picture`, `w`, `h` | "4:2:0 in lines"; the width is a multiple of 16, the height is even |
| `twice` | the file gets twice the width and height |
| `quality` | 1 to 100; 85 is a good photo |
| `extra`, `extra_bytes` | segments that go into the file after its start, for example Exif. 0 = none |
| `to`, `room` | where the file goes: address a multiple of 32, room a multiple of 16 |

What is on the screen as a JPEG file:

```c
static int pack_screen(const u16 *screen, u8 *raw, u8 *jpeg, u32 room)                      /* raw: W * H * 3 / 2 bytes */
{
    struct jpeg_order o = { .picture = raw, .w = W, .h = H, .quality = 90, .to = jpeg, .room = room };
    picture_from_rgb(raw, screen, W, H);
    return jpeg_encode(&o);
}
```

**Unpacking**

```c
static int show_file(u8 *jpeg, u32 bytes, u16 *screen)
{
    struct jpeg_source s = { .data = jpeg, .bytes = bytes };
    struct jpeg_view v = { .to = screen, .line = W, .w = W, .h = H, .zoom = 100, .x = 500, .y = 500 };
    return jpeg_draw(&s, &v);
}
```

| Field of `struct jpeg_view` | |
|---|---|
| `to`, `line` | where: the first dot, and the dots from one line to the next |
| `w`, `h` | size of the place. The picture keeps its shape, the rest gets black |
| `zoom` | 100 = the whole picture fits |
| `x`, `y` | which point of the picture shall be in the middle, in thousandths of its width and height |

- A file does not have to be in the RAM completely: with `more` in `struct jpeg_source` it comes in pieces of at least 32 KB, for example from the card.
- The units can show the usual files with 8 bits, in all common samplings and in grey, up to 8176 × 8176 dots; grey, 4:4:4, 4:1:1 and vertical 4:2:2 only up to 8160 dots in a line. They **cannot** show progressive files,
  arithmetic coding, or 12 bits: `E_BAD_DATA`.
- Grey files, and files in 4:4:4 or vertical 4:2:2 whose width does not fit the unit (rounded up to 8, it is no multiple of 32), take longer: the processor
  [writes them again](../hardware/jpeg.md#files-that-have-to-be-written-again) while they are being decoded. That is half a second to a second for a photo with 1080 × 1440 dots.
- A damaged file also gives `E_BAD_DATA`, but what could be read is on the screen.
- `E_BAD_DATA` from `jpeg_encode` means that a size or an address is not a multiple of what the table says.

**Another size**

A photo with 160 × 120 dots at the place (16, 20) of the screen:

```c
static int small(u16 *screen, const u8 *photo, u32 w, u32 h)                                /* photo: 4:2:0 in lines */
{
    struct scale_job j = { .from = photo, .from_layout = LAYOUT_420, .from_w = w, .from_h = h, .w = w, .h = h,
                           .to = screen + 20 * W + 16, .to_layout = LAYOUT_RGB565, .to_w = 160, .to_h = 120, .to_line = W };
    return picture_scale(&j);
}
```

| Field of `struct scale_job` | |
|---|---|
| `from`, `from_layout`, `from_w`, `from_h` | the whole source: `LAYOUT_420` or `LAYOUT_422`, address a multiple of 32, width a multiple of 16 |
| `x`, `y`, `w`, `h` | the part of it that is wanted. The whole source: 0, 0 and its size |
| `to`, `to_layout`, `to_w`, `to_h` | the result. Its shape does not have to be the same, then the picture is stretched. In RGB565 it may begin anywhere and have any size; if address, width and line are multiples of 32 bytes, the unit writes it directly, otherwise the processor copies it afterwards. In the two other layouts: address a multiple of 32, width a multiple of 16 |
| `to_line` | dots from one line of the result to the next: `W` if it lies in a picture for the screen. Only for RGB565 |

| Time on the camera, *measured* | |
|---|---|
| 640 × 480 packed, unpacked | 3.37 ms, 4.66 ms |
| 1280 × 960 packed | 10.9 ms |
| 640 × 480 to 320 × 240 with `picture_scale` | 2.65 ms from packed 4:2:2, 3.43 ms from 4:2:0 |

**Formats.** `LAYOUT_RGB565` is for the screen, `LAYOUT_420` comes from the camera and goes into `jpeg_encode`, `LAYOUT_422` comes out of the unpacking unit. `picture_scale` reads the last two and makes all three.
**It cannot read RGB565** (*measured*), therefore there is `picture_from_rgb`. Which byte lies where: [jpeg.md](../hardware/jpeg.md#pictures-in-ram).

[photo.c](../../examples/photo.c) puts everything together: live picture, SHUTTER takes a photo, packs it, writes it to the card and shows the file.

```
> python examples/run.py photo -s 6 -c -o photos -k 2000:SHUTTER 4500:POWER
build/examples/photo.bin: 85784 bytes, 97376 in RAM
0.001 started by a restart (83)
0.002 the clock has lost the time
2.158 the picture is there after 80 ms
2.165 960 x 720 packed into 26132 bytes in 7 ms
2.195 C:/PHOTO.JPG is written
---- 4646 ms: the program has given the camera back
```

If you want to drive the units yourself: read [the traps](own-driver.md#traps-of-this-chip) first. One wrong value stops the whole chip.

## Speaker

The program does not send samples. It gives the driver a function, and the driver asks for the next 256 samples whenever it needs them.

| Function | |
|---|---|
| `sound_init()` | once |
| `speaker_start(rate, fill)` | 8000 to 48000 samples per second, 16 bits, one channel. `E_BUSY` = it is running already |
| `speaker_stop()` | what `fill` has delivered so far is still played |
| `speaker_volume(v)` | 0 (off) to 10, 6 at the start |
| `speaker_played()` | samples that have been heard since `speaker_start`. The clock for everything that has to fit to the sound |

A tone of 440 Hz:

```c
static void fill(s16 *to)                                   /* called every 16 ms at 16000 samples per second */
{
    static u32 angle;
    u32 i;
    for (i = 0; i < SOUND_PIECE; i++) to[i] = isin((angle += 440 * 65536 / 16000)) / 4;
}
```

```c
speaker_start(16000, fill);
```

- `fill` runs in the thread of the sound driver with a high priority. **It only calculates and never waits.** If data come from a file, another thread reads them into a buffer in advance.
- It has to fill all 256 samples; 0 is silence.
- Begin and end softly, otherwise it clicks.
- A sample is heard 33 ms after `fill` has written it (at 16000 samples per second). `speaker_played()` takes that into account.
- The real rates are 7999, 15999 and 48000 samples per second for 8, 16 and 48 kHz (*measured*).

[tone.c](../../examples/tone.c) plays a small melody. `run.py` can save what was played:

```
> python examples/run.py tone -k 1000:RIGHT 2600:POWER -w tone.wav
build/examples/tone.bin: 45332 bytes, 54400 in RAM
0.001 started by a restart (83)
0.356 speaker_start: 0
1.045 volume 6
2.144 28578 samples have been heard
---- 2693 ms: the program has given the camera back
```

## Microphone

| Function | |
|---|---|
| `microphone_start(rate, take)` | 8000 to 16000 samples per second. `take` gets piece after piece, 256 samples each |
| `microphone_stop()` | `take` is not called any more |
| `microphone_gain(g)` | 0 to 31, 15 at the start |

```c
static volatile u32 peak;                                   /* largest value of the last piece, 0 ... 32768 */

static void take(const s16 *samples)                        /* called by the thread of the sound driver, every 16 ms: be quick, never wait */
{
    u32 i, top = 0;
    for (i = 0; i < SOUND_PIECE; i++) top = MAX(top, (u32)ABS(samples[i]));
    peak = top;
}
```

- The samples have to be copied: their memory is used again after `take` has returned.
- The driver leaves out the first two pieces after the start, because the first 20 ms may be wrong, and it removes the constant offset. So at 16 kHz the first call comes after about 48 ms.
- Speaker and microphone may run at the same time.
- The real rate is 15957 samples per second for 16 kHz (*measured*), 0.3 % less.

[microphone.c](../../examples/microphone.c) shows the loudness as a bar. More: [sound.md](../hardware/sound.md).

## Rescue mode

`rescue_mode()` ends the program and hands the camera over to the boot ROM, which waits for a PC on USB. It does not return. The way in for [running programs from the PC](on-the-camera.md), and for repairing a camera
whose firmware is broken. A program that contains this call grows by the loader, about 1.9 KB.

What is not in this list: DMA (`dma_...`) and registers (`reg_...`) are for drivers, see the next page. `adc_init`, `adc_look` and `power_key` are only for `keys.c`. The camera as a drive or as a webcam: `usb_drive_start` and `webcam_start` in [src/services/usb.h](../../src/services/usb.h).

Next: [writing a driver of your own](own-driver.md).
