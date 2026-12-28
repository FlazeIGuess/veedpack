#!/usr/bin/env python3
"""Makes a program for the memory card.

    python tools/program.py FILE.c [MORE.c ...] [-n "Name in the list"] [-s STACK] [-o OUT.VPP]

Copy the result into the folder VEEDPACK of the card. What a program can use: sdk/veedpack.h. Needs clang, like make.py.

The file: 64 bytes head, the program as it is linked for address 0, then the places in it to which the camera adds the real address."""
import argparse, os, struct, subprocess, sys, tempfile, zlib
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."); sys.path.insert(0, ROOT)
import make

MAGIC, FORMAT = b"VPROGRAM", 1
LAYOUT = "ENTRY(start) SECTIONS { . = 0; .text : { KEEP(*(.start)) *(.text*) *(.rodata*) *(.data*) . = ALIGN(4); } .bss (NOLOAD) : { *(.bss*) *(COMMON) . = ALIGN(4); } /DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) } }"
ABSOLUTE, HARMLESS = (2, 38), (0, 1, 3, 28, 29, 40, 42)     # kinds of ARM relocations: whole addresses; distances inside of the program


def link(sources, extra=()):
    """compiles and links; returns the ELF file"""
    folder = tempfile.mkdtemp(); objects = []; ld = os.path.join(folder, "layout.ld"); open(ld, "w").write(LAYOUT)
    for i, f in enumerate([os.path.join(ROOT, "sdk", "start.c"), *sources, os.path.join(ROOT, "src", "kernel", "lib.c"), os.path.join(ROOT, "src", "kernel", "fast.S")]):
        o = os.path.join(folder, "%d.o" % i); objects.append(o)
        make.run("clang", *make.TARGET, *make.FLAGS, "-O2", "-I" + os.path.join(ROOT, "sdk"), '-DVERSION="%s"' % make.VERSION, *extra, "-c", os.path.abspath(f), "-o", o)
    out = os.path.join(folder, "program.elf"); make.run("ld.lld", "-T", ld, "--gc-sections", "--emit-relocs", *objects, "-o", out)
    return open(out, "rb").read()


def pack(elf, name, stack=8192):
    """ELF -> program file"""
    at, size, count = struct.unpack_from("<I", elf, 32)[0], *struct.unpack_from("<2H", elf, 46); parts = [struct.unpack_from("<10I", elf, at + i * size) for i in range(count)]
    code = next(p for p in parts if p[1] == 1 and p[2] & 2 and p[3] == 0 and p[5]); bss = sum(p[5] for p in parts if p[1] == 8 and p[2] & 2)
    data = elf[code[4]:code[4] + code[5]]; places = []
    for p in parts:
        if p[1] != 9 or not parts[p[7]][2] & 2: continue                        # relocations of parts that are not loaded
        for o, info in struct.iter_unpack("<2I", elf[p[4]:p[4] + p[5]]):
            if info & 255 in ABSOLUTE: places.append(o)
            elif info & 255 not in HARMLESS: sys.exit("relocation of kind %d at %X: not possible" % (info & 255, o))
    places = sorted(set(places)); assert all(o % 4 == 0 and o < len(data) for o in places); entry = struct.unpack_from("<I", elf, 24)[0]
    body = data + struct.pack("<%dI" % len(places), *places)
    return struct.pack("<8s7I28s", MAGIC, FORMAT, len(data), bss, entry, len(places), stack, zlib.crc32(body), name.encode("ascii", "replace")[:27]) + body


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0]); a.add_argument("sources", nargs="+"); a.add_argument("-n", "--name"); a.add_argument("-s", "--stack", type=int, default=8192); a.add_argument("-o", "--out"); a = a.parse_args()
    base = os.path.splitext(os.path.basename(a.sources[0]))[0]; out = a.out or base.upper()[:8] + ".VPP"; d = pack(link(a.sources), a.name or base, a.stack); open(out, "wb").write(d); print("%s: %d bytes" % (out, len(d)))
