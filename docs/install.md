# Installing, updating, and the way back

> [!CAUTION]
> **From here on you can brick your camera.** You do this at your own risk. As far as the law allows, the authors and contributors are not liable for any damage.
> Read the [DISCLAIMER](../DISCLAIMER.md) first. If you do not agree with it, stop here.

**There is no file to install yet.** This page describes how it will work. Everything on it has been tried in the model of the camera; it is corrected after the first installation on a real one.

There will be one file, `veedpack-VERSION.bin`. It is for the first installation, for every update and for repairs.

## First of all: the way back

**The original is saved first, then VeedPack is installed.** The original firmware belongs to its manufacturer. We do not have the right to give it to you, so you can only go back to it with your own copy. There is no
second chance: the original has no function that saves it, and its update function **erases the whole chip before it writes the first byte of the new firmware.** So our tools and the camera do not install VeedPack
over another firmware before there is a copy of it:

| | Over USB | From the memory card |
|---|---|---|
| Who saves the original? | our tool on the PC, and then the recovery on the memory card. Both compare their copy with the chip | you, with a programmer. `tools/card.py` checks this copy and makes the installation file only if it is good |
| What you need | the opened camera, a USB cable, a PC with Python, a memory card | the opened camera, a programmer with a clip, a PC with Python, a memory card |
| Where the copy is afterwards | on the PC and on the memory card | on the PC and on the memory card |
| Way back | *Settings → Back to the original* | the same |

