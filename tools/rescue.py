#!/usr/bin/env python3
"""Helps a camera that does not start any more, and saves the firmware that is in it, over USB.

    python tools/rescue.py FIRMWARE.bin          starts the recovery menu of this VeedPack file on the camera
    python tools/rescue.py --save COPY.bin       reads out the whole flash chip, 8 MB
    python tools/rescue.py --restart             ends the rescue mode: the camera restarts with what is in its flash chip. If it is off after that, press POWER

The recovery is loaded into the memory of the camera and started there. This tool writes nothing to the flash chip: that is done afterwards in the menu on
the camera ("Install from card"). If another firmware is still in the chip, for example the original one, it is saved to original-firmware.bin first.

It works while the boot ROM of the chip waits on USB: when the flash chip contains no valid program, or when "Help from a PC" was chosen in the recovery menu.
Windows, or Linux as root. How the ROM is spoken to: docs/hardware/boot-rom.md"""
import glob, hashlib, os, random, struct, sys, time
import pack

BLOCK, WINDOW, ROM_MAGIC, CHIP, FLASH = 512, 0x30000000, 0x49495053, 0x800000, 0xC0010000
START_CAUSE, LOADER_WAS_IT = 0xF840001C, 0x800000                               # why the camera has started; this bit = a program has started the rescue mode (src/drivers/rescue.c)
RESTART = (0xF8001000, struct.pack("<13I",                                      # a program for the RAM inside of the chip, which is always on; the ROM itself uses the first 4 KB
    0xE321F0D3,                                                                 #     msr  cpsr_c, #0xD3        no interrupts
    0xE59F0018, 0xE59F1018, 0xE59F2018, 0xE59F3018,                             #     ldr  r0, =0xD0000088      r1, =0xA12B      r2, =0x2495      r3, =0x8005
    0xE5801000, 0xE5802004, 0xE5003060,                                         #     str  r1, [r0]             str  r2, [r0, #4]                 str  r3, [r0, #-0x60]
    0xEAFFFFFE,                                                                 #     b    .                    until the watchdog bites
    0xD0000088, 0xA12B, 0x2495, 0x8005))
SURVIVOR, CAMERA_IS_ON = 0x7FF000, 0x6E757221                                   # the 4 KB of the RAM that nobody clears, and what their last word says after a wanted restart
OUT, IN, NONE = 0, 1, 2


class WindowsDrive:
    """SCSI commands to a drive letter"""
    def __init__(self, path):
        import ctypes
        from ctypes import wintypes as w
        self.c = ctypes; self.k = ctypes.WinDLL("kernel32", use_last_error=True); self.k.CreateFileW.restype = w.HANDLE; self.k.CloseHandle.argtypes = [w.HANDLE]
        self.k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        self.k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
        class Head(ctypes.Structure):                                           # SCSI_PASS_THROUGH_DIRECT
            _fields_ = [("length", w.USHORT), ("status", w.BYTE), ("path", w.BYTE), ("target", w.BYTE), ("lun", w.BYTE), ("command_bytes", w.BYTE), ("sense_bytes", w.BYTE), ("direction", w.BYTE),
                        ("bytes", w.ULONG), ("timeout", w.ULONG), ("data", ctypes.c_void_p), ("sense_at", w.ULONG), ("command", w.BYTE * 16)]
        class Request(ctypes.Structure): _anonymous_, _fields_ = ("head",), [("head", Head), ("sense", w.BYTE * 32)]           # and room for the details of an error
        self.Request, self.DWORD, self.head_bytes = Request, w.DWORD, ctypes.sizeof(Head)
        self.handle = self.k.CreateFileW(path, 0xC0000000, 3, None, 3, 0, None)
        if self.handle == w.HANDLE(-1).value: raise OSError("cannot open %s: Windows error %d" % (path, ctypes.get_last_error()))

    @staticmethod
    def all():
        import ctypes
        k = ctypes.WinDLL("kernel32"); mask = k.GetLogicalDrives()
        return ["\\\\.\\%s:" % chr(65 + i) for i in range(2, 26) if mask >> i & 1 and k.GetDriveTypeW(ctypes.c_wchar_p(chr(65 + i) + ":\\")) == 2]

    def send(self, command, direction, data=b"", n=0):
        c = self.c; n = len(data) or n; raw = c.create_string_buffer(n + 4096); at = (c.addressof(raw) + 4095) & ~4095; c.memmove(at, data, len(data)); r = self.Request()
        r.length = self.head_bytes; r.command_bytes = 16; r.sense_bytes = 32; r.direction = direction; r.bytes = n; r.timeout = 5; r.data = at if n else None
        r.sense_at = self.Request.sense.offset; r.command[:] = command; got = self.DWORD()
        if not self.k.DeviceIoControl(self.handle, 0x4D014, c.byref(r), c.sizeof(r), c.byref(r), c.sizeof(r), c.byref(got), None): raise OSError("Windows error %d" % c.get_last_error())
        if r.status: raise OSError("the camera refuses the command")
        return c.string_at(at, n) if direction == IN else b""

    def close(self): self.k.CloseHandle(self.handle)


