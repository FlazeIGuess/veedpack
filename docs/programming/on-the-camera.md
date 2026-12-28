# Running a program on the real camera, without writing the flash chip

The program goes over the USB cable into the RAM and starts there. The flash chip, and with it the installed firmware, is not touched. Switch the camera off and on, and everything is as before.

[Is this safe?](#is-this-safe) · [What you need](#what-you-need) · [Into the rescue mode](#into-the-rescue-mode) · [Loading and starting](#loading-and-starting) · [How to get back](#how-to-get-back) ·
[Looking into the memory](#looking-into-the-memory) · [What happens inside](#what-happens-inside) · [Problems](#problems)

## Is this safe?

The RAM is lost when the camera switches off, so a mistake in a program is lost, too. A program in the RAM **cannot damage the camera as long as it does not do one of these things**:

| Do not | Because |
|---|---|
| write to the flash chip: `flash_erase`, `flash_write`, commands to 0xC0010000 | the firmware is there. A broken start of the chip can mean that the camera never starts again |
| switch the pins 0x30 to 0x35 | they belong to the flash chip |
| switch the pins 0x10, 0x20 and 0x39 to another level than the known one (1, 0, 0), or pins that are not in [the list](../hardware/overview.md#pins) | nobody knows what hangs on them |
| change voltages: other values than the known ones in 0xD0000020, 0xD0000050, 0xD0000064, 0xD00000AC | too high a voltage destroys parts |
| let the lamp of the projector burn for a long time while the camera lies in a corner or under something | heat |

**No example in this project does any of this.** Three examples write to the memory card, with the file system and without touching other files: [folder.c](../../examples/folder.c) adds a line to `HELLO.TXT`,
[photo.c](../../examples/photo.c) writes `PHOTO.JPG`, [dice.c](../../examples/dice.c) writes `VEEDPACK/DICE.TXT`. Use a card without important files while you try things.

Also read the [DISCLAIMER](../../DISCLAIMER.md). You do this at your own risk.

## What you need

| | |
|---|---|
| a camera in the rescue mode of its boot ROM | see the next chapter |
| a USB cable that carries data, plugged directly into the PC | many cables only charge |
| Windows, or Linux as root | the tool sends commands to a USB drive. On other systems it was never tried |
| `python make.py` | builds the loader, `build/loader.bin`, which the tool needs |

## Into the rescue mode

The chip contains a small fixed program, the boot ROM. In its rescue mode it shows itself to the PC as a USB drive without a medium and takes commands: write memory, read memory, jump. It cannot be erased. Details:
[boot-rom.md](../hardware/boot-rom.md#usb-rescue-mode).

| Way in | |
|---|---|
| **from the menu of the recovery** | hold SHUTTER while you switch the camera on, choose **"Help from a PC"**. The usual way when VeedPack is installed |
| from a program | it calls `rescue_mode()`, see [drivers.md](drivers.md#rescue-mode) |
| by itself | if the flash chip contains no valid program |
| with the original firmware | **not possible without opening the camera.** Its USB drive looks similar, but it only answers the first command. The tool notices that |

In the rescue mode the screen is dark and the LED is on. The PC shows the drive after about one second. Without the PC you leave the mode by holding POWER for one second: the camera switches off.

| USB numbers | |
|---|---|
| 1B3F:8006 | rescue mode, this is the right one (*measured*) |
| 1B3F:8301 | the original firmware is running (*measured*) |

## Loading and starting

First let the program run in the [model](model.md) until it does not complain any more. Then:

```
python tools/ram.py run build/examples/hello.bin --seconds 60
```

| Step of the tool | What it prints |
|---|---|
| waits up to 60 seconds for a camera in the rescue mode | |
| starts the RAM if nobody has done it, loads the loader if it is not there yet | |
| writes the program to address 0, reads it back and compares it | |
| starts it | the number of bytes and `loaded and started.` |
| waits until the camera is back in the rescue mode, 30 seconds or what `--seconds` says | `Back after` and the number of seconds |
| reads the log | all lines of `log_line`, like in the model |
| after a crash | `STOPPED:` and the reason, see [kernel.md](kernel.md#when-something-goes-wrong) |

200 KB take about a quarter of a second (*measured*: 0.9 MB per second), so the way from a change in the program to the camera is short.

While the program runs, the drive disappears from the PC, and the camera does what the program says: `hello` shows its words and waits for the keys. POWER ends every example.

## How to get back

| The program | What happens |
|---|---|
| calls `system_restart()` | the loader takes over, the camera is in the rescue mode again, the next program can come |
| crashes: `panic()`, exception | the text stands on the screen for 10 seconds, then the same |
| is busy without ever waiting | the kernel notices it after 10 seconds, then the same |
| hangs with interrupts off | the watchdog restarts the chip. The boot ROM starts the installed firmware from the flash chip; go into the rescue mode again |
| waits for something that never comes, but the kernel is alive | hold POWER for 8 seconds, if the program has called `input_init()`: the camera switches off |
| ends with `power_off()` | the camera is off, the RAM is lost |

So **every program needs a way out**. A key that calls `system_restart()` is enough, or a time limit:

```c
if (now_ms() > 20000) system_restart();
```

If the camera does not come back in time, the tool says `The camera did not come back within 30 seconds. Is the program still running?` Nothing is broken then. End the program with its key and read the log with `python tools/ram.py log`.

## Looking into the memory

After a program has ended, the RAM still contains everything except the area of the loader. So a program can leave its results in the memory, and the PC fetches them. This is the most important tool for
[finding something out](finding-out.md).

| | |
|---|---|
| `python tools/ram.py log` | the log of the last program once more |
| `python tools/ram.py read ADDRESS BYTES FILE` | copies memory into a file: a picture, a recording, a table of measured values. Address and length can be decimal or `0x...` |
| `python tools/ram.py regs ADDRESS [COUNT]` | shows registers. **Only of units whose clock is on.** Others can stop the whole chip; then switch it off and on |

An example. The program says where its picture is:

```c
log_line("the picture is at 0x%x", (u32)p);
```

Then `python tools/ram.py read 0x... 153600 picture.raw` with the number from the log, and this script makes a picture that every program can open:

```python
import array
from PIL import Image

dots = array.array("H", open("picture.raw", "rb").read())
colours = bytes(v for d in dots for v in ((d >> 11) * 255 // 31, (d >> 5 & 63) * 255 // 63, (d & 31) * 255 // 31))
Image.frombytes("RGB", (320, 240), colours).save("picture.png")
```

Pictures and sounds that were recorded with the camera stay with you: they show your room and your voice. They do not belong into the project.

## What happens inside

```
0x000000   your program, its variables, its heap
0x7E0000   the loader and its stack
0x7EF000   mailbox: the PC can ask the loader to call a function
0x7FF000   the page that nobody clears: number of crashes, last crash, log, address of the loader
0x800000   end of the RAM
```

| | |
|---|---|
| the loader | `src/drivers/rescue.c`, 1.9 KB. It makes everything quiet (light, lamp, sound, DMA), starts the USB part of the boot ROM and then calls it again and again |
| its address | stands in `SURVIVOR->loader` at 0x7FFD10. `system_restart()` jumps there if there is one; else it waits for the watchdog |
| the start of the program | supervisor mode, interrupts blocked, cache off, watchdog on: the same state as after the boot ROM has loaded it from the flash chip. USB is still switched on; nothing in the kernel minds that |
| the heap | ends at 0x7E0000, so a program does not overwrite the loader, unless a pointer is wrong. The tool then loads it again |

A program without the kernel comes back in the same way: look at 0x7FF000 for the number 0x56504B31, take the address from 0x7FFD10 and jump there. [blink.S](../../examples/blink.S) shows it.

## Problems

| Message | What to do |
|---|---|
| `No camera in rescue mode found.` | unplug the cable, switch the camera off, plug it in, choose "Help from a PC" again. Another cable, another socket, no hub |
| `The memory of the camera does not answer.` | the same |
| `The program did not arrive undamaged.` | another cable |
| `The camera did not come back within ... seconds.` | see [above](#how-to-get-back) |
| `There is no log.` | the page at 0x7FF000 was overwritten, or the camera was switched off meanwhile |
| `The program is too large.` | more than 8 192 000 bytes |
| the program runs in the model, but not on the camera | see [own-driver.md](own-driver.md#traps-of-this-chip), and what [the model cannot tell](model.md#what-it-cannot-tell) |

Next: [the kernel](kernel.md) and [the drivers](drivers.md).
