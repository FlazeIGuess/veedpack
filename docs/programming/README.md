# Programming the camera

From the first word on the screen to a firmware of your own. The guide is written for people who know some C and have never seen this chip.

[Try it](#try-it) · [The chip in ten lines](#the-chip-in-ten-lines) · [The pages](#the-pages) · [Which way is yours?](#which-way-is-yours) · [All examples](#all-examples) · [Good to know](#good-to-know)

## Try it

No camera is needed to begin. With the [tools](tools.md) on the PC, this builds a program and runs it in a [model of the camera](model.md):

```
> python examples/run.py hello -k 1000:OK 2000:POWER -p hello.png
build/examples/hello.bin: 41416 bytes, 48192 in RAM
0.001 started by a restart (83)
0.356 the picture is on the screen, 7698 KB of memory are free
1.143 OK: 1
2.034 the end
---- 2034 ms: the program has given the camera back
```

`-k` presses OK after one second and POWER after two. The lines are the log of the program with the seconds in front, and `hello.png` is what the screen shows at the end:

![The screen: Hello, This is my own program, OK: 1](images/hello.png)

The same file `build/examples/hello.bin` is also what the [real camera](on-the-camera.md) gets, over the USB cable, without changing anything in it for good.

## The chip in ten lines

| | |
|---|---|
| Processor | ARM7TDMI with 144 MHz. A usual `clang` makes code for it. No floating point, no division instruction, no memory protection |
| Memory | 8 MB RAM at address 0. A program is one file that is copied there and started at its first byte |
| There is no operating system | the program is alone with the hardware. The [kernel](kernel.md) of this project brings threads, time and memory, or you do [everything yourself](bare-chip.md) |
| Units | screen, camera, card, sound ... are controlled by registers. A register is an address: `REG(0xC0020070)` reads a timer |
| Interrupts | a unit reports that it has finished. The processor stops what it is doing and calls a function |
| DMA | units read and write the RAM themselves. The processor only tells them where |
| Cache | the processor does not see what a unit has written until it [forgets its old copy](own-driver.md#dma-and-the-cache). The most frequent mistake |
| Watchdog | restarts the chip if nobody writes a certain value from time to time. The kernel does that |
| Flash chip | contains the installed firmware. The examples never write to it |
| Boot ROM | a small program in the chip that nobody can erase. It starts the firmware, or takes commands [over USB](on-the-camera.md) |

All numbers, addresses and pins: [overview of the hardware](../hardware/overview.md).

## The pages

| | Page | What it is about | Examples |
|---|---|---|---|
| 1 | [Tools and building](tools.md) | what to install, what the build makes, the flags and why | |
| 2 | [The first program](first-program.md) | screen, log, keys, step by step | `hello` |
| 3 | [The model on the PC](model.md) | running, pressing keys, looking at the screen, what it finds and what it cannot tell | all |
| 4 | [On the real camera](on-the-camera.md) | loading a program into the RAM over USB, getting its log, coming back | all |
| 5 | [The kernel](kernel.md) | threads, time, waiting, memory, crashes | `threads`, `crash` |
| 6 | [The drivers](drivers.md) | everything that is built in, as functions | `keys` to `photo` |
| 7 | [A driver of your own](own-driver.md) | registers, interrupts, DMA, cache, traps of this chip, a unit for the model | `fade`, `nap`, `copy`, `timebase` |
| 8 | [Without the kernel](bare-chip.md) | the smallest programs for the bare chip, start code, stacks | `blink`, `ticks`, `bare` |
| 9 | [Programs for the memory card](card-programs.md) | games and tools that the firmware starts from the card | `dice`, `snake` |
| 10 | [Where everything is in the firmware](firmware-map.md) | all files; how to add a page, a setting, an effect | `page`, `effect` |
| 11 | [Finding something out](finding-out.md) | measuring what nobody knows yet, and writing it down | `watch`, `timebase`, `speed` |

## Which way is yours?

| You want to | Read |
|---|---|
| write a game or a small tool | [1](tools.md), then directly [9](card-programs.md). With pictures or sound: the parts of [6](drivers.md) that you need |
| change VeedPack or add something | [1](tools.md), [2](first-program.md), [3](model.md), [10](firmware-map.md), and [5](kernel.md) and [6](drivers.md) to look things up |
| use a part of the chip that has no driver | [1](tools.md) to [5](kernel.md), [7](own-driver.md), then the page of the part in [docs/hardware](../hardware/README.md) |
| write your own firmware | [1](tools.md), [3](model.md), [8](bare-chip.md), [7](own-driver.md), then [system.md](../hardware/system.md) and [boot-rom.md](../hardware/boot-rom.md) |
| find out how the hardware works | [1](tools.md) to [4](on-the-camera.md), [11](finding-out.md) |
| only look what the camera can do | the [overview](../hardware/overview.md) and the examples of [6](drivers.md) in the model |

## All examples

Each one is a complete program in one file. The first lines of the file say how to start it, which keys it knows, and which page explains it.

| Program | Shows | Page |
|---|---|---|
| [hello.c](../../examples/hello.c) | words on the screen, the log, a key | [2](first-program.md) |
| [keys.c](../../examples/keys.c) | all six keys, LED, lamp of the projector, battery | [6](drivers.md#keys) |
| [drawing.c](../../examples/drawing.c) | moving pictures with two buffers, pictures per second | [6](drivers.md#drawing) |
| [clock.c](../../examples/clock.c) | the clock that goes on while the camera is off | [6](drivers.md#clock-and-alarm) |
| [card.c](../../examples/card.c) | the memory card without a file system | [6](drivers.md#memory-card) |
| [folder.c](../../examples/folder.c) | files and folders | [6](drivers.md#files) |
| [chip.c](../../examples/chip.c) | reading the flash chip | [6](drivers.md#flash-chip) |
| [live.c](../../examples/live.c) | live picture | [6](drivers.md#camera) |
| [photo.c](../../examples/photo.c) | taking a photo, writing it as a file, showing it | [6](drivers.md#jpeg-and-other-sizes) |
| [tone.c](../../examples/tone.c) | a melody, calculated while it is being played | [6](drivers.md#speaker) |
| [microphone.c](../../examples/microphone.c) | how loud it is | [6](drivers.md#microphone) |
| [threads.c](../../examples/threads.c) | threads, queue, lock, semaphore | [5](kernel.md#an-example-with-everything) |
| [crash.c](../../examples/crash.c) | what happens after a mistake | [5](kernel.md#when-something-goes-wrong) |
| [fade.c](../../examples/fade.c) | a timer with an interrupt, an LED that dims | [7](own-driver.md#interrupts) |
| [nap.c](../../examples/nap.c) | a thread sleeps until a unit has finished | [7](own-driver.md#a-thread-that-waits-for-a-unit) |
| [copy.c](../../examples/copy.c) | DMA, and what the cache has to do with it | [7](own-driver.md#dma-and-the-cache) |
| [blink.S](../../examples/blink.S) | 280 bytes of assembler, a pin | [8](bare-chip.md#blinks-one-pin) |
| [ticks.c](../../examples/ticks.c) | an interrupt without the kernel | [8](bare-chip.md#ticksc-an-interrupt) |
| [bare.c](../../examples/bare.c) | the start of the chip and a picture, without the kernel | [8](bare-chip.md#barec-a-picture) |
| [dice.c](../../examples/dice.c) | a program for the card, with a file | [9](card-programs.md#an-example) |
| [snake.c](../../programs/snake.c) | a game for the card | [9](card-programs.md#trying-it-on-the-pc) |
| [page.c](../../examples/page.c) | a new page of the firmware | [10](firmware-map.md#a-new-page) |
| [effect.c](../../examples/effect.c) | a new effect for the live picture | [10](firmware-map.md#a-new-effect) |
| [watch.c](../../examples/watch.c) | when does a register change? | [11](finding-out.md#example-1-how-long-does-it-take) |
| [timebase.c](../../examples/timebase.c), [timebase.py](../../examples/timebase.py) | a unit that nobody has used yet, and its class for the model | [11](finding-out.md#example-2-how-fast-is-an-interrupt), [7](own-driver.md#a-unit-for-the-model) |
| [speed.c](../../examples/speed.c) | how fast are processor and memory? | [11](finding-out.md#example-3-is-it-so-or-not) |
| [run.py](../../examples/run.py) | builds and runs them | [3](model.md#running-a-program) |

## Good to know

- **Every output in these pages comes from a real run** in the model. The sizes of the files change a little whenever somebody improves a driver. Times that were measured on a camera are marked *measured*; what the model says about time is only a rough idea, see [what it cannot tell](model.md#what-it-cannot-tell).
- **So far the examples have only run in the model.** Kernel and drivers have also run on a real camera, out of the RAM. If an example behaves differently there, that is worth a report.
- The marks *measured*, *derived* and *guess* mean the same as in the [pages about the hardware](../hardware/README.md#how-these-pages-are-made).
- **No example writes to the flash chip or switches a pin or a voltage that nobody knows.** `folder`, `photo` and `dice` write files to the memory card.
- **No pictures and no sounds that were recorded with a camera** belong into `docs/` or `examples/`: they show somebody's room and contain somebody's voice. All pictures here come from the model, which films a drawn test chart.
- You may use the examples for everything, also as the beginning of your own program: [MIT licence](../../LICENSE).
- A mistake in a page, or a step that did not work? That is worth reporting. How to contribute: [CONTRIBUTING.md](../../CONTRIBUTING.md).

Begin here: [tools and building](tools.md).