class LinuxDrive:
    """SCSI commands to /dev/sg*"""
    def __init__(self, path): self.f = os.open(path, os.O_RDWR)

    @staticmethod
    def all(): return sorted(glob.glob("/dev/sg*"))

    def send(self, command, direction, data=b"", n=0):
        import ctypes, fcntl
        n = len(data) or n; b = ctypes.create_string_buffer(bytes(data), n) if n else None; c = ctypes.create_string_buffer(command, 16); sense = ctypes.create_string_buffer(32)
        class Request(ctypes.Structure):                                        # sg_io_hdr
            _fields_ = [("id", ctypes.c_int), ("direction", ctypes.c_int), ("command_bytes", ctypes.c_ubyte), ("sense_bytes", ctypes.c_ubyte), ("pieces", ctypes.c_ushort), ("bytes", ctypes.c_uint),
                        ("data", ctypes.c_void_p), ("command", ctypes.c_void_p), ("sense", ctypes.c_void_p), ("timeout", ctypes.c_uint), ("flags", ctypes.c_uint), ("pack_id", ctypes.c_int),
                        ("user", ctypes.c_void_p), ("status", ctypes.c_ubyte), ("rest", ctypes.c_ubyte * 3), ("host_status", ctypes.c_ushort), ("driver_status", ctypes.c_ushort), ("residue", ctypes.c_int),
                        ("duration", ctypes.c_uint), ("info", ctypes.c_uint)]
        r = Request(ord("S"), {OUT: -2, IN: -3, NONE: -1}[direction], 16, 32, 0, n, ctypes.addressof(b) if n else None, ctypes.addressof(c), ctypes.addressof(sense), 5000)
        fcntl.ioctl(self.f, 0x2285, r)
        if r.status or r.host_status: raise OSError("the camera refuses the command")
        return b.raw if direction == IN else b""

    def close(self): os.close(self.f)