**With a camera that has never been opened there is no way to save the original.** It gives nothing away by itself, and the chip only listens on USB if the flash chip does not answer while it starts. This is needed
once; after that everything works from the memory card. Who does not want a way back does not have to open anything: [without a copy](#without-a-copy).

Keep two copies in different places, and do not publish them.

## First installation from the memory card

1. Open the camera and read out the flash chip (P25D64SH, 8 MB, **3.3 V**) **twice**: a clip that does not sit well gives a copy that looks fine and is not.
2. Format a memory card in the camera, put it into the PC and prepare it, here with the drive letter E:

   ```
   python tools/card.py veedpack-VERSION.bin copy1.bin copy2.bin E:
   ```

   The tool checks the copies. It knows the firmware `U80-H92-H63P-3030A-260730` and sees if a single bit of its program or its pictures is wrong. Then it puts `original-firmware.bin` onto the card, compares it, and at last
   `xno_upgrade.bin`: the original firmware looks for exactly this name.
3. Charge the camera completely. The installation takes some minutes, and the power must not fail in that time.
4. Use "safely remove", put the card into the camera and switch it on. The update function of the original starts **without asking.** Wait. **Do not switch off, do not pull out the card.**
5. The camera switches itself off at the end. Switch it on again.

Photos in the internal memory of the camera are in your copy, but not in VeedPack. Files on the card stay.

### Without a copy

`python tools/card.py veedpack-VERSION.bin --without-copy E:` makes the installation file without looking at a copy. Then the original is **lost for ever.** Go on with step 3; the camera stays closed.

## First installation over USB

> [!WARNING]
> **Step 2 has not been tried on a real camera yet.** That the chip waits on USB when the flash chip does not answer follows from how its boot ROM works: [hardware/boot-rom.md](hardware/boot-rom.md). A wrong
> connection on the board can destroy the camera. Everything after step 2 has been tried in the model with a real copy of the original.

1. Copy `veedpack-VERSION.bin` to a memory card with at least 16 MB of free space, and put it into the camera. Do not rename it to `xno_upgrade.bin`: the original would install that at the next start and erase itself.
2. Start the camera in such a way that the flash chip does not answer. The PC then finds a device `1B3F:8006`, and the screen stays dark. Now the chip has to answer again, so let the pin go. The camera stays in this mode
   as long as it is connected to the PC.
3. `python tools/rescue.py veedpack-VERSION.bin` on the PC, with the same file as on the card. The tool asks the flash chip for its number and tells you if it does not answer yet. It sees that another firmware is in the chip,
   reads it out twice, compares, and saves it to `original-firmware.bin`. Only then it starts the recovery of VeedPack in the memory of the camera. Up to here nothing in the camera has changed.
4. The camera says "Another firmware is in the chip." Choose *Install from card* and the version. It says "Save the old one first": *Save* takes less than a minute, and the copy is compared with the chip. Nothing is
   installed without it. If the card already has a copy that is exactly the same, the camera takes that one.
5. *Install*. The camera starts VeedPack at the end.

`python tools/rescue.py --save COPY.bin` reads out the chip and does nothing else. This has been done on a real camera, in a rescue mode that a program had started: 26 seconds, and the file was right byte for byte.

## Updates

1. Copy the new `veedpack-VERSION.bin` to the card. The name does not matter as long as it ends with `.bin`.
2. *Settings → Update*, choose the version, *Install*. Photos and settings stay.

An update goes into the free one of two places. The version that is running stays until the new one is complete and checked, so a dead battery or a card that is pulled out does no harm. If a new version
does not manage to run three times in a row, the camera goes back to the one before by itself. If that one does not run either, the recovery menu appears after three more starts.

## Recovery menu

**Hold SHUTTER while you switch the camera on.** The recovery is a small program of its own and also works when the rest is damaged:

| | |
|---|---|
| Start VeedPack | |
| Install from card | update, or another firmware |
| Save the chip | a copy of the 8 MB on the card, compared with the chip |
| Help from a PC | gives the camera to a computer, see below |
| Switch off | |

*Settings → Save the chip* does the same as in the recovery. As soon as VeedPack is installed, such a copy contains VeedPack and no longer the original. The camera calls it `chip-backup.bin` then, and never
writes over an older copy.

## Back to the original, or to any other firmware

1. Put in the memory card with `original-firmware.bin`. It is there since the first installation. If not, copy it to the main folder of a card.
2. Connect a charger.
3. *Settings → Back to the original*. Choose the file, *Replace*. If VeedPack does not start any more, *Install from card* in the recovery menu does the same.
4. At the end the camera says "The chip is exactly this file now." and switches off.

**What is left of VeedPack? Nothing in the camera.** All 8 MB are the bytes of your copy, checked by reading them back: with it also the photos and the settings that were in the camera when the copy was made. VeedPack writes
nothing into the chip any more after that, and clears what it had noted in the memory and in the clock. Two things are different from before:

- The clock is not set. The original counts the time in its own way, so it has to be told the date once more.
- On the memory card are the files that VeedPack or you have put there: `xno_upgrade_used.bin`, `original-firmware.bin`, the folders `VEEDPACK` and `DCIM/100VEED`. Delete them on a computer if you do not want them. The
  original does not mind them.

A file `xno_upgrade.bin` on the card would be installed by the original at its next start. VeedPack therefore renames it to `xno_upgrade_used.bin`.

**If the power fails on the way back, do it once more.** The recovery of VeedPack stays in the chip until everything behind it is written and compared. For about two seconds at the end the chip contains nothing that
starts; if it happens just then, the camera waits on USB, and the next section helps.

## Nothing starts any more: help from a PC

The chip contains a small program that nobody can change or erase. If it finds no firmware, it waits on USB for a computer: [hardware/boot-rom.md](hardware/boot-rom.md). The tool then loads the recovery into the memory of
the camera, and you install a file from the card as usual. Nothing has to be opened.

```
python tools/rescue.py FILE.bin
```

FILE.bin is a VeedPack file; the tool takes the recovery out of it. It needs Python 3.10 or newer, and Windows, or Linux as root.

`python tools/rescue.py --restart` ends this mode without changing anything: the camera restarts with what is in its flash chip. If it is off after that, press POWER.

This does not work by itself if the chip contains a program that starts but is broken. VeedPack therefore writes the first block last. And if its recovery crashes five times in a row, it does nothing at the
next start but call the rescue mode.
