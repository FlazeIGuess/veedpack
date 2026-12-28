# Documentation

Start here. Choose what you want to do; the pages stand in the order in which it is best to read them.

[Install it](#i-want-to-install-it) · [Know what is inside](#i-want-to-know-what-is-inside) · [A program for the card](#i-want-to-write-a-program-for-the-card) · [Change the firmware](#i-want-to-change-the-firmware) ·
[My own firmware](#i-want-to-write-my-own-firmware-for-this-chip) · [Find something out](#i-want-to-find-out-how-the-hardware-works) · [All pages](#all-pages)

> [!CAUTION]
> Installing another firmware can brick the camera. Everything here is without warranty, see the [DISCLAIMER](../DISCLAIMER.md). Reading, building and trying programs on the PC cannot break anything.

## I want to install it

**There is no file to install yet.** Version 0.1.0-beta is being built; [roadmap.md](roadmap.md) shows how far it is.

| | Page | |
|---|---|---|
| 1 | [DISCLAIMER](../DISCLAIMER.md) | what can go wrong, and who is responsible for it: you |
| 2 | [Which camera?](../README.md#which-camera) | it fits only one model |
| 3 | [Do you want a way back?](install.md#first-of-all-do-you-want-a-way-back) | has to be decided **before** the first installation |
| 4 | [Installing, updating, going back](install.md) | step by step |
| 5 | [When nothing starts any more](install.md#nothing-starts-any-more-help-from-a-pc) | help over the USB cable |

## I want to know what is inside

| | Page | |
|---|---|---|
| 1 | [Overview of the hardware](hardware/overview.md) | all parts, the chip, addresses, interrupts, pins, the way of a picture, how fast everything is, what nobody knows yet |
| 2 | [Hardware reference](hardware/README.md) | how these pages are made, and one page for each part with every known register |
| 3 | [Design of the firmware](design.md) | what the software is made of, and how the memory is divided |

*Measured*, *derived*, *guess* behind a statement tell how sure it is.

## I want to write a program for the card

A program on the memory card is started from the menu of the firmware. Nothing is installed, and it is gone when it ends.

| | Page | |
|---|---|---|
| 1 | [Tools and building](programming/tools.md) | what has to be on the PC |
| 2 | [Programs for the memory card](programming/card-programs.md) | the smallest one, a complete example, all functions, recipes |
| 3 | [The model on the PC](programming/model.md) | trying it without a camera |
| 4 | [The drivers](programming/drivers.md#drawing) | more about drawing, camera, sound |

It works in the model and on the real camera. What is still missing is a firmware that can be installed, see the [roadmap](roadmap.md).

## I want to change the firmware

| | Page | |
|---|---|---|
| 1 | [Tools and building](programming/tools.md) | |
| 2 | [The first program](programming/first-program.md) | how a program uses screen, keys and log |
| 3 | [The model on the PC](programming/model.md) | |
| 4 | [Where everything is in the firmware](programming/firmware-map.md) | all files; adding a page, a setting, an effect |
| 5 | [Design](design.md) | why it is built like that |
| 6 | [The kernel](programming/kernel.md), [the drivers](programming/drivers.md) | to look things up |
| 7 | [On the real camera](programming/on-the-camera.md) | trying a change without installing it |
| 8 | [Contributing](../CONTRIBUTING.md) | two roles, tests, what must not be in it |

## I want to write my own firmware for this chip

| | Page | |
|---|---|---|
| 1 | [Overview of the hardware](hardware/overview.md) | what the chip can do, and what it does not have |
| 2 | [Tools and building](programming/tools.md) | compiler, flags, linker script, header |
| 3 | [Without the kernel](programming/bare-chip.md) | the smallest programs: a pin, an interrupt, a picture |
| 4 | [On the real camera](programming/on-the-camera.md) | running them out of the RAM, without touching the installed firmware |
| 5 | [A driver of your own](programming/own-driver.md) | interrupts, DMA, cache, all known traps |
| 6 | [Base of the chip](hardware/system.md), [power](hardware/power.md), [display](hardware/display.md), and the [other parts](hardware/README.md#pages) | every register |
| 7 | [Boot ROM](hardware/boot-rom.md), [flash chip and boot header](hardware/flash.md#boot-header) | how a program starts by itself. Read [the warning](programming/bare-chip.md#out-of-the-flash-chip) first |

You may also take kernel and drivers of this project: [MIT licence](../LICENSE).

## I want to find out how the hardware works

| | Page | |
|---|---|---|
| 1 | [What is still unknown](hardware/overview.md#still-unknown) | |
| 2 | [Finding something out](programming/finding-out.md) | small programs that measure, three examples |
| 3 | [How the hardware pages are made](hardware/README.md#how-these-pages-are-made) | marks and rules |
| 4 | [Contributing](../CONTRIBUTING.md) | |

## All pages

| | |
|---|---|
| [install.md](install.md) | installing, updating, the way back |
| [roadmap.md](roadmap.md) | what the firmware can do and shall be able to do |
| [design.md](design.md) | how the firmware is made |
| [hardware/](hardware/README.md) | the camera: overview, boot ROM, base of the chip, power, display, flash chip, card, image sensor, colours, JPEG, scalers, sound, USB |
| [programming/](programming/README.md) | the guide in eleven steps, with all [examples](programming/README.md#all-examples) |

Outside of this folder: [README](../README.md) · [DISCLAIMER](../DISCLAIMER.md) · [CONTRIBUTING](../CONTRIBUTING.md) · [NOTICE](../NOTICE) · [LICENSE](../LICENSE)
