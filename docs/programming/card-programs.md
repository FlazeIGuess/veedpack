# Programs for the memory card

A program on the card is started from the menu of the firmware and uses its functions: screen, letters, keys, sound, files, camera. Nothing has to be installed, and the flash chip is never written. For games, small tools and effects this is
the shortest way.

[In five steps](#in-five-steps) · [The smallest program](#the-smallest-program) · [An example](#an-example) · [Keys and the end](#keys-and-the-end) · [All functions](#all-functions) · [Recipes](#recipes) ·
[What it has to give back](#what-it-has-to-give-back) · [Trying it on the PC](#trying-it-on-the-pc) · [The file](#the-file) · [Problems](#problems)

## In five steps

| | |
|---|---|
| 1 | write `hello.c`. It includes [sdk/veedpack.h](../../sdk/veedpack.h), the only file that it needs |
| 2 | `python tools/program.py hello.c -n "Hello"` makes `HELLO.VPP` in the current folder. [Tools](tools.md) |
| 3 | try it on the PC: `python examples/run.py hello.c -k 1000:POWER -p hello.png` |
| 4 | copy `HELLO.VPP` into the folder `VEEDPACK` of the memory card |
| 5 | on the camera: Extras → Programs → Hello |

## The smallest program

```c
#include "veedpack.h"

void program(void)
{
    u32 k = 0;
    while (k != GONE && k != (KEY_CLICK | KEY_POWER)) {
        u16 *p = picture();                                 /* a black one */
        text(p, 14, 100, "Hello", LARGE, WHITE);
        show(p);
        k = key(100);                                       /* waits for at most 0.1 s */
    }
}
```

The program ends when `program()` returns; then the list appears again. Nearly every program looks like this: a loop that draws, shows, and asks for a key.

268 bytes are enough for it, because the letters and everything else are already in the camera.

## An example

[examples/dice.c](../../examples/dice.c): OK throws the dice, POWER ends the program. It remembers in a file how often it has been thrown.

```c
void program(void)
{
    u32 number = 1, k = 0, i;
    bool changed = false;
    load();
    draw(number);
    while (k != GONE && k != (KEY_CLICK | KEY_POWER)) {     /* GONE: the camera switches off or somebody wants to take a photo. End at once */
        k = key(1000);
        if (k != (KEY_CLICK | KEY_OK)) continue;
        play_signal(SIGNAL_KEY);
        for (i = 0; i < 12; i++) { number = 1 + rnd() % 6; draw(number); sleep_ms(20 + i * 10); }
        throws++;
        changed = true;
        draw(number);
    }
    if (changed && !save()) note("Not saved", "The card is full or", "write protected.");
}
```

```
> python examples/run.py dice -s 6 -k 500:OK 2500:OK 4500:POWER -p 4300:dice.png -o dice
dice for the card: 1248 bytes
0.001 started by a restart (83)
0.002 the clock has lost the time
4.726 the program has ended
---- 4727 ms: the program has given the camera back
```

![The screen: a white square with four red dots, below it: Thrown 2 times](images/dice.png)

A game with movement, sound and an effect: [programs/snake.c](../../programs/snake.c), 3524 bytes.

![The screen: the snake with a trail that gets darker and redder, a green piece of food, Points 0, Best 0](images/snake.png)

## Keys and the end

`key(ms)` waits for a key, but not longer than `ms`. It returns an event plus a key, for example `KEY_CLICK | KEY_OK`, or 0 if nothing has happened. The events `KEY_PRESS` `KEY_CLICK` `KEY_HOLD` `KEY_REPEAT` `KEY_UP` are explained in
[drivers.md](drivers.md#keys).

**`GONE` means: return at once.** Close files, give everything back, no questions to the user. The camera is about to switch off, or something else needs it. From then on every call of `key` returns `GONE`.

The firmware does some work inside of `key`, so **call it at least once per second**:

| When | What happens |
|---|---|
| POWER is held | `GONE`, the camera switches off |
| PROJECTOR is held | the lamp goes on or off; the program gets 0 |
| the battery is empty | `GONE` |
| a computer has been connected | `GONE`, except if the program has called `busy()` within the last second |
| nobody touches a key | after some time the screen goes dark, later the camera switches off (`GONE`). Both times are in the settings, 1 and 5 minutes at the start. `busy()` prevents the second one, `wake()` both |
| a key while the screen is dark | only switches the screen on; the program gets 0 |
| the alarm clock rings | its page is on the screen until somebody presses a key, for a minute at most. So draw your picture again from time to time, not only when something has changed, and never call `key` between `picture` and `show`: both pages would be drawn into the same picture |

POWER, pressed shortly, belongs to the program and should lead back to the list, as everywhere in the camera. All other keys can be used as you like, SHUTTER, too.

A program that never calls `key` can only be stopped by holding POWER for 8 seconds.

## All functions

The names are macros for the entries of a table that the firmware hands over. **New versions only add something at its end**, so an old program keeps running with a new firmware. A program that uses a new entry can ask:

```c
if (veedpack->bytes < sizeof *veedpack) { note("Too old", "This program needs a newer", "version of VeedPack."); return; }
```

Results of type `int`: 0 or more = fine, less than 0 = one of the errors `E_...` in [kernel.md](kernel.md#small-library).

**Time and memory**

| | |
|---|---|
| `now_ms()` | milliseconds since the camera was switched on. Compare only differences |
| `sleep_ms(ms)` | waits. Better `key(ms)`, which notices the keys meanwhile |
| `date_now(&d)` | date and time, `struct date` with `year` `month` `day` `weekday` (0 = Monday) `hour` `minute` `second` |
| `mem_alloc(bytes)`, `mem_free(p)` | memory, not cleared; 0 = there is not enough |
| `mem_available()` | free bytes, in the model 7.4 MB |
| `fmt(out, size, "%d", ...)` | numbers and texts into a string: `%d %u %x %c %s %%`, width, leading zeros |
| `rnd()` | a random number of 32 bits. `rnd() % 6` = 0 to 5 |
| `memcpy` `memmove` `memset` `memcmp` `strlen` `strcmp` | as usual |

**Screen**: 320 × 240 dots, `p[y * W + x]`, colours with `RGB(r, g, b)` or `BLACK` `WHITE` `AMBER` `ORANGE` `RED` `EMBER`

| | |
|---|---|
| `picture()` | a black picture to draw in |
| `show(p)` | puts it on the screen and waits, if necessary, until the one before has been sent. The screen of the camera takes 47.9 pictures per second (*measured*) |
| `text(p, x, y, "words", font, color)` | x, y = upper left corner. Fonts: `SMALL` `MEDIUM` `LARGE` `NUMBERS` (only digits, point, colon). Returns the x behind the last letter; with `p` = 0 it draws nothing, so `text(0, 0, 0, s, MEDIUM, 0)` is the width |
| `box(p, x, y, w, h, color)` | a filled rectangle |
| `frame(p, x, y, w, h, thick, color)` | only its border |
| `shade(p, x, y, w, h, 1)` | makes a part of the picture half as bright, 2: a quarter |
| `feed(p, before, angle, scale, x, y)` | the effect of the snake: the picture before, smaller, turned, darker and redder. Keep a copy of your last picture for it |
| `draw_photo(p, "C:/DCIM/...", zoom, x, y)` | a JPEG file. Zoom in percent, 100 = the whole photo; x, y = what is in the middle, 0 to 1000 |
| `note(title, line, line)` | a page with a text that waits for a key |
| `lamp_set(on)`, `lamp_get()` | the lamp of the projector |

**Keys**

| | |
|---|---|
| `key(ms)` | see [above](#keys-and-the-end) |
| `keys_down()` | sum of the keys that are down now, for steering in a game |
| `busy()` | "I am working": call it at least once per second, and the camera does not switch itself off |
| `wake()` | like a key: the screen stays on, too |

**Sound**

| | |
|---|---|
| `play_signal(SIGNAL_KEY)` | `SIGNAL_KEY` `SIGNAL_SHUTTER` `SIGNAL_START` `SIGNAL_STOP` `SIGNAL_DONE` `SIGNAL_ALARM`. The last one repeats itself until `SIGNAL_NONE` |
| `play_sound(rate, fill)` | 8000 to 48000 samples per second, 16 bits, one channel. `fill(to)` is called again and again and writes the next 256 samples. `play_sound(0, 0)` = the end |

**Files**, with paths like `"C:/VEEDPACK/DICE.TXT"`

| | |
|---|---|
| `file_open(&f, path, mode)` | mode: `FILE_READ`, `FILE_WRITE`, plus `FILE_CREATE` (if it does not exist), `FILE_EMPTY` (cut it to 0 bytes), `FILE_APPEND` (start at the end) |
| `file_read(f, to, bytes)`, `file_write(f, from, bytes)` | the number of bytes, or an error |
| `file_seek(f, position)`, `file_tell(f)`, `file_size(f)` | |
| `file_close(f)` | look at the result after writing: only now the file is complete |
| `file_remove(path)`, `folder_make(path)` | |
| `folder_open(&d, path)`, `folder_next(d, &e)`, `folder_close(d)` | one entry after the other; 1 = there was one, 0 = the end |

**Camera**

| | |
|---|---|
| `camera_start(960)` | starts the image sensor. With 1280 there are black bars above and below |
| `camera_picture(ms)` | the newest picture, 320 × 240; 0 = none came in time. You may draw in it and show it |
| `camera_stop()` | |

**Threads**

| | |
|---|---|
| `thread_start(name, run, arg, prio, stack_bytes)` | something that happens at the same time. Priority 4 = like the program, 5 = before it. 0 = not enough memory |
| `sem_wait(&s, ms)`, `sem_post(&s)` | waits until somebody has called `sem_post`; false = the time is over. A `static struct sem` needs no preparation |

There is no floating point and no other library. Microphone, log, flash chip and USB are not in the table.

## Recipes

All of them have run in the model. Names that are not in the [list of functions](#all-functions), like `step`, `line`, `next` or `start`, are functions and variables of your own program.

**A game with a steady speed.** The time decides about the next step, not the number of pictures:

```c
while ((k = key(5))) if (k == GONE || k == (KEY_CLICK | KEY_POWER)) return;
if (now_ms() - next < 100) continue;                /* ten steps per second, however long the drawing takes */
next += 100;
step();
```

**A tone.** `fill` is called by another thread that must not wait: no `key`, no `sleep_ms`, no files. For music from a file read ahead in the main program.

```c
static u32 position;

static void fill(s16 *to)                                   /* 440 Hz, not too loud */
{
    u32 i;
    for (i = 0; i < 256; i++) {
        position = (position + 440) % 16000;
        to[i] = position < 8000 ? 3000 : -3000;
    }
}
```

```c
int r = play_sound(16000, fill);
```

**Live picture of the camera:**

```c
while (k != GONE && k != (KEY_CLICK | KEY_POWER) && now_ms() - start < 1500) {
    u16 *p = camera_picture(100);                       /* the newest one, 0 = none within 100 ms */
    if (p) {
        text(p, 14, 14, "Live", MEDIUM, WHITE);
        show(p);
    }
    busy();                                             /* nobody touches the camera, but it is needed */
    k = key(0);
}
camera_stop();
```

**All files of a folder.** `struct entry` has 272 bytes, so it does not belong on the stack of a small thread:

```c
struct entry *e = mem_alloc(sizeof *e);
```

```c
if (e && folder_open(&d, "C:/") >= 0) {
    while (folder_next(d, e) > 0) if (!e->folder) line(e->name);
    folder_close(d);
}
mem_free(e);
```

**Work in the background:**

```c
static struct sem done;
static u32 result;

static void work(void *none)
{
    (void)none;
    sleep_ms(300);                                          /* something that takes long */
    result = 42;
    sem_post(&done);
}
```

```c
if (thread_start("work", work, 0, 4, 1024)) ok = sem_wait(&done, 2000);
```

## What it has to give back

Before `program()` returns:

| | |
|---|---|
| sound | `play_sound(0, 0)` |
| camera | `camera_stop()` |
| memory | `mem_free` for every `mem_alloc`. What is forgotten is lost until the camera is switched off; the log says how much it was |
| files, folders | `file_close`, `folder_close` |
| threads | all have ended. Their code disappears together with the program |
| lamp | off again, if the program has switched it on |

**A program from the card can do everything with the camera.** Nothing protects the memory or the registers, so a mistake can stop the camera; then it shows what has happened and starts again after ten seconds. Only start programs you
trust, and do not write to registers: the firmware is using the same units.

## Trying it on the PC

`python examples/run.py FILE.c` recognizes a program with `#include "veedpack.h"` and `void program(void)`. It packs it, puts it on a memory card, and starts it from there with the same code as the page "Programs" of the firmware. For the first run the whole
firmware is compiled, that takes about half a minute; after that some seconds.

| To see what it does | |
|---|---|
| screen | `-p 1000:early.png late.png` |
| variables | there is no log for programs from the card. Write them on the screen with `fmt` and `text`, or into a file |
| files that it writes | `-o FOLDER` copies all files of the card there afterwards |
| files that it reads | `-c photo.jpg` puts them on the card |
| sound | `-w sound.wav` |

What the model can and cannot tell: [model.md](model.md#what-it-cannot-tell).

## The file

`python tools/program.py FILE.c [MORE.c ...] [-n "Name"] [-s STACK] [-o OUT.VPP]`

| Option | |
|---|---|
| `-n` | the name in the list, ASCII, 27 letters at most. Without it: the name of the file |
| `-s` | bytes for the stack, 8192 without this option. The smallest possible value is 4096 |
| `-o` | the file. Without it: the first 8 letters of the name of the source, in capitals, with `.VPP`, in the current folder |

Nobody knows beforehand at which address there will be free memory. So the program is linked for address 0, and the file contains a list of all places with an address in them. The firmware loads it, adds the real address there, sets the variables to 0 and starts a
thread.

| Offset | Bytes | |
|---|---|---|
| 0 | 8 | `VPROGRAM` |
| 8 | 4 | 1 = this format |
| 12 | 4 | bytes of the program with its constants |
| 16 | 4 | bytes for variables that begin with 0 |
| 20 | 4 | where it starts, counted from its beginning |
| 24 | 4 | number of places |
| 28 | 4 | bytes for the stack |
| 32 | 4 | CRC-32 of everything after the head |
| 36 | 28 | name, filled up with 0 |
| 64 | | the program, then the places, 4 bytes each |

All numbers begin with the lowest byte. Program and variables may have 6 MB each, as far as there is so much memory. The list shows up to 60 programs from the folder `VEEDPACK`, sorted by name; folders inside of it are not searched. The ending `.VPP` is only for
people, the firmware looks at the head.

## Problems

| | |
|---|---|
| `undefined symbol: __aeabi_fmul`, `__aeabi_ui2f` | a `float` or `double` somewhere. Calculate with integers: thousandths, or 65536 = 1.0 |
| `call to undeclared function 'malloc'`, `'printf'` | they do not exist: `mem_alloc`, `fmt` |
| the program is not in the list | it is not in the folder `VEEDPACK`, or the file was cut off while it was copied |
| "It did not start", "The file is damaged or for another version." | the checksum is wrong. Make the file again |
| "It did not start", "It needs more memory than the camera has." | make large arrays smaller, or get them with `mem_alloc` and give them back early |
| the camera cannot be switched off while the program runs | it does not call `key`, or ignores `GONE` |
| the camera shows "VeedPack has stopped" | [kernel.md](kernel.md#when-something-goes-wrong) explains the text. `program:` in the first line is the thread of the program from the card |
| the sound crackles | `fill` takes too long. 256 samples have to be ready within 5 ms at 48000, within 16 ms at 16000 samples per second |

Next: [where everything is in the firmware](firmware-map.md).
