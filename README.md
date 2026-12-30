# VeedPack Firmware

A complete, free firmware for a small camera with a built-in projector. **Video + Projector + Feedback:** point the projector at the wall, point the camera at the picture, and the loop begins.

It is written from zero: it contains no code, no icons, no texts and no sounds of the manufacturer's program. So everybody can use, read, change and share it. What is the same are numbers that the hardware needs, for example the [start values](docs/hardware/README.md) of the image sensor and the screen.

> [!CAUTION]
> ## USE AT YOUR OWN RISK. NO WARRANTY. NO LIABILITY.
>
> **Installing another firmware can brick your camera.** Then it does not start any more, maybe forever. It will most likely end the warranty.
>
> **As far as the law allows, the authors and contributors are not liable for any damage:** not for bricked or broken devices, not for lost photos and data, not for injuries, fire or
> anything else. You alone decide to do this, and you alone bear the risk.
>
> **Read the complete [DISCLAIMER](DISCLAIMER.md) first. If you do not agree with it, do not install this firmware.**

## What works

**Version 0.1.0-beta is being built. There is no file to install yet.** So far everything has run out of the memory of the camera; nothing has been written into a real flash chip.

| | On the real camera | In the model on the PC |
|---|---|---|
| Start, home page, battery, clock, projector lamp | yes | yes |
| Live picture with effects, on the screen and on the wall | yes | yes |
| Photos with zoom, self-timer and series; album, slide show | yes | yes |
| Videos with sound, music | yes | yes |
| Settings, stopwatch, countdown, calculator, calendar, programs from the card | yes | yes |
| USB drive and webcam | yes | yes |
| Recovery menu, copying the whole chip to a PC | yes | yes |
| Alarm clock that switches the camera on, loop recording, formatting a card | not tried yet | yes |
| Installing, updating, the way back to another firmware | not tried yet | yes |

Not planned: the games and the colour filters of the original.

**Only real pictures.** The original offers photos with up to "48M", but it only enlarges them: the image sensor has 1280 × 720 dots. VeedPack saves every photo and video in the size it really has, and shows this size on the screen:
960 × 720 or 1280 × 720 dots, 320 × 240 with an effect. With zoom it saves only the dots that are really there.

**First the original is saved, then VeedPack is installed.** We may not give the original firmware away, so our tools save yours and do not install anything before the copy has been checked. *Settings → Back to the original* puts it back, and the camera becomes exactly what it was. For this the camera has to be opened once: [docs/install.md](docs/install.md).

## Which camera?

| | |
|---|---|
| Name on the box | Video Projector Camera |
| Model number | 211737 |
| Brand | Vision Products, sold by Action |
| Inside | Generalplus GPCV2247F, 8 MB flash chip, screen with 320 × 240 dots |

The same model may be sold with another board inside. Then this firmware does not fit.

## How it stays free

There is no public manual for the chip, so two roles are kept apart. One describes how the hardware works, in its own words: [docs/hardware](docs/hardware/README.md). The other one has never seen the manufacturer's program and
writes from those pages everything that has to know the hardware: the kernel, the drivers, the file system, USB, music and films. The pages on the screen, the effects and the tools are a design of our own.
Please keep it like that: [CONTRIBUTING.md](CONTRIBUTING.md).

## Build and test

You need Python 3.10 or newer and clang with lld (for example from the Android NDK). The tests also need the Python packages `unicorn`, `pillow` and `numpy`.

```
python make.py          builds build/
python make.py test     runs all tests in a model of the camera on the PC, about 20 minutes
```

| Folder | |
|---|---|
| [docs](docs/README.md) | installing, the hardware of the camera, how to program it, design |
| [examples](docs/programming/README.md#all-examples) | small programs, each shows one thing |
| [sdk](sdk), [programs](programs) | for programs that start from the memory card |
| src/kernel | threads, time, interrupts, memory |
| src/drivers | everything that touches registers |
| src/files, src/services | file system, settings, installing firmware |
| src/ui | drawing, lists, pages |
| src/recovery | the small program that repairs and installs |
| tools | packing, saving the original over USB, running a program without installing it |
| tests | a model of the camera and the tests that run in it |

## Licence

[MIT](LICENSE). The letters are drawn from the font Aileron by Sora Sagano (CC0). This project has no connection to the manufacturer or the sellers of the camera, see [NOTICE](NOTICE).
