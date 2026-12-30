#!/usr/bin/env python3
"""Puts recovery and system together to one file for the flash chip, or looks into such a file.

    python tools/pack.py FILE.bin          what is inside, is it undamaged?

The file begins at offset 0 of the chip. It is used for the first installation and for every update. Layout: docs/design.md, boot header: docs/hardware/flash.md
"""
import hashlib, struct, sys, zlib

ROM_MAGIC, PROGRAM_AT, WINDOW, RAM = 0x49495053, 0x200, 0x30000000, 0x20000000
RECOVERY_SIZE, SLOT_A, SLOT_SIZE, IMAGE_AT, CHIP, BLOCK = 0x20000, 0x20000, 0x1F0000, 0x1000, 0x800000, 0x1000
RECOVERY_HEAD, RECOVERY_MAGIC, SLOT_MAGIC, HEAD = 0x100, b"VPRECOVR", b"VPSYSTEM", 64
RECOVERY_NUMBER = 1                                         # raise it when the recovery is changed in a way that the system depends on
NEEDS_RECOVERY = 1                                          # the oldest one that this system works with. An older one in the camera is replaced by the update
# The original firmware: how many bytes its program and pictures have, and their SHA-256. Behind them are settings and photos, which are different in every camera
ORIGINALS = [(0x5C9000, "fd2cd63d195156381078aecce8cf1d51a847e499219ac039b90ca8a3deac8ee3", "U80-H92-H63P-3030A-260730")]
# what the boot ROM writes before it copies the program: wait 5 ms, watchdog on (two keys, then control), normal voltage of the RAM
REGISTERS = [(0xD0667802, 5), (0xD0000088, 0xA12B), (0xD000008C, 0x2495), (0xD0000028, 0x8005), (0xD00000AC, 0x104)]


def boot_header(length):
    source = WINDOW + PROGRAM_AT
    head = struct.pack("<6I8B", ROM_MAGIC, source, RAM, 0, length, source ^ ROM_MAGIC, 0x10, len(REGISTERS), 0, 1, 1, 0, 1, 0)
    return head + b"".join(struct.pack("<2I", *r) for r in REGISTERS)


def head(magic, program, number, version, needs=0):
    """struct image_head in src/services/image.h"""
    h = struct.pack("<8s4I28s2I", magic, 1, len(program), zlib.crc32(program), number, version.encode(), needs, 0)
    return h + struct.pack("<I", zlib.crc32(h))


def slot(program, version, number=1, needs=NEEDS_RECOVERY):
    program += bytes(-len(program) % 4)
    if len(program) > SLOT_SIZE - IMAGE_AT: raise ValueError("the system is too large: %d bytes" % len(program))
    return head(SLOT_MAGIC, program, number, version, needs).ljust(IMAGE_AT, b"\xFF") + program


def start(recovery, version, number=RECOVERY_NUMBER):
    """the first 128 KB: header for the boot ROM, our own head, program"""
    recovery += bytes(-len(recovery) % 32)                  # the ROM copies pieces of 32 bytes
    if PROGRAM_AT + len(recovery) > RECOVERY_SIZE: raise ValueError("the recovery is too large: %d bytes" % len(recovery))
    return ((boot_header(len(recovery)).ljust(RECOVERY_HEAD, b"\0") + head(RECOVERY_MAGIC, recovery, number, version)).ljust(PROGRAM_AT, b"\0") + recovery).ljust(RECOVERY_SIZE, b"\xFF")


def pack(recovery, system, version, **more):
    """the whole file. Only complete blocks of 4 KB: whoever writes it into the chip for the first time is another firmware, and works in such blocks"""
    image = start(recovery, version, **more) + slot(system, version)
    return image + b"\xFF" * (-len(image) % BLOCK)


def read_head(image, at, magic):
    """(size, crc, number, version) or None"""
    h = image[at:at + HEAD]
    if len(h) < HEAD or h[:8] != magic or zlib.crc32(h[:-4]) != struct.unpack("<I", h[-4:])[0]: return None
    return struct.unpack_from("<3I", h, 12) + (h[24:52].split(b"\0")[0].decode("ascii", "replace"),)


def original(chip):
    """the name of the original firmware in a copy of the chip. None = we do not know it, or something in it is damaged"""
    return next((name for size, check, name in ORIGINALS if len(chip) == CHIP and hashlib.sha256(chip[:size]).hexdigest() == check), None)


def look(image):
    """returns a list of lines and whether everything is fine"""
    if len(image) < 0x2000 or len(image) > CHIP: return ["wrong size: %d bytes" % len(image)], False
    magic, source, target, start, length, check = struct.unpack_from("<6I", image)
    if magic != ROM_MAGIC or check != source ^ magic: return ["no boot header: the camera would not start with it"], False
    out = ["boot header: %d bytes from %X to %X, start at %X" % (length & 0x7FFFFFFF, source - WINDOW, target, start)]
    if source - WINDOW + (length & 0x7FFFFFFF) > len(image): return out + ["the program is cut off"], False
    if image[RECOVERY_HEAD:RECOVERY_HEAD + 8] != RECOVERY_MAGIC:
        name = original(image)
        return out + ["the original firmware %s, undamaged" % name if name else "another firmware, not VeedPack" + (", a copy of the whole chip. We do not know it" if len(image) == CHIP else "")], True
    fine = True
    for name, at, magic, program in (("recovery", RECOVERY_HEAD, RECOVERY_MAGIC, PROGRAM_AT), ("system", SLOT_A, SLOT_MAGIC, SLOT_A + IMAGE_AT), ("second system", SLOT_A + SLOT_SIZE, SLOT_MAGIC, SLOT_A + SLOT_SIZE + IMAGE_AT)):
        h = read_head(image, at, magic)
        if not h and name == "second system": continue      # only in a copy of a chip after an update
        good = bool(h) and len(image) >= program + h[0] and zlib.crc32(image[program:program + h[0]]) == h[1]; fine &= good
        out.append("%s: VeedPack %s, %d bytes, number %d, %s" % (name, h[3], h[0], h[2], "undamaged" if good else "DAMAGED") if h else name + ": DAMAGED")
    return out, fine


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    with open(sys.argv[1], "rb") as f: lines, good = look(f.read())
    print("\n".join(lines)); sys.exit(not good)
