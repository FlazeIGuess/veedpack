#!/usr/bin/env python3
"""Prepares a memory card for the first installation of VeedPack without a cable, and puts the way back onto it.

    python tools/card.py FIRMWARE.bin COPY.bin CARD              COPY.bin: your copy of the original firmware, 8 MB. CARD: for example E: or /media/CARD
    python tools/card.py FIRMWARE.bin COPY.bin COPY2.bin CARD    the chip has been read out twice. Needed if this tool does not know the firmware in it
    python tools/card.py FIRMWARE.bin --without-copy CARD        without a copy. There will never be a way back

The original firmware installs the file xno_upgrade.bin as soon as it finds it, and it erases the whole chip first. It cannot save itself, and nobody else may
give it to you. So this tool looks at your copy before it makes that file. How to get a copy: docs/install.md"""
import os, sys
import pack
from rescue import is_veedpack, save, starts

UPDATE = "xno_upgrade.bin"                                  # the original looks for exactly this name


def read(path):
    try:
        with open(path, "rb") as f: return f.read()
    except OSError as e: sys.exit("%s cannot be read: %s" % (path, e.strerror))


def check_copy(chip, second=None):
    """a clip that does not sit well gives a copy that looks fine and is not"""
    if len(chip) != pack.CHIP: sys.exit("This is not a copy of the whole chip: %d bytes instead of %d. Nothing has been written." % (len(chip), pack.CHIP))
    if is_veedpack(chip): sys.exit("This is a copy of a chip with VeedPack, not of the original. Nothing has been written.")
    if not starts(chip): sys.exit("There is no firmware in this copy that would start. Nothing has been written.")
    if second is not None and second != chip: sys.exit("The two copies are different, so at least one of them is wrong. Read out the chip once more. Nothing has been written.")
    name = pack.original(chip)
    if name: print("Your copy is complete and undamaged: %s." % name)
    elif second is None: sys.exit("This tool does not know the firmware in this copy, so it cannot say if it is undamaged. Read out the chip a second time and give both files. Nothing has been written.")
    else: print("Both copies are the same. This tool does not know the firmware in them.")


def main():
    a = sys.argv[1:]; without = "--without-copy" in a; a = [x for x in a if x != "--without-copy"]
    if len(a) not in ((2,) if without else (3, 4)) or any(x.startswith("-") for x in a): sys.exit(__doc__)
    card = a[-1] + os.sep * a[-1].endswith(":"); firmware = read(a[0]); lines, good = pack.look(firmware)
    if not good or not is_veedpack(firmware) or len(firmware) == pack.CHIP: sys.exit("%s is not an undamaged VeedPack file." % a[0])
    if not os.path.isdir(card): sys.exit("There is no card at %s" % card)
    chip = None if without else read(a[1])
    if chip: check_copy(chip, read(a[2]) if len(a) == 4 else None)
    if os.path.exists(os.path.join(card, UPDATE)) and read(os.path.join(card, UPDATE)) != firmware: sys.exit("There is another %s on the card already. Delete it first. Nothing has been written." % UPDATE)
    if chip: save(chip, folder=card)
    save(firmware, os.path.join(card, UPDATE))              # last: whoever pulls out the card too early has no installation, instead of one without a way back
    print("The card is ready. Remove it safely, charge the camera, put the card in and switch the camera on. It installs VeedPack without asking.")
    print("The way back: Settings, Back to the original. Keep a second copy of the file somewhere else." if chip else "There is no copy of the original: there will be no way back.")


if __name__ == "__main__": main()
