# The model of the camera on the PC

`tests/machine.py` is a camera made of software. It runs the same file that runs on the real camera, with screen, keys, memory card, image sensor, microphone and speaker.
No camera is needed, nothing can break, and it complains about mistakes that a real part would answer with silence.

[Running a program](#running-a-program) · [What it finds](#what-it-finds) · [A test of your own](#a-test-of-your-own) · [How it works](#how-it-works) · [What it cannot tell](#what-it-cannot-tell)

## Running a program

`examples/run.py` builds a program and lets it run in the model. NAME is a file in `examples/` without its ending, or the path of a program somewhere else in the project.

| | |
|---|---|
| `python examples/run.py NAME` | builds it, lets it run for 3 seconds and shows the log |
| `-s 10` | 10 seconds of the camera's time |
| `-k 1000:OK 2000:LEFT+RIGHT:800` | keys: OK after 1000 ms, LEFT and RIGHT together from 2000 ms on for 800 ms. Without the last number a key is down for 100 ms. Names: `OK` `PROJECTOR` `LEFT` `RIGHT` `POWER` `SHUTTER` |
| `-p end.png 1500:early.png` | saves the screen as a picture, at the end or after 1500 ms. It is what a person sees: black while the light is off |
| `-c notes.txt photo.jpg` | puts a memory card with these files into the slot (64 MB, FAT32). `-c` alone: an empty card. Without `-c` there is no card |
| `-o FOLDER` | afterwards copies the files of the card into this folder |
| `-w tone.wav` | what the speaker has played |
| `--pins` | also tells when LED, light of the screen and lamp go on and off |
| `--chip` | the program is in the flash chip and the boot ROM loads it, instead of a start in the RAM |
| `-u timebase.py` | gives the camera a unit that the model does not have yet, written in Python: [own-driver.md](own-driver.md#a-unit-for-the-model) |
| `-b` | only builds |

The numbers in front of the lines of the log are seconds of the camera, not of the PC. The model needs a fraction of a second up to about ten seconds for one of them; most when the program calculates all the time or when the image sensor is on.

The last line says how it ended:

| | |
|---|---|
| `the program has given the camera back` | it has called `system_restart()`. Like on the camera with a program that was loaded over USB |
| `the program is still running` | the time was over |
| `the camera is off` | `power_off()`, or the supply was not held |
| `the watchdog has restarted the camera` | nobody has fed it for a second. After `system_restart()` with `--chip` that is the normal end |
| `the program has stopped. ...` | `panic()`. Below stands the whole text of the crash, with the names of the functions, see [kernel.md](kernel.md#when-something-goes-wrong) |
| `stopped: access to ...`, `stopped: Invalid instruction ...` | the processor has met an address or an instruction that does not exist. The model ends there and prints all registers; on the camera the kernel would show its text |

The result of the command is 0 if everything was fine and 1 after a crash or a complaint, so it can be used in scripts.

## What it finds

A real part does not say what is wrong. It does nothing, or something strange, or it works today and not tomorrow. The model writes down every step that the real part would not accept or that [the pages about the hardware](../hardware/README.md)
do not allow.

An example. [copy.c](../../examples/copy.c) lets the DMA write into the RAM and reads the result. If LEFT is held, it leaves out one step: the processor is not told to forget what its cache knows about this place.

```
> python examples/run.py copy -k 100:LEFT:300
build/examples/copy.bin: 14996 bytes, 22944 in RAM
0.001 started by a restart (83)
0.215 memcpy: 279 us, meanwhile 0 rounds of the other thread. All right
0.224 dma_copy: 0, 913 us, meanwhile 14170 rounds of the other thread. All right
0.225 copy_by_hand: 0. All right
---- 225 ms: the program has given the camera back
The real parts would not have accepted this:
    225.1 ms: reads 5540, which a unit has written, without forgetting the cache (pc 000008B0)
```

The program itself says "All right", because the model has no cache with old data in it. On the camera the same program would compare old data, sometimes. `pc` is the place in the program; the [map file](tools.md#what-comes-out) tells
which function that is.

| Part | Some of the things it complains about |
|---|---|
| cache | the processor reads what a unit has written, without forgetting the range first. Every read is checked. Forgetting counts if it happens after the unit has finished, or before it starts, as long as nobody reads the range in between |
| DMA | started with its old flag, wrong address, wrong count, a control value that nobody has tried |
| screen | a picture before the panel is awake, another picture while one is being sent, a unit that was not set up |
| flash chip | a command while the chip is busy, writing without permission, writing across the end of a page |
| memory card | a command while the card is busy, faster than 400 kHz before it is started, wrong length, blocks behind the end |
| image sensor | registers that did not get their value, orders too soon after the clock was switched on, a second list for the I²C unit without a reset |
| camera, JPEG, scalers, sound | wrong order of the steps, addresses and sizes that are not multiples of what the unit wants, control bits that nobody has tried |
| always-on part | the next access before the last one is finished |
| watchdog | control without the two keys, wrong value for feeding |

Accesses to units that are not modelled are allowed; they are counted in `m.unknown`.

A test can also let something go wrong, for example the image sensor: `m.part(TwoWire).sensor.regular = False` and from now on it sends something, but no pictures; `.spoilt = 2` and that happens at the next two starts. Other parts have such switches, too, they are
explained at the top of `tests/parts*.py`.

## A test of your own

The model is a Python class. This script presses a key and looks for the answer on the screen. It lies in the main folder of the project:

```python
import sys
sys.path[:0] = ["tests", "examples"]
import run                                                  # examples/run.py
from look import find
from machine import Machine

path = "examples/hello.c"
name = run.build(path, open(path).read())
m = Machine(open("build/%s.bin" % name, "rb").read())

m.run(600)                                                  # 600 ms of the camera's time
assert m.light(), "the light is off"
x, y, colour, font = find(m.dots(), "Hello")
print("Hello is at %d, %d in %s, font %s" % (x, y, colour, font))

m.press("OK")                                               # down for 100 ms, then 100 ms nothing
assert find(m.dots(), "OK: 1"), "the click did not arrive"
assert not m.problems, m.problems
print("fine after %.0f ms" % m.ms)
```

```
Hello is at 128, 80 in WHITE, font large
fine after 800 ms
```

| | |
|---|---|
| `Machine(image)` | the program is in the RAM at address 0 and starts there |
| `Machine(flash=image); m.boot()` | the start of the real camera: the boot ROM loads the program from the flash chip. `m.boot()` again = a restart, the RAM keeps its content |
| `m.run(ms)`, `m.run(ms, until=function)` | goes on. With `until` it stops and returns True as soon as the function is true |
| `m.ms` | time since the start |
| `m.over` | why the program does not run any more: `None`, `"off"`, `"watchdog"`, `"usb"` (the boot ROM has found no program) |
| `m.problems`, `m.strict = True` | the list of complaints; strict: the first one stops everything |
| `m.press("OK", "LEFT", ms=100, after=100)`, `m.keys` | keys. `m.keys` is the set of those that are down |
| `m.screen()`, `m.picture()` | what a person sees; what is in the memory of the panel, also in the dark. Pictures of the package Pillow |
| `find(m.dots(), "Settings", colour="BLACK")` | looks for words in the fonts of the firmware; `None` = they are not there |
| `m.light()`, `m.lamp()` | light of the screen, lamp of the projector |
| `m.card = Card(bytearray(...))`, `m.card = None` | card in, card out. `fatimage.make(64, {"A.TXT": b"..."})` makes the content |
| `m.battery = 440`, `m.usb = 1` | raw value of the battery; the cable is plugged in |
| `m.scene = lambda ms: ...` | what is in front of the camera: an array of 720 × 1280 × 3 bytes. Without it a test chart with a moving square |
| `m.brightness = 0.1` | light in the room |
| `m.voice = lambda t, n, rate: ...` | what the microphone hears: n samples from second t on. Without it a tone of 440 Hz |
| `m.part(Speaker).sound()` | what was played: a list of time, rate, volume and samples. `Speaker` is in `parts_sound.py` |
| `m.read(address, bytes)`, `m.r32(address)`, `m.w32(address, value)` | the memory. `make.symbols(name)` gives the addresses of functions and variables |

The tests of the project (`tests/test_*.py`) work in this way, and new code comes with a test.

## How it works

| | |
|---|---|
| processor and memory | the emulator [Unicorn](https://www.unicorn-engine.org) executes the machine code |
| units | `tests/parts*.py`: one class for each, written from the [pages about the hardware](../hardware/README.md). A read or write in the range of a unit calls its `read` or `write` |
| time | is counted, not measured: 2 cycles of 144 MHz for each instruction, on average. The same program with the same keys gives the same result every time |
| waiting | feeding the watchdog outside of an interrupt means "I have nothing to do". Then the model jumps to the next moment at which something happens. The idle thread does that, and a [program without the kernel](bare-chip.md) should do it in its waiting loops, too |

How to add a part that is missing: [own-driver.md](own-driver.md#a-unit-for-the-model).

## What it cannot tell

The model knows what is written on the pages about the hardware, and no more. If model and camera behave differently, the page and the model are wrong.

| | In the model | On the camera |
|---|---|---|
| how long calculations take | 2 cycles for each instruction, whatever it does | it depends on the cache and the RAM. Copying large pieces takes longer for sure: 256 KB in 0.28 ms, as in the example above, is more than any RAM of this kind can do (*guess*) |
| pulse of the screen | 60 per second | 47.9 per second (*measured*) |
| sending a picture | 6.4 ms (*guess*) | not measured yet; [watch.c](finding-out.md#example-1-how-long-does-it-take) can do it |
| a quarter turn by the rotator | 3 ms (*guess*) | the same |
| erasing 4 KB and writing 256 bytes of the flash chip | 50 ms and 0.7 ms (*guess*) | unknown |
| watchdog | 1 second (*guess*) | unknown |
| JPEG, scaler, image sensor, sound, card | times from measurements | |
| old data in the cache | never appear, only the rule is checked | appear by chance |
| voltage, current, heat | not there | |
| USB | with `run.py` only the bit that tells whether the cable is plugged in. A test can add the unit and a computer: `tests/parts_usb.py`, `tests/computer.py` | drive and webcam work with a real computer |
| copying rectangles by DMA | not there | |
| photos | packed and unpacked by a library, so the files are not equal bit by bit | |

So a program that runs in the model without complaints usually runs on the camera, too, but the last test is always [the real one](on-the-camera.md).

Next: [running it on the camera](on-the-camera.md).