class Camera:
    """The commands of the boot ROM"""
    def __init__(self, drive): self.drive = drive

    def order(self, number, address=0, extra=b"", direction=NONE, data=b"", n=0):
        """extra: the bytes from 6 on"""
        return self.drive.send((struct.pack(">HI", number, address) + extra).ljust(14, b"\0") + b"GP", direction, data, n)

    def hello(self):
        """True = this drive is a camera in rescue mode"""
        address = random.getrandbits(32); c = struct.pack(">HIBH", 0xF0F0, address, 0, 1); answer = self.order(0xF0F0, address, c[6:], IN, n=2)
        return struct.unpack(">H", answer)[0] == sum(c[2:9]) ^ 0x4750

    def ready(self):
        """the original firmware says hello, too, while it is running, but it does not know the other commands"""
        if not self.hello(): return False
        self.order(0xF0FF); self.get_register(0xD0000000); return True

    def write(self, address, data):
        data += bytes(-len(data) % BLOCK)
        for i in range(0, len(data), 0x8000): p = data[i:i + 0x8000]; self.order(0xFF2A, address + i, struct.pack(">BH", 0, len(p) // BLOCK), OUT, p)

    def read(self, address, n):
        out = b""; end = address + n
        while address < end: k = min(0x8000, end - address + BLOCK - 1 & -BLOCK); out += self.order(0xFF28, address, struct.pack(">BH", 0, k // BLOCK), IN, n=k); address += k
        return out[:n]

    def get_register(self, address): return struct.unpack(">I", self.order(0xFD28, address, direction=IN, n=4))[0]
    def set_register(self, address, value): self.order(0xFD2A, address, direction=OUT, data=struct.pack(">I", value))
    def jump(self, address): self.order(0xFFFF, address)

    def chip_number(self):
        """connects the flash chip and asks it for its number; 0 or 0xFFFFFF = it does not answer. Needed because the ROM has switched one of the lines differently after it has found no
        program. Command 0xAB wakes a chip that sleeps and does nothing else. Registers and order: docs/hardware/flash.md"""
        get, put = self.get_register, self.set_register
        put(0xC001002C, get(0xC001002C) | 1); put(0xC0000108, get(0xC0000108) & ~(1 << 30)); put(0xC000006C, get(0xC000006C) | 8)
        window = get(FLASH) & ~0x8500
        for command, kind, receive in (0x2AB, 0x4000, 0), (0x09F, 0x5000, 4):
            for o, v in (0, window | 0x8000), (0x0C, 0), (0x10, 0), (0x1C, 0), (0x20, receive), (8, kind), (0, window | 0x100), (4, command): put(FLASH + o, v)
        for _ in range(20):
            if not get(FLASH) & 0x4000: break                                   # the answer is there
        put(FLASH + 0x18, 0); number = get(FLASH + 0x18) & 0xFFFFFF
        for o, v in (0, window), (8, 0x4000), (0x1C, 0), (0x20, 32), (4, 3): put(FLASH + o, v)                 # and it can be read like memory again
        return number

    def wait_for_chip(self, seconds=120):
        """whoever holds a pin of the chip to get into this mode has to let it go now"""
        said, end = False, time.monotonic() + seconds
        while self.chip_number() in (0, 0xFFFFFF):
            if time.monotonic() > end: sys.exit("The flash chip does not answer. Nothing has been changed.")
            if not said: print("The flash chip does not answer. If you hold one of its pins, let it go now."); said = True
            time.sleep(0.5)

    def memory_works(self):
        for address in (0x100000, 0x5A5A00, 0x7F0000):
            p = random.randbytes(BLOCK); self.write(address, p)
            if self.read(address, BLOCK) != p: return False
        return True

    def memory_ready(self):
        """starts the RAM if it is off. Nobody may touch it before that: nothing would answer, and the chip might hang. If a program has started this mode, the RAM is on and contains that program"""
        if not self.get_register(START_CAUSE) & LOADER_WAS_IT: self.start_memory()
        return self.memory_works()

    def start_memory(self):
        """what the ROM does itself when it finds a program: voltage, kind and size of the RAM, 144 MHz, normal voltage again"""
        for number, extra in ((0xFF6D, b"\x0F"), (0xFF68, b"\x01"), (0xFF69, b"\x03"), (0xFF62, struct.pack("<H", 4 * 144))): self.order(number, extra=extra); time.sleep(0.05)
        self.set_register(0xD00000AC, 0x104)


def recovery(image):
    """(address in RAM, program) of the first program in a firmware file"""
    if len(image) >= 0x2000:
        magic, source, target, start, length, check = struct.unpack_from("<6I", image); at = source - WINDOW; length &= 0x7FFFFFFF
        if magic == ROM_MAGIC and check == source ^ magic and image[0x20000:0x20008] == b"VPSYSTEM" and start == 0 and 0 < at < at + length <= 0x20000: return target & 0x7FFFFF, image[at:at + length]
    sys.exit("This is not a VeedPack file.")


def starts(chip):
    """True = the boot ROM would start what is in there"""
    magic, source, _, _, length, check = struct.unpack_from("<6I", chip); return magic == ROM_MAGIC and check == source ^ magic and (source & CHIP - 1) + (length & 0x7FFFFFFF) <= CHIP


def is_veedpack(chip): return chip[0x100:0x108] == b"VPRECOVR"


def read_chip(camera):
    """the ROM shows the flash chip as memory. Read twice, because nobody would notice a mistake before the copy is needed"""
    copies = []
    for turn in "Reading", "Comparing":
        parts = []
        for at in range(0, CHIP, 0x40000): print("\r%s the flash chip: %d %%" % (turn, at * 100 // CHIP), end="", flush=True); parts.append(camera.read(WINDOW + at, 0x40000))
        print("\r%s the flash chip: done " % turn); copies.append(b"".join(parts))
    if copies[0] != copies[1]: sys.exit("The camera does not answer the same twice. Please try another cable.")
    return copies[0]


def save(chip, path=None, folder=""):
    """into this file, or into original-firmware.bin, but never in the place of another copy"""
    names = [path] if path else [os.path.join(folder, "original-firmware%s.bin" % i) for i in ["", *("-%d" % i for i in range(2, 100))]]
    for name in names:
        if os.path.exists(name):
            with open(name, "rb") as f: same = f.read() == chip
            if same: break
            if path: sys.exit("%s exists already and contains something else. Nothing has been changed." % name)
            continue
        with open(name, "wb") as f: f.write(chip); f.flush(); os.fsync(f.fileno())
        with open(name, "rb") as f: same = f.read() == chip
        if not same: sys.exit("The file could not be written correctly.")
        break
    print("Saved: %s\nSHA-256 %s" % (os.path.abspath(name), hashlib.sha256(chip).hexdigest()))


def find(seconds, sorry=None):
    kind = WindowsDrive if os.name == "nt" else LinuxDrive; end = time.monotonic() + seconds
    while time.monotonic() < end:
        for path in kind.all():
            try: drive = kind(path)
            except OSError: continue
            camera = Camera(drive)
            try:
                if camera.ready(): return camera
            except OSError: pass
            drive.close()
        time.sleep(0.5)
    sys.exit(sorry or "No camera in rescue mode found.\nUnplug it, switch it off, plug it in again and start this tool once more. It has to be connected directly to the computer.")


def main():
    only_save, only_restart = len(sys.argv) == 3 and sys.argv[1] == "--save", sys.argv[1:] == ["--restart"]
    if not only_save and not only_restart and (len(sys.argv) != 2 or sys.argv[1].startswith("-")): sys.exit(__doc__)
    if not only_save and not only_restart:
        with open(sys.argv[1], "rb") as f: address, program = recovery(f.read())
    print("Waiting for the camera ..."); camera = find(60); print("Camera found."); camera.wait_for_chip(); first = camera.read(WINDOW, BLOCK)
    if only_restart: camera.write(*RESTART); camera.jump(RESTART[0]); camera.drive.close(); return print("The camera restarts." if starts(first) else "The camera restarts, but there is no firmware in it that would start.")
    if only_save:
        chip = read_chip(camera); camera.drive.close()
        if not starts(chip): print("Attention: there is no firmware in it that would start.")
        return save(chip, sys.argv[2])
    if starts(first) and not is_veedpack(first):
        print("Another firmware is in the camera. It is saved first."); chip = read_chip(camera); save(chip); name = pack.original(chip)
        print("It is the original firmware %s, complete and undamaged." % name if name else "This tool does not know this firmware. It has been read twice, and both times it was the same.")
        print("Keep this file, it is the only way back. It belongs to the maker of the camera: do not give it to others.")
    if not camera.memory_ready(): sys.exit("The memory of the camera does not answer.")
    camera.write(address, program)
    if camera.read(address, len(program)) != program: sys.exit("The program did not arrive undamaged. Please try another cable.")
    camera.write(SURVIVOR, bytes(4092) + struct.pack("<I", CAMERA_IS_ON))        # or the recovery would think that only a charger has started the camera
    camera.jump(address); camera.drive.close()
    print("The recovery menu is on the screen of the camera now.\nPut in a memory card with the firmware file and choose \"Install from card\".")


if __name__ == "__main__": main()
