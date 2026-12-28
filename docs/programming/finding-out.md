# Finding out something new

There is no public manual for this chip, so many small things are still unknown. This page shows how to find an answer with a program of your own, and how the answer gets into the project.

[Where the questions are](#where-the-questions-are) · [The way](#the-way) · [Example 1: how long does it take?](#example-1-how-long-does-it-take) · [Example 2: how fast is an interrupt?](#example-2-how-fast-is-an-interrupt) ·
[Example 3: is it so or not?](#example-3-is-it-so-or-not) · [What works well](#what-works-well) · [What you must not touch](#what-you-must-not-touch) · [Two roles](#two-roles) · [Writing it down](#writing-it-down) ·
[Into the model](#into-the-model)

## Where the questions are

| | |
|---|---|
| the last chapter of every hardware page | a table with the question and a way to answer it: [system](../hardware/system.md#still-to-be-measured), [power](../hardware/power.md#still-to-be-measured), [display](../hardware/display.md#to-be-measured-on-the-camera), [flash chip](../hardware/flash.md#still-to-be-measured), [card](../hardware/card.md#still-to-be-measured), [image sensor](../hardware/camera.md#to-be-measured-on-the-camera), [colours](../hardware/camera-isp.md#to-be-measured-on-the-camera), [JPEG](../hardware/jpeg.md#to-be-measured-on-the-camera), [scalers](../hardware/scaler.md#to-be-measured-on-the-camera), [sound](../hardware/sound.md#still-to-be-measured), [USB](../hardware/usb.md#still-to-be-measured) |
| the summary | [overview.md](../hardware/overview.md#still-unknown) |
| every *derived* and *guess* in the pages | somebody has concluded or assumed it, but nobody has seen it on a camera. To confirm one of them is as useful as something new |

## The way

| | Step | |
|---|---|---|
| 1 | Make **one** question out of it, with a number or yes/no as the answer | not "how does the rotator work", but "how many microseconds does it take for 320 × 240 dots" |
| 2 | Read what is known: registers, clock gate, interrupt, the values on the running camera ("live") | many questions are answered already, only on another page |
| 3 | Think of **all** possible results before you measure, and what each of them would mean | if two different explanations give the same result, change the experiment |
| 4 | Write a small program that prints its result with `log_line` and ends by itself | [hello.c](first-program.md) with another inside |
| 5 | Let it run in the [model](model.md) until it does not complain any more | the model knows only what is known already, so its answer is **not** the answer. But mistakes in the program are found here, where nothing can happen |
| 6 | Let it run on the [camera](on-the-camera.md), out of the RAM. Repeat it, also after switching off and on | a value that comes only once is not a result |
| 7 | [Write it down](#writing-it-down), with how sure it is | |
| 8 | [Build it into the model](#into-the-model), with a test | from now on every program is checked against it |

## Example 1: how long does it take?

[display.md](../hardware/display.md#to-be-measured-on-the-camera) asks how long the rotator and the display block take for a picture. Both have a bit that is 1 while they work. So the program looks at these bits again and again and notes every change with its
time. This is the main part of [examples/watch.c](../../examples/watch.c):

```c
static const struct { const char *name; u32 address, mask; } watched[] = {          /* only registers that do not mind being read */
    { "rotator works", 0xC0240014, 1 },
    { "display block sends", 0xD05002C0, 1 },
};
static struct { u32 us, which, value; } seen[32];           /* first remember, print later: log_line takes longer than some of these things */

static u32 watch(u32 start, u32 us)                         /* from now on until us after start; returns the number of changes */
{
    u32 last[COUNT(watched)] = { 0 }, n = 0, i, t, v;       /* 0: a bit that is 1 already is a change, too */
    while ((t = now_us() - start) < us)
        for (i = 0; i < COUNT(watched); i++) {
            v = REG(watched[i].address) & watched[i].mask;
            if (v == last[i] || n == COUNT(seen)) continue;
            last[i] = v;
            seen[n].us = t;
            seen[n].which = i;
            seen[n++].value = v;
        }
    return n;
}
```

`lcd_show` starts a picture and returns at once; the interrupts of the driver do the rest, while `watch` looks at the bits:

```
> python examples/run.py watch
build/examples/watch.bin: 13516 bytes, 20448 in RAM
0.001 started by a restart (83)
0.479 picture 1
0.479      0 us  rotator works: 1
0.479   3001 us  rotator works: 0
0.479  10271 us  display block sends: 1
0.479  16543 us  display block sends: 0
0.620 picture 2
...
```

Three things can be read from it: the time of the rotator, the time of the display block, and the pause in between, in which the driver waits for the [pulse of the panel](../hardware/display.md#tearing). The pause is different for every picture, the two
others are not.

**These are the times of the model**, 3 ms and about 6.4 ms, which somebody has written into it as a guess. The real ones come from the camera:

```
python tools/ram.py run build/examples/watch.bin
```

*Nobody has done this yet.* With other rows in the table the same program watches other units, for example the port inputs, to find out which pin the pulse of the panel comes from.

## Example 2: how fast is an interrupt?

The chip has three slow time bases. [system.md](../hardware/system.md#timers) knows their registers, but says: "rates are not known exactly". [examples/timebase.c](../../examples/timebase.c) tries all 16 rates of the first one. For each of them it
counts the interrupts of one second and measures the distance between the first and the last one:

```c
static void tick(void)
{
    TIME_BASE = control | FLAG;                             /* writing 1 clears the flag */
    last = now_us();
    if (!count++) first = last;
}
```

The model does not contain this unit, so it answers "0 in one second" sixteen times:

```
> python examples/run.py timebase -s 20
build/examples/timebase.bin: 10140 bytes, 16672 in RAM
0.001 started by a restart (83)
0.001 the register reads 0
1.002 rate 0: 0 in one second
2.002 rate 1: 0 in one second
...
```

This proves nothing: a program with a mistake would print the same. So the unit gets into the model for a moment, with **invented** rates, see [own-driver.md](own-driver.md#a-unit-for-the-model). If the program finds exactly the invented numbers, it is right:

```
> python examples/run.py timebase -s 20 -u examples/timebase.py
...
1.002 rate 0: 1 in one second
2.002 rate 1: 2 in one second, one every 500.000 ms
3.002 rate 2: 16 in one second, one every 62.500 ms
4.002 rate 3: 1024 in one second, one every 0.976 ms
5.002 rate 4: 0 in one second
...
```

1, 2, 16 and 1024 are the numbers from `timebase.py`. Now the program may ask the camera:

```
python tools/ram.py run build/examples/timebase.bin --seconds 60
```

*Nobody has done this yet either.* What could come out, and what it would mean:

| Result | |
|---|---|
| 16 rates, all of them 32768 divided by a power of two | the page is right, the table of the rates can be written |
| other numbers | the clock behind it is another one |
| the program stops: `interrupt 22 does not end` | writing 1 does not clear the flag, so the interrupt comes again at once. The kernel has noticed it |
| 0 everywhere, the register reads back what was written | the unit works, but the number of the interrupt or the bit for it is wrong, or the unit has no clock |
| 0 everywhere, the register always reads 0 | this is not the address of the unit, or it has no clock |

## Example 3: is it so or not?

[system.md](../hardware/system.md#memory-map) assumes that the RAM is visible a second time at 0x80000000, without the cache. That would be practical: no `cache_forget` any more for small things. The heart of
[examples/speed.c](../../examples/speed.c):

```c
    *cached = 1;
    a = *cached;                                            /* now it is in the cache */
    cache_flush();                                          /* nothing is on its way to the RAM any more */
    *direct = 2;
    cache_flush();
    a = *cached;
    b = *direct;
    cache_forget(from, 32);
    c = *cached;
    log_line("the other view: %u %u %u", a, b, c);          /* 1 2 2: the RAM without the cache. 2 2 2: the RAM, but not without the cache. 1 ? 1: something else */
```

`cached` and `direct` are the same place, `direct` with 0x80000000 added. The three numbers decide it:

| a, b, c | |
|---|---|
| 1, 2, 2 | the cache has kept its old value, the RAM has the new one: the assumption is right |
| 2, 2, 2 | it is the same RAM, but the cache knows about it |
| 1, anything, 1 | the value has not reached the RAM: something else is at this address |
| the program ends here with an exception, or the chip stops | there is nothing at this address |

The model says 2 2 2. That is no answer: it has no real cache, it only checks whether the [cache rules](own-driver.md#dma-and-the-cache) are kept.

The rest of `speed.c` measures how many cycles the processor needs for an addition, for a word out of the cache, for a line out of the RAM, for a register. It shows how to measure something that is much shorter than a microsecond:

| | |
|---|---|
| repeat it 100 000 times and divide | |
| write the loop in assembler | so nobody has to guess what the compiler has made of it |
| measure the empty loop, too, and subtract it | |
| let everything run once before | then the instructions are in the cache |
| switch the interrupts off meanwhile | for at most 100 ms. The timer behind `now_us` starts again after 116 ms, and somebody has to notice that |
| put the dangerous test at the end | if the program ends there, all other results are in the log already |

```
> python examples/run.py speed
build/examples/speed.bin: 13152 bytes, 19808 in RAM
0.001 started by a restart (83)
0.006 a turn of the empty loop       2718 us, 3.91 cycles each
0.023 ... with 4 additions           8268 us, 11.90 cycles each
0.040 ... with 4 multiplications     8304 us, 11.95 cycles each
0.041 a word out of the cache         277 us, 2.43 cycles each
0.042 a new line out of the RAM       606 us, 5.32 cycles each
...
0.047 the other view: 2 2 2
0.048 a word without the cache        556 us, 4.88 cycles each
---- 49 ms: the program has given the camera back
```

The model takes 2 cycles for every instruction, whatever it does. The camera does not, so only its numbers count.

## What works well

| | |
|---|---|
| **read first** | print the register before you change it. Compare it with the "live" values of the pages |
| **change one bit at a time** | read, change, write, look, write the old value back. `reg_change(address, clear, set)` does it without disturbing the interrupts |
| give every wait a time limit | the bit that you wait for may not exist: [own-driver.md](own-driver.md#waiting) |
| measure with `now_us()` | one step is 1.8 µs (timer 3). It wraps after 71 minutes, so use differences |
| leave long results in the RAM | the log has 3 KB. Put an array into the memory, print its address, and fetch it with `python tools/ram.py read ADDRESS BYTES FILE` |
| use a second part of the camera as the measuring instrument | the microphone hears the speaker, the clock with 32768 Hz checks the timers |
| look from outside | a multimeter at the battery, a power meter in the USB line, the camera of a phone for a flickering LED |
| fill a buffer with a pattern before a unit writes into it | so you see how much it has really written, and where |
| let the unit do something that you know | a picture with four coloured areas, a tone of 1000 Hz. In a real photo no one sees a mistake of one line |
| write the program so that it says what it has **not** found | "no interrupt within 100 ms" is a result, too |

## What you must not touch

| | |
|---|---|
| the flash chip: `flash_erase`, `flash_write`, its registers at 0xC0010000, the pins 0x30 to 0x35 | a broken start means opening the camera |
| pins whose purpose nobody knows: 0x20, 0x39 and all that are not in [the list](../hardware/overview.md#pins). 0x10 only in the way that [display.md](../hardware/display.md#to-be-measured-on-the-camera) describes | they may switch a supply. Reading an input is harmless, switching an output is not |
| voltages: 0xD0000020, 0xD000004C, 0xD0000050, 0xD0000064, 0xD00000AC with other values than the known ones | too much destroys parts. Bit 0 of 0xD0000064 = 0 switches the camera off |
| the clock and the [RAM controller](../hardware/boot-rom.md#ram-controller): 0xD000005C, 0xD0200000 and up | your program runs in this RAM |
| 0x040000C0 as control value of a JPEG unit (grey file with bit 7) | the whole chip stops (*measured*) |
| registers of a unit whose clock is off | reading one can stop the whole chip. `system_init` has opened all known gates before `main_thread` begins, so this only happens if you close one |
| "let me try all values from 0 to 0xFFFFFFFF" | sooner or later one of them is in this table |

If the chip stops, nothing is broken: the watchdog restarts the camera, or you switch it off and on. Then every register has its start value again. Only what was written into the flash chip or onto the card stays, and what a wrong voltage has destroyed.

## Two roles

The rule from [CONTRIBUTING.md](../../CONTRIBUTING.md#two-roles), because it matters most here:

| You | You may write |
|---|---|
| have never looked at the machine code of the original firmware | everything: pages, model, drivers |
| have looked at it | pages in `docs/hardware/` and the model in `tests/`, in your own words, and pages or effects of your own design in `src/ui/`. **No code that has to know the hardware** |

Measuring with a program of your own, as on this page, shows the hardware and nothing of the manufacturer's program. So everybody may do it.

## Writing it down

Find the place in the page where somebody would look for it, and say **what, how much, under which conditions, how you know it**:

| Not like this | But like this |
|---|---|
| The rotator is quite fast. | 320 × 240 dots, RGB565: *N* ms from +0x14 = 1 until bit 0 is 0. *measured, five pictures, all within 10 µs* |
| Bit 4 is important. | Bit 4 = 0: the unit works, but no interrupt comes. Other effects were not seen. *measured* |
| Doesn't work. | Source format 4: the unit ends normally, all dots are 0. *measured* |

| Mark | Means |
|---|---|
| *measured* | seen on a real camera |
| *derived* | follows from how the hardware is driven |
| *guess* | fits to everything that is known, and nobody has tried it |

Then

- take the question out of the list at the end of the page, and out of the summary in [overview.md](../hardware/overview.md#still-unknown);
- correct other places that say something else. A number that stands in several pages has to change in all of them;
- if it was a mistake of a page, say so when you send it in. Somebody may have built on it.

**What does not belong into the project:** pictures and sounds that were recorded with the camera, copies of the flash chip, and everything from the manufacturer's program: listings, texts, pictures, tables. Pictures in these pages come from the
model or are drawn. If a result can only be seen in a photo, describe it in words and numbers.

## Into the model

The units of the model are Python classes, about 20 to 200 lines each: `tests/parts.py` (chip, screen, flash chip, card), `parts_camera.py`, `parts_picture.py` (JPEG, scalers), `parts_sound.py`, `parts_usb.py`. A new unit can be tried from outside with
`-u`, as in example 2; how to write one: [own-driver.md](own-driver.md#a-unit-for-the-model).

| You have found | Then |
|---|---|
| a time | change the constant in the class of the unit, and take "(guess)" out of its comment |
| a value that the part does not accept | a line `self.m.problem("...")`, so that every wrong program is found on the PC |
| a new unit | a new class, and for `examples/timebase.py`: the real rates instead of the invented ones |
| a behaviour of the camera that differs from the model | the page and the model are wrong, not the camera |

After that, `python make.py test` has to pass, and a test in `tests/` should fail without your change.

Next: back to the [list of all pages](README.md).
