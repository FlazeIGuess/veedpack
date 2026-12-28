# Roadmap to 0.1.0-beta

Everything the original firmware can do is on this page, plus what comes on top. A step is finished when it works **on the real camera**, not when the code exists.
States: *camera* = runs on the real camera, out of its memory, nothing is installed · *model* = runs in the model on the PC and has to be tried on the camera · *open* · *not planned*.

## The way

| Step | | Result |
|---|---|---|
| 1 | Start, kernel, clock, keys, battery, screen, lamp, home page | runs in the RAM of the camera, nothing is installed |
| 2 | Flash chip, memory card, files, recovery, update, way back | **can be installed**, and removed again |
| 3 | Live picture with effects on screen and wall | the camera is useful for video feedback |
| 4 | Photos and album | |
| 5 | Sound, videos, music | |
| 6 | USB drive, webcam, alarm clock, programs from the card | everything of the original |

Nothing is written to the flash chip before step 1 and 2 have run in RAM and the way back has been tried.

## Features

| | Original | VeedPack Firmware | Step | State |
|---|---|---|---|---|
| **Camera** | | | | |
| Live picture | about 15 pictures per second | 25 pictures per second, all that the sensor gives | 3 | camera |
| Projector lamp | the live picture goes off with it | **stays on, also while filming** | 3 | camera |
| Effects | colour filters and frames | **video feedback: motion, tint, mirror, delay, controlled by sound** | 3 | camera |
| Photos | up to "48 MP", in truth 1 MP made larger | **only the real sizes:** 960 × 720 and 1280 × 720, with an effect 320 × 240 | 4 | camera |
| Serial pictures, self-timer | yes | yes | 4 | camera |
| Zoom | made larger by software | saves only the dots that are really there | 4 | camera |
| Videos | motion JPEG with sound | the same, **also with effects** | 5 | camera |
| Sound on/off, 50/60 Hz | yes | yes | 5 | camera |
| Loop recording | yes | yes | 5 | model |
| **Watching and listening** | | | | |
| Album: photos and videos, delete, protect | yes | yes, faster, and also photos from phones and computers | 4, 5 | camera |
| Slide show | | **yes, with feedback effects** | 4 | camera |
| Music (MP3 from the card) | yes | yes, **any folder** | 5 | camera |
| Stories (folder STORY) | yes | the same as music | 5 | camera |
| **Tools** | | | | |
| Stopwatch, countdown, calculator, calendar | yes | yes | 1 | camera |
| Alarm clock, also when switched off | yes | yes | 6 | page: camera, switching on: model |
| Learning cards (ABC) | yes | no | | not planned |
| Games | yes | not planned, but programs from the card can be games | 6 | not planned |
| **Settings** | | | | |
| Date and time, screen off, switch off, defaults, version | yes | yes | 1, 2 | camera |
| Format the card | yes | yes | 2 | model |
| Volume, key sound | yes | yes | 5 | camera |
| Language | 15 languages | English | | not planned for the beta |
| Colour theme | two | one that fits | | not planned |
| **Computer** | | | | |
| USB drive | yes | yes | 6 | camera |
| Webcam | only without a card | **you choose** | 6 | camera |
| **Only here** | | | | |
| Update that cannot break the camera | no | two slots, checked, power may fail at any moment | 2 | model |
| Copy of the whole chip onto the card | no | yes, compared with the chip | 2 | model |
| Copy of the whole chip to a PC | no | yes, in 26 seconds, compared with the chip | 2 | camera |
| Way back to any other firmware | no | yes, from the card: afterwards the chip is exactly the file. The original has to be [saved before](install.md#first-of-all-do-you-want-a-way-back) | 2 | model |
| Rescue over USB when nothing starts any more | no | yes, without opening the camera | 2 | model |
| Programs from the memory card | no | yes | 6 | camera |
| Live values: threads, memory, battery | no | yes | 1 | camera |

## What is missing before a release

- The first installation on a real camera, and the way back on the same one.
- An own number for USB. Now the camera uses a test number of [pid.codes](https://pid.codes/1209/0001/). It is not unique, so two devices could get into each other's way,
  and it may not be used in a firmware that is given to others.
- Colours in daylight: until now they were only set under lamp light.
- The way into the rescue mode of an opened camera whose original is still there: [install.md](install.md#first-installation-over-usb-with-a-copy-of-the-original).

## Not known yet

- Whether the sensor can do more than 25 pictures per second with 1280 × 720 dots.
- How long the battery lasts with lamp and recording at the same time.
