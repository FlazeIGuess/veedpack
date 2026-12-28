#!/usr/bin/env python3
"""Runs a program in the memory of the camera, over USB. The flash chip is not touched: after switching off and on everything is as before.

    python tools/ram.py run build/NAME.bin [--seconds 30]     loads the program, starts it, waits until the camera is back and shows the log
    python tools/ram.py log                                   shows the log of the last program once more
    python tools/ram.py read ADDRESS BYTES FILE               copies memory of the camera into a file, for example a picture or a recording
    python tools/ram.py regs ADDRESS [COUNT]                  shows registers. Only of units that are switched on: others can stop the chip

The camera has to be in the USB rescue mode: menu of the recovery program, "Help from a PC". A program is linked to address 0 like the firmware itself (make.py) and
ends with system_restart(), then the loader takes over again. More about it: docs/hardware/boot-rom.md"""
import os, struct, sys, time
import rescue

LOADER, SURVIVOR, MAGIC = 0x7E0000, 0x7FF000, 0x56504B31                     # src/kernel/kernel.h, struct survivor
START_CAUSE = 0xF840001C                                                     # byte 2 of this word: docs/hardware/power.md, src/drivers/power.c
CRASH, LOG_AT, LOG, LOG_BYTES, BACK = 12, 268, 272, 3072, 3344


def show(camera):
    page = camera.read(SURVIVOR, 4096); magic, _, crashes = struct.unpack_from("<3I", page)
    if magic != MAGIC: return print("There is no log.")
    at = struct.unpack_from("<I", page, LOG_AT)[0] % LOG_BYTES; ring = page[LOG:LOG + LOG_BYTES]
    print((ring[at:] + ring[:at]).replace(b"\0", b"").decode("latin-1").rstrip())
    if crashes: print("STOPPED: " + page[CRASH:LOG_AT].split(b"\0")[0].decode("latin-1"))


def run(name, seconds):
    with open(name, "rb") as f: program = f.read()
    if len(program) > LOADER - 0x10000: sys.exit("The program is too large.")
    camera = rescue.find(60)
    if not camera.memory_ready(): sys.exit("The memory of the camera does not answer.")
    page = camera.read(SURVIVOR, 4096)
    if struct.unpack_from("<I", page)[0] != MAGIC or struct.unpack_from("<I", page, BACK)[0] != LOADER:             # otherwise it is running from there just now
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "loader.bin"), "rb") as f: camera.write(LOADER, f.read())
    camera.write(0, program)
    if camera.read(0, len(program)) != program: sys.exit("The program did not arrive undamaged. Please try another cable.")
    page = bytearray(4096); struct.pack_into("<I", page, 0, MAGIC); struct.pack_into("<I", page, BACK, LOADER); camera.write(SURVIVOR, bytes(page))
    camera.set_register(START_CAUSE, camera.get_register(START_CAUSE) & 0xFF00FFFF | 0x830000)                   # "a restart, by us": else the program would think that a reset has made the loader worthless
    camera.jump(0); camera.drive.close(); print("%d bytes loaded and started." % len(program), flush=True)
    start = time.monotonic(); time.sleep(1.5); camera = rescue.find(seconds, "The camera did not come back within %d seconds. Is the program still running?" % seconds)
    print("Back after %.0f seconds." % (time.monotonic() - start)); show(camera)


def main():
    a = sys.argv[1:]; number = lambda s: int(s, 0)
    if a[:1] == ["run"] and len(a) in (2, 4) and a[2:3] in ([], ["--seconds"]): run(a[1], number(a[3]) if len(a) == 4 else 30)
    elif a == ["log"]: show(rescue.find(10))
    elif a[:1] == ["read"] and len(a) == 4:
        at, n = number(a[1]), number(a[2]); first = at & ~511; data = rescue.find(10).read(first, at + n - first)[at - first:]
        with open(a[3], "wb") as f: f.write(data)
    elif a[:1] == ["regs"] and len(a) in (2, 3):
        camera = rescue.find(10); at = number(a[1])
        for i in range(number(a[2]) if len(a) == 3 else 1): print("%08X  %08X" % (at + i * 4, camera.get_register(at + i * 4)))
    else: sys.exit(__doc__)


if __name__ == "__main__": main()
