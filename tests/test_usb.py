"""The camera at a computer, as a drive and as a webcam, in the model of the camera. computer.py is the other end of the cable, usb_test.c carries out the calls in the camera.

    python tests/test_usb.py [text ...]         only the tests with one of these texts in their name: drive, "speed high", "wild 3" ... VP_JOBS = number of processes, default 4"""
import concurrent.futures, os, random, struct, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
import make
from unicorn import UC_HOOK_CODE
from machine import Machine
from parts import System
from parts_usb import UsbUnit, LINK, FLAG_A, FLAG_B, FLAG_C, FLAG_D
from computer import Computer, Pipe, Stall, Silence, Mistake, Refused, SYSTEMS

E_TIMEOUT, E_NO_MEMORY, E_HARDWARE, E_NOT_THERE, E_BAD_DATA, E_FULL, E_BUSY = range(-1, -8, -1)
ALONE, THERE, AT_WORK, EJECTED = range(4)                   # enum usb_state
NAME = "usb_test"
SOURCES = ["src/drivers/%s.c" % n for n in ("reg", "power", "rtc", "usb")] + ["src/services/usb_drive.c", "src/services/webcam.c", "tests/usb_test.c"]
CALLS, CALL = 200, 28                                       # like in usb_test.c, and the next two lines
CONTROL = "wait gone empty bad_from bad_count bad_flush reads writes flushes sectors_read sectors_written largest dirty wrong".split()
SECTORS = 4096
SIZES = [(640, 480), (1280, 720), (320, 240)]                # of the webcam, the first one is the usual one
TROUBLE = Stall, Silence, Mistake, Refused
UNKNOWN = {"tells_all": True, "empty_bit": False, "sent_early": False, "other_flag": False, "reset_early": True, "flag_again": False, "empty_again": False, "stall_empties": True, "buffers": 1, "room": 1}     # the other answers to what nobody knows about the unit
HIGH, FULL = {"high": True}, {"high": False}
TESTS = []


def test(*variants):
    def add(f): TESTS.extend((f, v) for v in variants or [{}]); return f
    return add


class Camera:
    """a camera that runs usb_test.c, its disk is full of random bytes. unit: switches of the model of the USB unit"""
    def __init__(self, seed=1, **unit):
        self.r = random.Random(seed); self.m = m = Machine(IMAGE, blocks=(UsbUnit,)); self.unit = m.part(UsbUnit); self.pc = m.computer = None; self.us = []; m.run(20)
        for k, v in unit.items(): assert hasattr(UsbUnit, k), k; setattr(self.unit, k, v)
        self.at = m.r32(S["medium"]); self.disk = bytearray(self.r.randbytes(SECTORS * 512)); m.write(self.at, self.disk); self.room = self.call("mem_alloc", 0x40000); assert self.room > 0
        self.before = self.call("mem_available"), self.call("threads")

    # ------------------------------------------------------------ calls
    def go(self, *calls, box=0):
        """lets one of the three threads work: calls = (function, up to 4 numbers); 0 = normal, 1 = urgent, 2 = patient"""
        at = S["boxes"] + box * (4 + CALLS * CALL); assert len(calls) <= CALLS and not self.m.r32(at); self.count = getattr(self, "count", {}); self.count[box] = len(calls)
        for i, (name, *v) in enumerate(calls): self.m.write(at + 4 + i * CALL, struct.pack("<7I", S[name], *[int(x) & 0xFFFFFFFF for x in v + [0] * (4 - len(v))], 0, 0))
        self.m.w32(at, len(calls))

    def busy(self, box=0): return self.m.r32(S["boxes"] + box * (4 + CALLS * CALL))

    def wait(self, box=0, ms=60000):
        """until this thread is ready; returns its results. self.us = how long the calls have taken"""
        assert self.m.run(ms, until=lambda: not self.busy(box)), "hangs or is over: %s, log: %s" % (self.m.over, self.log())
        r = [struct.unpack("<iI", self.m.read(S["boxes"] + box * (4 + CALLS * CALL) + 4 + i * CALL + 20, 8)) for i in range(self.count[box])]; self.us = [x[1] for x in r]; return [x[0] for x in r]

    def calls(self, *calls, box=0, ms=60000): self.go(*calls, box=box); return self.wait(box, ms)
    def call(self, name, *v, box=0, ms=60000): return self.calls((name, *v), box=box, ms=ms)[0]
    def set(self, **v):
        for k, x in v.items(): self.m.w32(S["control"] + 4 * CONTROL.index(k), x)
    def get(self, name): return self.m.r32(S["control"] + 4 * CONTROL.index(name))
    def ask(self, box=0):
        """(state, high speed, KB read, KB written, pictures, somebody is watching, width, height)"""
        self.call("ask", box=box); return struct.unpack("<8I", self.m.read(S["told"], 32))

    def log(self):
        at, text = self.m.r32(0x7FF000 + 268), self.m.read(0x7FF000 + 272, 3072); return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    # ------------------------------------------------------------ start and end
    def plug(self, high=True, system="windows"): self.pc = self.m.computer = Computer(self.m, high_speed=high, system=system); return self.pc

    def drive(self, high=True, system="windows", read_only=0, sectors=SECTORS):
        """the camera becomes a drive and the computer looks at it"""
        self.m.w32(S["ram_disk"], sectors); r = self.call("usb_drive_start", S["ram_disk"], read_only); assert r == 0, r
        if not self.m.computer: self.plug(high, system)
        self.pc.wait_ready(); return self.pc.drive()

    def webcam(self, high=True, system="windows"):
        r = self.call("webcam_start"); assert r == 0, r
        if not self.m.computer: self.plug(high, system)
        self.pc.wait_ready(); return self.pc.webcam()

    def stop(self, limit=1000):
        """usb_stop has to come back soon and to leave everything as it was before"""
        self.call("usb_stop"); assert self.us[0] <= limit * 1000, "usb_stop has taken %d ms" % (self.us[0] / 1000); self.off()

    def off(self):
        assert self.unit.r[LINK] >> 31 and self.m.part(System).r.get(8, 0) & 0x8100 == 0x8100, "the unit is not off"
        self.m.run(50); now = self.call("mem_available"), self.call("threads"); assert now == self.before, "memory and threads: %s, before %s" % (now, self.before); assert self.ask()[0] == ALONE

    def fine(self, *lines):
        """nothing has happened that the real parts or the disk would not accept, and the log contains nothing but these lines"""
        assert not self.m.problems, self.m.problems[:5]
        assert not self.m.over, self.m.over
        assert not self.get("wrong"), "the disk has been called %d times in a wrong way" % self.get("wrong")
        log = self.log()[1:]; assert len(log) == len(lines) and all(l in x for l, x in zip(lines, log)), "log: %s" % log                                   # the first line: the clock has lost the time

    # ------------------------------------------------------------ disk
    def same(self): return self.m.read(self.at, SECTORS * 512) == self.disk

    def check(self, d, times=3):
        """the drive works: some pieces are read and written"""
        for _ in range(times):
            n = self.r.choice((1, 2, 8, 100, 129, 300)); lba = self.r.randrange(SECTORS - n); got = d.read(lba, n, 2048); assert got == self.disk[lba * 512:(lba + n) * 512], "read %d, %d" % (lba, n)
            n = self.r.choice((1, 3, 16, 130, 257)); lba = self.r.randrange(SECTORS - n); new = self.r.randbytes(n * 512); d.write(lba, new, 2048); self.disk[lba * 512:(lba + n) * 512] = new
        assert self.same(), "something else is on the disk"

    # ------------------------------------------------------------ webcam
    def jpeg(self, w, h, n):
        """something that looks like a JPEG file with n bytes"""
        return bytes.fromhex("FFD8FFC0001108") + struct.pack(">HH", h, w) + bytes.fromhex("03012200021101031101") + self.r.randbytes(n - 23) + b"\xFF\xD9"

    def send(self, jpeg, wait_ms=500, box=1): assert len(jpeg) <= 0x40000; self.m.write(self.room, jpeg); self.go(("webcam_send", self.room, len(jpeg), int.from_bytes(jpeg[9:11], "big"), wait_ms), box=box)

    def show(self, cam, n, ms=2000):
        """one picture of n bytes goes to the computer and is compared"""
        a = cam.agreed; d = self.jpeg(a.w, a.h, n); self.send(d); got = cam.picture(ms); r = self.wait(1)[0]; assert got == d and r == 0, "picture of %d bytes: %d bytes have come, webcam_send: %d" % (n, len(got), r)


def rw(write, lba, count, long=False):
    """a command block for READ or WRITE, with 10 or 12 bytes"""
    return struct.pack(">BBIIBB", 0xAA if write else 0xA8, 0, lba, count, 0, 0) if long else struct.pack(">BBIBHB", 0x2A if write else 0x28, 0, lba, 0, count, 0)


def give_up(job, ms):
    """the computer begins something and has enough of it after some time. Returns whether it was finished before"""
    try: job(ms); return True
    except Silence: return False


def refused(d, sense, cdb, length=0, data=None):
    """this command has to be refused for this reason"""
    status, _, rest = d.command(cdb, length, data); n = length if data is None else len(data); assert (status, rest) == (1, n), "%s: status %d, residue %d of %d" % (bytes(cdb).hex(" "), status, rest, n)
    s = d.sense(); assert s == sense, "%s: %02X %02X %02X instead of %02X %02X %02X" % (bytes(cdb).hex(" "), *s, *sense); assert d.sense() == (0, 0, 0)


READY = [0, 0, 0, 0, 0, 0]
NO_MEDIUM, CHANGED, NOT_READABLE, NOT_WRITTEN, NO_COMMAND, OUTSIDE, WRONG_FIELD, PROTECTED = (2, 0x3A, 0), (6, 0x28, 0), (3, 0x11, 0), (3, 0x0C, 0), (5, 0x20, 0), (5, 0x21, 0), (5, 0x24, 0), (7, 0x27, 0)


# ------------------------------------------------------------------ what the computer sees

@test(HIGH, FULL)
def drive_looks(high):
    """three systems find the drive, two cameras are two drives"""
    times = []
    for i, system in enumerate(SYSTEMS):
        c = Camera(); number = (0x1234ABCD, 1, 0xFEDCBA98)[i]; c.m.w32(S["usb_number"], number); d = c.drive(high, system); pc = c.pc; times.append(pc.log[0][0]); q = pc.device
        assert (q.vendor, q.product_number, q.kind) == (0x1209, 1, (0, 0, 0)); assert list(pc.strings.values())[1:] == ["VeedPack Drive", "VeedPack", "5650%08X" % number]
        assert [(e.address, e.size) for e in pc.config.endpoints] == [(0x81, 512 if high else 64), (0x02, 512 if high else 64)]; assert d.drives() == 1
        f = d.start_like_windows(); assert (f.name.vendor, f.name.product, f.name.removable, f.medium, f.blocks, f.first) == ("VeedPack", "Drive", True, True, SECTORS, c.disk[:512]) and not f.protected
        assert c.ask()[:2] == (AT_WORK, high); c.m.run(1100); assert c.ask()[0] == THERE; c.check(d); c.stop(); c.fine()
    return "first question of the computer %.0f ms after the plug" % min(times)


@test(HIGH, FULL)
def webcam_looks(high):
    for system in SYSTEMS:
        c = Camera(); cam = c.webcam(high, system); q = c.pc.device; assert (q.vendor, q.product_number, q.kind) == (0x1209, 2, (0xEF, 2, 1)) and c.pc.strings[2] == "VeedPack Camera"
        assert cam.sizes == SIZES and not cam.look(); assert {k: e.size for k, e in cam.stream.settings.items()} == {1: 256, 2: 512, 3: 1024 if high else 512}
        assert c.ask()[:2] == (THERE, high) and not c.ask()[5]; c.stop(); c.fine()


# ------------------------------------------------------------------ drive: data

@test(HIGH, FULL)
def drive_reads(high):
    c = Camera(); d = c.drive(high); m = c.m; m.run(2000); d.ready(); before = c.get("reads"), c.get("sectors_read"); lengths = [1, 2, 7, 8, 9, 127, 128, 129, 255, 256, 257, 385, 1000] + [c.r.randrange(1, 300) for _ in range(8)]
    for i, n in enumerate(lengths):
        lba = SECTORS - n if i % 3 == 0 else c.r.randrange(SECTORS - n); status, got, rest = d.command(rw(0, lba, n, i & 1), n * 512, wants=("in", n * 512)); assert (status, rest) == (0, 0) and got == c.disk[lba * 512:(lba + n) * 512], (lba, n, status, rest)
    assert c.get("largest") == 128 and c.get("sectors_read") - before[1] == sum(lengths) and c.get("reads") - before[0] == sum((n + 127) // 128 for n in lengths)                   # in pieces of 64 KB, nothing twice and nothing for nothing
    assert c.ask()[2] == sum(lengths) // 2 and c.ask()[0] == AT_WORK; assert d.command(rw(0, 5, 0))[0] == 0; assert c.same() and not c.get("writes"); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_writes(high):
    c = Camera(); d = c.drive(high); m = c.m; m.run(2000); lengths = [1, 2, 7, 8, 9, 127, 128, 129, 255, 256, 257, 385, 1000] + [c.r.randrange(1, 300) for _ in range(8)]
    for i, n in enumerate(lengths):
        lba = SECTORS - n if i % 3 == 0 else c.r.randrange(SECTORS - n); new = c.r.randbytes(n * 512); assert d.command(rw(1, lba, n, i & 1), data=new, wants=("out", n * 512)) == (0, b"", 0); c.disk[lba * 512:(lba + n) * 512] = new; assert c.same(), (lba, n)
    assert c.get("largest") == 128 and c.get("sectors_written") == sum(lengths) and c.get("writes") == sum((n + 127) // 128 for n in lengths); assert c.ask()[3] == sum(lengths) // 2
    assert d.command(rw(1, 5, 0))[0] == 0; c.check(d); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_speed(high):
    """an infinitely fast disk, then one like the memory card, then one that is slower than the cable: disk and cable work at the same time"""
    c = Camera(); d = c.drive(high); m = c.m; line = []
    for wait in 0, 14, 100:
        c.set(empty=1, wait=wait); n = 1024 if wait == 14 else 512
        for write in 0, 1:
            t = m.ms; assert d.command(rw(write, 0, n), 0 if write else n * 512, bytes(n * 512) if write else None)[0] == 0; ms = m.ms - t; line.append("%.2f" % (n * 512 / 1000 / ms))
            cable = n * 512 / (5200 if high else 1246); alone = n // 128 * wait; assert ms < max(cable, alone) * 1.03 + 2 * (wait + 65536 / (5200 if high else 1246)), "%.0f ms, the cable needs %.0f ms and the disk %.0f ms" % (ms, cable, alone)
    pieces = []                                             # orders like those of Windows, one after the other
    for wait, blocks, write in (14, 128, 0), (14, 128, 1), (0, 8, 0), (0, 8, 1):
        c.set(wait=wait); count = 6
        for i in range(-3, count):                          # the first ones do not count: until then nothing is read in advance
            if i == 0: t = m.ms
            assert d.command(rw(write, (i + 3) * blocks, blocks), 0 if write else blocks * 512, bytes(blocks * 512) if write else None)[0] == 0
        pieces.append("%.2f" % (count * blocks * 512 / 1000 / (m.ms - t)))
    assert not high or float(pieces[0]) > 4; c.set(empty=0, wait=0); c.check(d); c.stop(); c.fine()
    return "MB/s reading, writing much with a disk of 0 ms: %s, %s; 14 ms per 64 KB: %s, %s; 100 ms: %s, %s. 64 KB with 14 ms: %s, %s. 4 KB with 0 ms: %s, %s" % (*line, *pieces)


@test(HIGH)
def drive_ahead(high):
    """what is read in advance is right, too: small and large pieces one after the other, writing in between, errors, another medium"""
    c = Camera(); d = c.drive(high); at = 0
    for i in range(100):
        n = c.r.choice((1, 3, 8, 8, 8, 60, 128, 240)); at = at if at + n < SECTORS - 300 and c.r.random() < .9 else c.r.randrange(3000); bad = c.r.random() < .1
        if bad: c.set(bad_from=at + n + c.r.randrange(100), bad_count=1)
        assert d.command(rw(0, at, n), n * 512) == (0, c.disk[at * 512:(at + n) * 512], 0), (i, at, n); c.set(bad_count=0); at += n; k = c.r.random()
        if k < .1: w = min(SECTORS - 9, max(0, at + c.r.randrange(-9, 130))); new = c.r.randbytes(4096); d.write(w, new); c.disk[w * 512:w * 512 + 4096] = new
        elif k < .15: c.set(gone=1); refused(d, NO_MEDIUM, rw(0, at + 500, 1), 512); c.disk[:] = c.r.randbytes(len(c.disk)); c.m.write(c.at, c.disk); c.set(gone=0); refused(d, CHANGED, READY)
        elif k < .2: assert d.command(rw(0, at, 1), 1000)[1] == c.disk[at * 512:at * 512 + 512]                     # the rest of the buffer is filled with zeros
        elif k < .25: assert d.command(struct.pack(">BBIBHB", 0x2F, 0, 9, 0, 200, 0))[0] == 0
        elif k < .3: c.m.run(1100); assert d.ready()
    d.read(SECTORS - 300, 300, 100); assert c.same(); c.m.run(1100); d.ready(); c.set(empty=1); counted = []
    for pieces in 1, 2, 3, 40:                              # so many in a row, each of 4 KB: how much is read from the disk, how often?
        d.read(77, 1); before = c.get("reads"), c.get("sectors_read"); [d.command(rw(0, 1000 + 8 * i, 8), 4096) for i in range(pieces)]; counted.append((c.get("reads") - before[0], c.get("sectors_read") - before[1]))
    assert counted == [(1, 8), (3, 24), (4, 40), (8, 8 + 8 + 8 + 16 + 32 + 64 + 128 + 128)], counted; c.set(empty=0); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_slow(high):
    """a card that needs a second for every call keeps the computer waiting, nothing else"""
    c = Camera(); d = c.drive(high, "linux"); c.set(wait=1000); assert d.read(100, 300, 2048) == c.disk[100 * 512:400 * 512]; new = c.r.randbytes(300 * 512); d.write(7, new, 2048); c.disk[7 * 512:307 * 512] = new
    d.ask([0x35] + [0] * 9); assert not c.get("dirty"); assert d.drives() == 1; assert c.same()
    assert not give_up(lambda ms: d.do(d._command(rw(0, 0, 8), 4096), ms), 50); t = c.m.ms; assert len(c.pc.control(0x80, 6, 0x100, 0, 18)) == 18 and c.m.ms - t < 20          # endpoint 0 answers meanwhile
    c.pc.reset(); c.pc.wait_ready(); c.set(wait=0); c.check(d); c.stop(); c.fine()


@test(HIGH)
def drive_large(high):
    """nearly 2 TB: more sectors than a signed number can count"""
    c = Camera(); many = 0xF0000001; d = c.drive(high, sectors=many); assert d.start_like_windows().blocks == many; here = lambda lba, n: b"".join(c.disk[(lba + i) % SECTORS * 512:(lba + i) % SECTORS * 512 + 512] for i in range(n))
    for lba, n in (many - 1, 1), (many - 300, 300), (0x7FFFFFF0, 40), (0x80000000, 8), (0x80000008, 8), (0xEFFFFF00, 257):
        assert d.read(lba, n) == here(lba, n), (lba, n); new = c.r.randbytes(n * 512); d.write(lba, new)
        for i in range(n): c.disk[(lba + i) % SECTORS * 512:(lba + i) % SECTORS * 512 + 512] = new[i * 512:i * 512 + 512]
        assert c.same(), (lba, n)
    refused(d, OUTSIDE, rw(0, many - 1, 2), 1024); refused(d, OUTSIDE, rw(1, many, 1), data=bytes(512)); c.stop(); c.fine()


# ------------------------------------------------------------------ drive: the thirteen cases

@test(HIGH, FULL)
def drive_cases(high):
    """the computer announces another length or another direction than the command means (bulk only 1.0, 6.7)"""
    c = Camera(); d = c.drive(high); seen = {}; k = 0
    for n in 0, 1, 13, 31, 63, 64, 65, 100, 511, 512, 513, 1000, 1024, 1536, 4196, 65536, 66048, 131075:
        for to_pc in (True, False) if n else (False,):
            for way, count in ("none", 0), ("in", 1), ("in", 2), ("in", 129), ("out", 1), ("out", 2), ("out", 129):
                size = count * 512; lba = c.r.randrange(SECTORS - 200); data = None if to_pc or not n else c.r.randbytes(n); k += 1
                cdb = [READY, [0x35] + [0] * 9, rw(0, lba, 0), rw(1, lba, 0), struct.pack(">BBIBHB", 0x2F, 0, lba, 0, 5, 0)][k % 5] if way == "none" else rw(way == "out", lba, count)
                case = 1 if not n and way == "none" else 2 if not n and way == "in" else 3 if not n else (4 if way == "none" else 8 if way == "out" else 5 + (n <= size) + (n < size)) if to_pc else 9 if way == "none" else 10 if way == "in" else 11 + (n <= size) + (n < size)
                status, got, rest = d.command(cdb, n if to_pc else 0, data, wants=(way, size)); seen[case] = seen.get(case, 0) + 1; what = "case %d: %s, %d bytes %s announced" % (case, bytes(cdb).hex(" "), n, "to the computer" if to_pc else "to the camera")
                if case in (2, 3, 7, 8, 10, 13): assert status == 2, "%s: status %d" % (what, status)
                else: assert (status, rest) == (0, n - size), "%s: status %d, residue %d" % (what, status, rest)
                if case in (5, 6): assert got == c.disk[lba * 512:lba * 512 + size], what
                if case in (11, 12): c.disk[lba * 512:lba * 512 + size] = data[:size]
                if k % 9 == 0: assert d.ready() and d.read(lba, 3) == c.disk[lba * 512:lba * 512 + 1536], what
    assert len(seen) == 13 and c.same(); c.check(d); c.stop(); c.fine(); return "%d commands, %d recoveries" % (sum(seen.values()), d.recoveries)


# ------------------------------------------------------------------ drive: commands

@test(HIGH, FULL)
def drive_commands(high):
    c = Camera(); d = c.drive(high); m = c.m; ask = d.command; big = struct.pack(">II", SECTORS - 1, 512); header = bytes([8, 18, 4]) + bytes(17)
    # INQUIRY
    whole = b"\0\x80\x02\x02\x1F\0\0\0VeedPackDrive           " + make.VERSION[:4].encode()
    for n in 0, 1, 5, 35, 36, 37, 64, 255: assert ask([0x12, 0, 0, 0, n, 0], n) == (0, whole[:n], max(0, n - 36)), n
    assert ask([0x12, 0, 0, 1, 0, 0], 256) == (0, whole, 220); assert ask([0x12, 1, 0, 0, 255, 0], 255)[:2] == (0, b"\0\0\0\x02\0\x80"); assert ask([0x12, 1, 0x80, 0, 255, 0], 255)[:2] == (0, b"\0\x80\0\x0C56501234ABCD")
    for page in 0x83, 0xB0, 0xC0: refused(d, WRONG_FIELD, [0x12, 1, page, 0, 255, 0], 255)
    refused(d, WRONG_FIELD, [0x12, 0, 0x80, 0, 255, 0], 255)
    # what is missing stays readable until the next command
    refused(d, NO_COMMAND, [0x9E, 0x10] + [0] * 14, 32); refused(d, NO_COMMAND, [0xA0] + [0] * 11, 16); refused(d, NO_COMMAND, [0x04, 0, 0, 0, 0, 0]); refused(d, NO_COMMAND, [0x15, 0, 0, 0, 24, 0], data=bytes(24)); refused(d, NO_COMMAND, [0x55] + [0] * 9, data=bytes(1000)); refused(d, NO_COMMAND, [0xFF] * 16)
    assert ask([0x9E, 0x10] + [0] * 14)[0] == 1 and d.ready() and d.sense() == (0, 0, 0); assert ask([0xA0] + [0] * 11, 16)[0] == 1 and ask([3, 0, 0, 0, 252, 0], 252)[1][:3] == b"\x70\0\x05"
    # sizes
    assert d.capacity() == SECTORS and ask([0x25] + [0] * 9, 8) == (0, big, 0); assert ask([0x23] + [0] * 6 + [0, 252, 0], 252)[1] == bytes([0, 0, 0, 8]) + struct.pack(">II", SECTORS, 0x02000200)
    # pages of settings
    for page in 0x08, 0x3F, 0x88, 0xBF:
        assert ask([0x1A, 0, page, 0, 192, 0], 192)[1] == bytes([23, 0, 0, 0]) + header; assert ask([0x5A, 0, page, 0, 0, 0, 0, 0, 192, 0], 192)[1] == bytes([0, 26, 0, 0, 0, 0, 0, 0]) + header
    assert ask([0x1A, 0, 0x48, 0, 192, 0], 192)[1] == bytes([23, 0, 0, 0, 8, 18]) + bytes(18); assert ask([0x1A, 0, 0x3F, 0, 4, 0], 4) == (0, bytes([23, 0, 0, 0]), 0); refused(d, WRONG_FIELD, [0x1A, 0, 0x1C, 0, 192, 0], 192); refused(d, WRONG_FIELD, [0x5A, 0, 0x05, 0, 0, 0, 0, 0, 192, 0], 192)
    # places that do not exist
    for lba, n in (SECTORS, 1), (SECTORS - 1, 2), (0xFFFFFFFF, 1), (0xFFFFFFFF, 0), (SECTORS - 100, 101), (0x80000000, 128):
        refused(d, OUTSIDE, rw(0, lba, n), n * 512); refused(d, OUTSIDE, rw(1, lba, n), data=bytes(n * 512)); refused(d, OUTSIDE, struct.pack(">BBIBHB", 0x2F, 0, lba, 0, n, 0))
    refused(d, OUTSIDE, rw(0, 1, 0xFFFFFFFF, True), 512); assert ask(rw(0, SECTORS, 0))[0] == 0
    # VERIFY only reads
    n = c.get("sectors_read"); assert ask(struct.pack(">BBIBHB", 0x2F, 0, 10, 0, 1000, 0))[0] == 0 and c.get("sectors_read") - n == 1000; refused(d, WRONG_FIELD, struct.pack(">BBIBHB", 0x2F, 2, 10, 0, 2, 0), data=bytes(1024))
    for on in 1, 0: assert ask([0x1E, 0, 0, 0, on, 0])[0] == 0
    assert ask([0x1B, 0, 0, 0, 0, 0])[0] == 0 and ask([0x1B, 0, 0, 0, 1, 0])[0] == 0 and d.ready(); c.check(d); assert c.ask()[0] == AT_WORK; c.stop(); c.fine()


@test(HIGH, FULL)
def drive_flush(high):
    """what the computer has written comes from the memory of the disk to the medium: when it asks for it, when it has nothing to do, at the end"""
    c = Camera(); d = c.drive(high); m = c.m; new = c.r.randbytes(5120)
    d.write(0, new); assert c.get("dirty") and not c.get("flushes"); d.ask([0x35] + [0] * 9); assert not c.get("dirty") and c.get("flushes") == 1; d.ask([0x35] + [0] * 9); assert c.get("flushes") == 1               # nothing to do
    d.write(0, new); m.run(400); assert c.get("dirty"); m.run(200); assert not c.get("dirty") and c.get("flushes") == 2; m.run(3000); assert c.get("flushes") == 2
    d.write(0, new); d.ask([0x1B, 0, 0, 0, 0, 0]); assert not c.get("dirty"); d.write(0, new); c.pc.unplug(); m.run(200); assert not c.get("dirty"); c.pc.plug(); c.pc.wait_ready(); d.write(0, new); c.pc.reset(); m.run(20); assert not c.get("dirty"); c.pc.wait_ready()
    c.set(bad_flush=1); d.write(0, new); n = c.get("flushes"); m.run(5000); assert c.get("flushes") == n + 1; refused(d, NOT_WRITTEN, [0x35] + [0] * 9); c.set(bad_flush=0); d.ask([0x35] + [0] * 9); assert not c.get("dirty")          # not again and again, but if the computer wants it
    d.write(0, new); c.disk[:5120] = new; c.stop(); assert not c.get("dirty") and c.same(); c.fine()


@test(HIGH, FULL)
def drive_protected(high):
    c = Camera(); d = c.drive(high, read_only=1); assert d.start_like_windows().medium and d.protected() and d.command([0x5A, 0, 0x3F, 0, 0, 0, 0, 0, 192, 0], 192)[1][3] == 0x80
    for n in 1, 128, 300: refused(d, PROTECTED, rw(1, 5, n), data=c.r.randbytes(n * 512)); assert d.read(3, 9) == c.disk[1536:6144]
    refused(d, PROTECTED, rw(1, 5, 2), data=bytes(100)); assert not c.get("writes") and c.same(); c.stop(); d = c.drive(high); assert not d.protected(); c.check(d); c.stop(); c.fine()


# ------------------------------------------------------------------ drive: medium

@test(HIGH, FULL)
def drive_medium(high):
    """no card, a card that goes out and comes back, another one, one that nobody can read"""
    c = Camera(); c.set(gone=1); d = c.drive(high, sectors=0); assert not d.start_like_windows().medium
    for cdb, n in (READY, 0), ([0x25] + [0] * 9, 8), ([0x23] + [0] * 6 + [0, 252, 0], 252), (rw(0, 0, 8), 4096), (rw(0, 0, 0), 0), (struct.pack(">BBIBHB", 0x2F, 0, 0, 0, 1, 0), 0): refused(d, NO_MEDIUM, cdb, n)
    refused(d, NO_MEDIUM, rw(1, 0, 8), data=bytes(4096)); assert d.inquiry().removable and d.protected() is False; d.ask([0x35] + [0] * 9); assert d.command([0x1B, 0, 0, 0, 0, 0])[0] == 0
    c.set(gone=0); c.m.w32(S["ram_disk"], SECTORS); refused(d, CHANGED, READY); assert d.ready(); c.check(d)
    for wait in 0, 1500:                                    # it goes out while nobody looks, and while the computer works
        c.set(gone=1); c.m.run(wait)
        if wait: refused(d, NO_MEDIUM, READY)
        refused(d, NO_MEDIUM, rw(0, 9, 300), 300 * 512); refused(d, NO_MEDIUM, READY); refused(d, NO_MEDIUM, rw(1, 9, 300), data=bytes(300 * 512)); c.set(gone=0); refused(d, CHANGED, rw(0, 9, 1), 512) if wait else refused(d, CHANGED, READY); c.check(d)
    c.set(gone=1); refused(d, NO_MEDIUM, rw(1, 9, 300), data=bytes(300 * 512)); c.m.run(1000); c.set(gone=0); refused(d, CHANGED, [0x25] + [0] * 9, 8); c.check(d)
    c.set(bad_count=0xFFFFFFFF); refused(d, NOT_READABLE, rw(0, 0, 1), 512); c.m.run(1500); assert d.ready(); c.set(bad_count=0); c.check(d); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_ejected(high):
    c = Camera(); d = c.drive(high); d.write(0, bytes(512)); c.disk[:512] = bytes(512); d.ask([0x1B, 0, 0, 0, 2, 0]); assert not c.get("dirty") and c.ask()[0] == EJECTED; n = c.get("reads")
    for _ in range(3): refused(d, NO_MEDIUM, READY); refused(d, NO_MEDIUM, rw(0, 0, 1), 512); c.m.run(1000)
    assert c.get("reads") == n and c.ask()[0] == EJECTED; d.ask([0x1B, 0, 0, 0, 3, 0]); refused(d, CHANGED, READY); c.check(d); assert c.ask()[0] == AT_WORK
    d.ask([0x1B, 0, 0, 0, 2, 0]); c.pc.control(0, 9, 0, 0); c.m.run(100); assert c.ask()[0] == EJECTED              # Linux takes the configuration back. The unit does not tell which one was chosen,
    assert all("before the computer has chosen the configuration" in p for p in c.m.problems); c.m.problems.clear()                      # so the camera listens although nobody will come
    c.pc.unplug(); c.m.run(200); assert c.ask()[0] == ALONE; c.pc.plug(); c.pc.wait_ready(); assert c.ask()[0] != EJECTED and d.start_like_windows().medium; c.check(d); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_errors(high):
    """sectors that cannot be read or written, at many places of a command"""
    c = Camera(); d = c.drive(high)
    for bad in 0, 1, 127, 128, 129, 255, 256, 299:
        c.set(bad_from=100 + bad, bad_count=1); status, got, rest = d.command(rw(0, 100, 300), 300 * 512); good = bad // 128 * 128 * 512; assert (status, rest) == (1, 300 * 512 - good) and got == c.disk[51200:51200 + good], (bad, status, rest); assert d.sense() == NOT_READABLE
        refused(d, NOT_READABLE, struct.pack(">BBIBHB", 0x2F, 0, 100, 0, 300, 0)); new = c.r.randbytes(300 * 512); status, _, rest = d.command(rw(1, 100, 300), data=new); assert (status, rest) == (1, 300 * 512 - good) and d.sense() == NOT_WRITTEN
        c.disk[51200:51200 + bad * 512] = new[:bad * 512]; assert c.same(); assert d.read(0, 100) == c.disk[:51200] and d.read(400, 200) == c.disk[400 * 512:600 * 512]
    c.set(bad_count=0); c.check(d); c.stop(); c.fine()


# ------------------------------------------------------------------ drive: trouble

@test(HIGH, FULL)
def drive_nonsense(high):
    """things that are no commands: the drive stalls until the computer begins again"""
    c = Camera(); d = c.drive(high); good = struct.pack("<IIIBBB", 0x43425355, 1, 0, 0, 0, 6).ljust(31, b"\0"); before = c.get("reads")
    for block in (b"\0", good[:30], good + b"\0", b"\0" + good[1:], good[:13] + b"\x01" + good[14:], good[:14] + b"\0" + good[15:], good[:14] + b"\x11" + good[15:], good + bytes(33), good + bytes(69), bytes(511), bytes(512), bytes(513), c.r.randbytes(600), bytes(1200)):
        d.wrong(block); assert d.ready() and d.read(77, 5) == c.disk[77 * 512:82 * 512]
    for kind, what, value, index, data in ((0xA1, 0xFE, 1, 0, 1), (0xA1, 0xFE, 0, 0, 2), (0x21, 0xFE, 0, 0, 0), (0x21, 0xFF, 1, 0, 0), (0x21, 0x42, 0, 0, bytes(10)), (0xA1, 0x42, 0, 0, 10), (0xC0, 1, 0, 4, 16), (0x40, 1, 0, 0, 0), (0x40, 2, 0, 0, bytes(70)),
                                           (0x80, 6, 0x2100, 0, 9), (0x80, 6, 0x0F00, 0, 5), (0x80, 6, 0x0201, 0, 9), (0x80, 6, 0x0304, 0x409, 255), (0x80, 6, 0x03EE, 0, 18), (0x81, 6, 0x2200, 0, 64)):
        try: got = c.pc.control(kind, what, value, index, data); raise AssertionError("%02X %02X %04X: %s" % (kind, what, value, got))
        except Stall: pass
        assert c.pc.control(0xA1, 0xFE, 0, 0, 1) == b"\0"
    assert c.pc.control(0x80, 0, 0, 0, 2) == b"\1\0" and c.pc.control(0x80, 8, 0, 0, 1) == b"\1"; d.recover(); d.recover(); c.check(d); c.stop(); c.fine()


@test(HIGH, FULL)
def drive_given_up(high):
    """the computer does not go on in the middle of a command, then it begins again: with the reset request of the drive, with a bus reset or with another plug"""
    c = Camera(); d = c.drive(high, "linux"); size = 512 if high else 64
    for i in range(24 if high else 18):
        write = i & 1; n = c.r.choice((1, 2, 128, 300)); lba = c.r.randrange(SECTORS - n); data = c.r.randbytes(n * 512); after = c.r.choice((0, size, 2 * size, 3 * size, n * 512 // 2 & -size, n * 512)); after = min(after, n * 512)
        d.begin(rw(write, lba, n), n * 512, data if write else None, after); c.m.run(c.r.choice((0, 1, 30, 700)))
        if i % 3 == 0: d.recover()
        elif i % 3 == 1: c.pc.reset(); c.pc.wait_ready()
        else: c.pc.unplug(); c.m.run(c.r.choice((5, 60, 300))); c.pc.plug(); c.pc.wait_ready()
        if write: now = c.m.read(c.at + lba * 512, n * 512); assert all(now[k:k + 512] in (data[k:k + 512], c.disk[lba * 512 + k:lba * 512 + k + 512]) for k in range(0, n * 512, 512)); c.disk[lba * 512:(lba + n) * 512] = now
        c.check(d, 1)
    c.stop(); c.fine()


@test(HIGH, FULL)
def drive_interrupted(high):
    """bus reset, cable out, usb_stop at any moment, also with a slow disk"""
    c = Camera(); d = c.drive(high, "macos"); m = c.m; slowest = 0
    for i in range(30 if high else 21):
        c.set(wait=c.r.choice((0, 0, 0, 15, 200))); write = c.r.random() < .5; n = c.r.choice((8, 128, 500)); lba = c.r.randrange(SECTORS - n); data = c.r.randbytes(n * 512)
        ended = give_up(lambda ms: d.do(d._command(rw(write, lba, n), 0 if write else n * 512, data if write else None), ms), c.r.uniform(0, 3 + n / (8 if high else 2)))
        if i % 3 == 0: c.pc.reset()
        elif i % 3 == 1: c.pc.unplug(); m.run(c.r.uniform(0, 300)); c.pc.plug()
        else: c.call("usb_stop", box=1); slowest = max(slowest, c.us[0] / 1000); c.off(); d = None
        c.set(wait=0)
        if d is None: d = c.drive(high)
        c.pc.wait_ready(); assert d.ready()                 # the disk may still have been busy with the last piece until now
        if write: now = m.read(c.at + lba * 512, n * 512); assert all(now[k:k + 512] in (data[k:k + 512], b"" if ended else c.disk[lba * 512 + k:lba * 512 + k + 512]) for k in range(0, n * 512, 512)); c.disk[lba * 512:(lba + n) * 512] = now
        c.check(d, 1)
    c.stop(); c.fine(); return "usb_stop needs up to %.0f ms, the disk had up to 200 ms to do" % slowest


@test(HIGH, FULL)
def drive_sleeps(high):
    c = Camera(); d = c.drive(high)
    for _ in range(3): c.pc.suspend(); c.m.run(500); c.pc.resume(); c.check(d, 1)
    c.pc.unplug(); c.m.run(20); c.pc.plug(); c.pc.wait_ready(); c.check(d, 1); c.stop(); c.fine()                     # a bad contact, shorter than the camera notices


# ------------------------------------------------------------------ webcam

@test(HIGH, FULL)
def webcam_agrees(high):
    """probe and commit: whatever the computer wants, it gets something that exists"""
    c = Camera(); cam = c.webcam(high); pc = c.pc; wish = "<HBBIHHHHHII"; pack = lambda *v: struct.pack(wish, *v)
    ask = lambda request, selector=1, n=26: pc.control(0xA1, request, selector << 8, 1, n)
    tell = lambda d, selector=1: pc.control(0x21, 1, selector << 8, 1, d)
    right = lambda size, hint=0: pack(hint, 1, size, 400000, 0, 0, 0, 0, 0, SIZES[size - 1][0] * SIZES[size - 1][1] * 2, 1024 if high else 512)
    for selector in 1, 2:
        assert [ask(r, selector) for r in (0x81, 0x82, 0x83, 0x87)] == [right(1)] * 4 and ask(0x84, selector) == bytes(26) and ask(0x85, selector, 2) == b"\x1A\0" and ask(0x86, selector, 1) == b"\3"
        for size in 2, 3, 1, 0, 4, 255, 3:
            for hint, form, interval, more in (1, 1, 400000, 0), (0, 0, 0, 0xFFFFFFFF), (0x1F, 2, 333333, 1), (1, 255, 10 ** 7, 100):
                tell(pack(hint, form, size, interval, 1, 2, 3, 4, 5, more, more), selector); now = size if 0 < size < 4 else 1; assert ask(0x81, selector) == right(now, hint), (size, hint); assert ask(0x87, selector) == right(1, hint)
        assert ask(0x82) == ask(0x83) == right(3, 1) and ask(0x81, selector, 48) == right(3, 1) and ask(0x81, selector, 4) == right(3, 1)[:4]
        tell(right(2) + bytes(8), selector); assert ask(0x81, selector) == right(2); tell(bytes(26), selector)
    tell(right(3), 2); tell(right(2), 1); assert ask(0x81, 2) == right(3) and ask(0x81, 1) == right(2)                # only the decision counts
    for wrong in (0x21, 1, 0x100, 1, bytes(25)), (0x21, 1, 0x100, 1, bytes(300)), (0x21, 1, 0x300, 1, bytes(11)), (0xA1, 0x81, 0x300, 1, 11), (0xA1, 0x81, 0x100, 0, 26), (0xA1, 0x81, 0x100, 0x100, 1), (0xA1, 0x81, 0x200, 0x200, 2), (0xA1, 0x88, 0x100, 1, 26), \
                 (0xA1, 1, 0x100, 1, 26), (0x21, 0x81, 0x100, 1, 0), (0x22, 1, 0x100, 0x85, bytes(3)), (0xC0, 0, 0, 0, 8), (0xA1, 0xFE, 0, 0, 1):
        try: pc.control(*wrong); raise AssertionError(wrong)
        except Stall: pass
    pc.control(1, 11, 1, 1, 0); c.m.run(10); assert c.ask()[4:] == (0, 1, 320, 240); pc.control(1, 11, 0, 1, 0); c.m.run(10); assert not c.ask()[5]; c.stop(); c.fine()


@test(HIGH, FULL)
def webcam_pictures(high):
    """every size, files from 1 KB to 200 KB arrive exactly as they are"""
    c = Camera(); cam = c.webcam(high); room = 1012 if high else 500; n = 0
    for i, (w, h) in enumerate(SIZES):
        a = cam.start(w, h, 30 if i else None); assert (a.interval, a.setting) == (400000, 3 if high else 2); c.m.run(10); assert c.ask() == (AT_WORK, high, 0, 0, n, 1, w, h)
        for bytes in [(1000, 511, 512, 513), (room - 1, room, room + 1, 2 * room), (2048, 2049, 5 * room, 1024)][i] + (65536, min(204800, a.picture), c.r.randrange(1000, 150000)): c.show(cam, bytes); n += 1
        cam.stop(); c.m.run(10); assert c.ask()[:6] == (THERE, high, 0, 0, n, 0)
    c.stop(); c.fine()


@test(HIGH, FULL)
def webcam_rate(high):
    """as many pictures as possible, for one second"""
    c = Camera(); line = []
    for system, bytes in ("windows", 70000), ("linux", 15000), ("macos", 200000 if high else 40000):
        cam = c.webcam(high, system); cam.start(1280, 720); d = c.jpeg(1280, 720, bytes); c.m.write(c.room, d); c.go(("film", c.room, bytes, 1280, 1000), box=2); c.m.run(1600); assert not cam.job.over, cam.job.error
        n = c.wait(2)[0]; assert len(cam.pictures) == n and set(cam.pictures) == {d}; line.append("%d of %d KB" % (n, bytes // 1000)); cam.stop(); c.stop()
    c.fine(); return "pictures per second: " + ", ".join(line)


@test(HIGH, FULL)
def webcam_watcher(high):
    """the computer stops watching in the middle of a picture, chooses another size, starts again. The next picture is complete"""
    c = Camera(); cam = c.webcam(high, "linux"); m = c.m; slowest = 0
    for i in range(30 if high else 20):
        w, h = SIZES[c.r.randrange(3)]; cam.start(w, h); m.run(5); assert c.ask()[5:] == (1, w, h)
        for _ in range(c.r.randrange(3)): c.show(cam, c.r.randrange(1000, 20000))
        c.send(c.jpeg(w, h, 100000), 1000); m.run(c.r.uniform(0, 14 if high else 210)); done = not c.busy(1); t = m.ms; cam.stop(); r = c.wait(1)[0]; slowest = max(slowest, m.ms - t); assert r == 0 if done else r in (0, E_NOT_THERE), r
        if i % 3 == 0: assert c.call("webcam_send", c.room, 1000, w, 500, box=1) == E_NOT_THERE and c.us[0] < 5000
    assert slowest < 50, slowest; c.stop(); c.fine(); return "webcam_send ends %.0f ms after the computer has stopped" % slowest


@test(HIGH, FULL)
def webcam_hangs(high):
    """the computer wants pictures but does not fetch any for some time; pictures that are too large for the time"""
    c = Camera(); cam = c.webcam(high); m = c.m; cam.start(640, 480); c.show(cam, 30000); job = cam.job
    for _ in range(3):
        c.pc.jobs.remove(job)                               # two pictures are lost, so that the next one has another number than the last one that has arrived
        for k in range(2): assert c.call("webcam_send", c.room, 30000, 640, 100, box=1) == E_TIMEOUT and 90 < c.us[0] / 1000 < 150, c.us
        assert c.ask()[5]; job.at = m.cycles; c.pc.jobs.append(job); cam.pictures.clear(); c.show(cam, 40000)
    limit = (8096 if high else 500) * 20; c.send(c.jpeg(640, 480, limit + 1000), 20); assert c.wait(1)[0] == E_TIMEOUT and c.us[0] < 2000; m.run(100); assert not cam.pictures and not cam.job.over; c.show(cam, 30000)
    for w, h, n in (1280, 720, 1 << 18), (320, 240, 153601): cam.stop(); cam.start(w, h); assert c.call("webcam_send", c.room, n, w, 60000, box=1) == E_TIMEOUT; c.show(cam, 1000)            # nobody could take them
    cam.stop(); c.stop(); c.fine()


@test(HIGH, FULL)
def webcam_changes(high):
    """the computer chooses another size, and the camera goes on offering finished pictures of the old one: nothing of them is on the bus any more"""
    c = Camera(); cam = c.webcam(high); m, pc, u = c.m, c.pc, c.unit; cut = 0
    for i in range(24 if high else 15):
        old, new = c.r.sample(range(3), 2); w, h = SIZES[old]; n = c.r.choice((2000, 30000, 90000)); pc.hasty = bool(i & 1); cam.start(w, h); m.write(c.room, c.jpeg(w, h, n)); c.go(("film", c.room, n, w, 200), box=2); m.run(c.r.uniform(0, 60))
        if i % 3 == 0: pc.control(0x21, 1, 0x200, 1, struct.pack("<HBBI", 0, 1, new + 1, 400000).ljust(26, b"\0")); sent = u.sent; cut += len(cam.now) > 0 and not cam.done; m.run(20); assert u.sent == sent, "%d bytes after the commit" % (u.sent - sent)          # without setting 0 before
        cam.stop(); cam.start(*SIZES[new]); sent = u.sent; c.wait(2); assert u.sent == sent and not cam.job.over, "%d bytes of the old size: %s" % (u.sent - sent, cam.job.error); c.show(cam, 5000); cam.stop()
    assert cut, "no commit has come in the middle of a picture"; cam.start(640, 480); sent = u.sent; hook = m.u.hook_add(UC_HOOK_CODE, lambda *_: m.w32(S["chosen"], 1), None, S["usb_wake"], S["usb_wake"]); m.u.ctl_flush_tb()
    assert c.call("webcam_send", c.room, 5000, 640, 500, box=1) == E_NOT_THERE and u.sent == sent, u.sent - sent         # it chooses after webcam_send has looked and before the thread takes the picture
    m.u.hook_del(hook); m.u.ctl_flush_tb(); m.w32(S["chosen"], 0); c.show(cam, 5000); cam.stop(); c.stop(); c.fine(); return "%d pictures broken off by a commit" % cut


@test(HIGH, FULL)
def webcam_late(high):
    """the computer chooses a setting at the last moment before a picture: it does not begin, because the interrupt would abort it at once"""
    c = Camera(); cam = c.webcam(high); cam.start(640, 480); c.show(cam, 3000)
    for _ in range(3): c.m.write(c.room, c.jpeg(640, 480, 50000)); sent = c.unit.sent; c.go(("picture_too_late", c.room, 50000), box=1); c.m.run(5); c.pc.control(1, 11, 3 if high else 2, 1, 0); assert c.unit.flags[FLAG_D] & 1 << 9; assert c.wait(1)[0] == E_NOT_THERE and c.unit.sent == sent, c.unit.sent - sent; c.show(cam, 3000)
    cam.stop(); c.stop(); c.fine()


@test(HIGH, FULL)
def webcam_interrupted(high):
    """bus reset, cable out, usb_stop at any moment, also while another thread is sending"""
    c = Camera(); cam = c.webcam(high, "macos"); m = c.m
    for i in range(30 if high else 20):
        w, h = SIZES[i % 3]; cam.start(w, h); n = c.r.randrange(1000, 90000); m.write(c.room, c.jpeg(w, h, n)); c.go(("film", c.room, n, w, 150), box=2); m.run(c.r.uniform(0, 120)); assert not cam.job.over or cam.job.error is None, cam.job.error
        if i % 4 == 0: c.pc.reset()
        elif i % 4 == 1: c.pc.unplug(); m.run(c.r.uniform(0, 300)); c.pc.plug()
        elif i % 4 == 2: cam.stop()
        else: c.call("usb_stop", box=1); assert c.us[0] < 100000, c.us; c.wait(2); c.off(); cam = None
        if cam is None: cam = c.webcam(high)
        c.pc.wait_ready(); c.wait(2); m.run(10); cam = c.pc.webcam(); assert not c.ask()[5]; cam.start(w, h); c.show(cam, 5000); cam.stop()
    c.stop(); c.fine()


# ------------------------------------------------------------------ endpoint 0

@test(HIGH, FULL)
def requests_given_up(high):
    """the computer does not finish its question and asks the next one: that one is answered from the beginning"""
    c = Camera(); cam = c.webcam(high); pc = c.pc; whole = pc.control(0x80, 6, 0x200, 0, 1000); assert len(whole) == 256; wish = lambda size: struct.pack("<HBBI", 0, 1, size, 400000).ljust(26, b"\0")
    def begin(kind, what, value, index, data, packets):
        n = data if isinstance(data, int) else len(data); p = Pipe(0, 64); p.toggle = 1
        while not pc.port.setup(pc.address, struct.pack("<BBHHH", kind, what, value, index, n)): yield 20
        for i in range(packets): yield from pc._in(p, 1000) if kind & 0x80 else pc._out(p, data[i * 64:i * 64 + 64], 1000)
        yield c.r.choice((1, 10, 40, 500))
    for i in range(150):
        what = c.r.choice([(0x80, 6, 0x200, 0, 1000, 5), (0x80, 6, 0x200, 0, 256, 4), (0x80, 6, 0x100, 0, 18, 1), (0x80, 6, 0x302, 0x409, 255, 1), (0xA1, 0x81, 0x100, 1, 26, 1), (0x21, 1, 0x100, 1, wish(1 + i % 3), 1)]); pc.do(begin(*what[:5], c.r.randrange(what[5] + 1)), 1000)
        if i & 1: assert pc.control(0x80, 6, 0x200, 0, 1000) == whole
        else: size = 1 + c.r.randrange(3); pc.control(0x21, 1, 0x100, 1, wish(size)); assert pc.control(0xA1, 0x81, 0x100, 1, 26)[3] == size
    cam.start(320, 240); c.show(cam, 9000); cam.stop(); c.stop(); c.fine()


@test(HIGH, FULL)
def requests_of_the_standard(high):
    """those that the unit answers itself. If the computer stalls an endpoint, the drive waits until it has ended that"""
    c = Camera(); d = c.drive(high); pc = c.pc; assert pc.control(0x80, 0, 0, 0, 2) == b"\1\0" and pc.control(0x80, 8, 0, 0, 1) == b"\1" and pc.control(0x81, 10, 0, 0, 1) == b"\0"
    for end in 0x81, 0x02:
        assert pc.control(0x82, 0, 0, end, 2) == b"\0\0"; pc.control(2, 3, 0, end); assert pc.control(0x82, 0, 0, end, 2) == b"\1\0"; c.m.run(30); pc.clear_stall(end); assert pc.control(0x82, 0, 0, end, 2) == b"\0\0"; c.check(d, 1)
    c.stop(); c.fine()


# ------------------------------------------------------------------ is there a computer?

@test(HIGH, FULL)
def computer_or_charger(high):
    c = Camera(); m = c.m; m.run(1000); times = []; assert not c.call("usb_computer") and c.us[0] < 60000; c.off()      # no cable
    m.usb = 1; m.run(300); assert not c.call("usb_computer") and 2000 < c.us[0] / 1000 < 2400, c.us; charger = c.us[0] / 1000; c.off()
    c.go(("usb_computer",)); m.run(1000); m.usb = 0; t = m.ms; assert not c.wait()[0] and m.ms - t < 150; c.off(); m.run(500)                    # the cable goes out meanwhile
    for i in range(6):
        c.plug(high, SYSTEMS[i % 3]); m.run(300); assert c.call("usb_computer") == 1; times.append(c.us[0] / 1000)
        if i & 1: d = c.drive(high); c.check(d, 1)
        else: cam = c.webcam(high); cam.start(*SIZES[i // 2]); c.show(cam, 9000); cam.stop()
        c.stop(); assert c.call("usb_computer") == 1; times.append(c.us[0] / 1000); m.computer = None; m.run(500)
    c.plug(high); c.drive(high); assert not c.call("usb_computer") and c.us[0] < 1000; c.check(c.pc.drive(), 1); c.stop(); c.fine()                    # the unit is in use: nothing happens
    return "a computer is known after %.0f to %.0f ms, a charger after %.0f ms" % (min(times), max(times), charger)


@test()
def starting():
    """starts and stops in any order, not enough memory"""
    c = Camera(); m = c.m; disk = S["ram_disk"]; c.stop(); c.stop()
    for a, b in ("usb_drive_start", "webcam_start"), ("webcam_start", "usb_drive_start"): assert c.calls((a, disk, 0), (a, disk, 0), (b, disk, 0)) == [0, E_BUSY, E_BUSY]; c.stop()
    for _ in range(10): assert c.call("usb_drive_start", disk, 0) == 0; m.run(c.r.uniform(0, 60)); c.call("usb_stop"); assert c.call("webcam_start") == 0; m.run(c.r.uniform(0, 60)); c.call("usb_stop")
    c.off(); c.plug()
    for i in range(12):                                     # the unit is stopped at every step of its start and of the computer's
        assert c.call("webcam_start" if i & 1 else "usb_drive_start", disk, 0) == 0; m.run(c.r.uniform(0, 900)); c.call("usb_stop"); assert c.us[0] < 100000, c.us; assert c.unit.r[LINK] >> 31
    c.off(); free = c.before[0]; most = c.call("mem_alloc", free - 200000); assert most > 0; left = c.call("mem_available")
    for rest in 130000, 3000, 1000:
        now = c.call("mem_available"); more = c.call("mem_alloc", now - rest) if now > rest + 64 else 0; assert c.call("usb_drive_start", disk, 0) in ((0, E_NO_MEMORY) if rest > 100000 else (E_NO_MEMORY,)); c.call("usb_stop"); r = c.call("webcam_start"); assert r in (0, E_NO_MEMORY); c.call("usb_stop"); m.run(50); c.call("mem_free", more) if more else None
        assert c.call("mem_available") == left
    c.call("mem_free", most); d = c.drive(); c.check(d); c.stop(); c.fine()


# ------------------------------------------------------------------ what nobody knows about the unit

def trial(c, high, system):
    """a bit of everything"""
    m, r = c.m, c.r; d = c.drive(high, system); assert d.start_like_windows().medium; c.check(d, 1); good = struct.pack("<IIIBBB", 0x43425355, 1, 0, 0, 0, 6).ljust(31, b"\0")
    for n, cdb, status in (100, READY, 0), (24, [0x15, 0, 0, 0, 24, 0], 1), (1300, [0x55] + [0] * 9, 1), (513, READY, 0), (63, READY, 0), (600, rw(1, 9, 1), 0), (1536, rw(1, 9, 2), 0), (100, rw(1, 9, 1), 2), (512, rw(0, 9, 1), 2), (2048, rw(1, 9, 5), 2):
        data = r.randbytes(n); got = d.command(cdb, data=data, wants=("out", {600: 512, 1536: 1024, 2048: 2560}.get(n, 0)) if n in (600, 1536, 2048) else None); assert got[0] == status, (n, got)
        if n in (600, 1536): used = cdb[8] * 512; c.disk[9 * 512:9 * 512 + used] = data[:used]
    for n, cdb, status in (100, READY, 0), (700, rw(0, 9, 1), 0), (513, rw(0, 9, 1), 0), (512, rw(0, 9, 2), 2), (1024, rw(1, 9, 1), 2): assert d.command(cdb, n, wants=("in", {700: 512, 513: 512, 512: 1024}.get(n, 0)) if n < 1024 and n > 100 else None)[0] == status, n
    for block in good[:30], bytes(64), bytes(600): d.wrong(block)
    for write in 0, 1:
        for after in 0, 1024, 3072: d.begin(rw(write, 50, 100), 51200, bytes(c.disk[25600:76800]) if write else None, after); r.choice((d.recover, lambda: (c.pc.reset(), c.pc.wait_ready())))(); c.check(d, 1)
    d.ask([0x1B, 0, 0, 0, 2, 0]); assert not d.ready(); c.pc.reset(); c.pc.wait_ready(); assert d.start_like_windows().medium; c.stop(); assert c.call("usb_computer") == 1; cam = c.webcam(high); cam.look()
    for w, h in SIZES:
        cam.start(w, h)
        for n in 1000, 1024, 30000: c.show(cam, n)
        c.send(c.jpeg(w, h, 50000)); m.run(r.uniform(0, 20)); cam.stop(); c.wait(1)
    c.pc.reset(); c.pc.wait_ready(); cam = c.pc.webcam(); cam.start(640, 480); c.show(cam, 7000); c.pc.unplug(); m.run(200); c.pc.plug(); c.pc.wait_ready(); cam = c.pc.webcam(); cam.start(640, 480); c.show(cam, 7000); c.stop(); m.computer = None; m.run(100); c.fine()


@test(*[{"switch": k} for k in ("nothing", *UNKNOWN, "everything")])
def unknown(switch):
    """the unit answers in the other way where the page can only guess (switches of parts_usb.py)"""
    c = Camera(**(UNKNOWN if switch == "everything" else {switch: UNKNOWN[switch]} if switch in UNKNOWN else {})); trial(c, True, "windows"); trial(c, False, "linux")


@test(HIGH, FULL)
def strange_flags(high):
    """flags that nobody expects: they must not disturb anything and the interrupt must come to its end"""
    c = Camera(); d = c.drive(high); u = c.unit; flags = [(FLAG_A, 1 << i) for i in (1, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 20, 21, 22, 23, 24, 25, 28, 31)] + [(FLAG_B, 1 << i) for i in (24, 26, 27, 28, 29, 30)] + [(FLAG_C, 0x7FFF), (FLAG_D, 1), (FLAG_D, 2), (FLAG_D, 0x100), (FLAG_D, 0x2080)]
    for _ in range(2 if high else 1):
        for group, bit in flags: lba = c.r.randrange(4000); assert give_up(lambda ms: d.do(d._command(rw(0, lba, 9), 4608), ms), c.r.uniform(.1, .6)) or not c.m.over; u.raise_flag(group, bit); d.recover(); c.check(d, 1) if group != FLAG_A or bit > 32 else None
    c.stop(); c.fine()


# ------------------------------------------------------------------ everything

@test(*[{"seed": i} for i in range(8)])
def wild(seed):
    """a long random run: a person and a computer do whatever comes into their minds"""
    r = random.Random(seed + 100); c = Camera(seed, **{k: v for k, v in UNKNOWN.items() if r.random() < .5}); m = c.m; what = d = cam = None; done = {}
    for step in range(120):
        high = r.random() < .6; a = r.choice(("start", "stop", "plug", "unplug", "reset", "look", "work", "work", "work", "work", "work", "work", "break")); done[a] = done.get(a, 0) + 1; pc = c.pc if m.computer else None
        try:
            if a == "start" and not what: what = r.choice(("drive", "webcam")); x = c.call("usb_drive_start", S["ram_disk"], 0) if what == "drive" else c.call("webcam_start"); assert x == 0, x
            elif a == "stop" and what: c.call("usb_stop"); assert c.us[0] < 1000000; what = None; c.off()
            elif a == "plug" and not pc: c.plug(high, r.choice(SYSTEMS))
            elif a == "unplug" and pc: pc.unplug(); m.run(r.uniform(0, 400))
            elif a == "look" and not what: assert c.call("usb_computer") == bool(pc)
            elif pc and what:
                pc.wait_ready(5000)
                if a == "reset": pc.reset(); pc.wait_ready()
                elif what == "drive":
                    d = pc.drive(); d.start_like_windows(); c.set(wait=r.choice((0, 0, 0, 20)))
                    if a == "break": n = r.randrange(1, 200); lba = r.randrange(3000); give_up(lambda ms: d.do(d._command(rw(0, lba, n), n * 512), ms), r.uniform(0, 15)); r.choice((pc.reset, d.recover, pc.unplug, lambda: c.go(("usb_stop",), box=1)))()
                    else: c.check(d, 2)
                else:
                    cam = pc.webcam(); w, h = r.choice(SIZES); cam.start(w, h)
                    if a == "break": c.send(c.jpeg(w, h, 60000)); m.run(r.uniform(0, 20)); r.choice((pc.reset, cam.stop, pc.unplug, lambda: c.go(("usb_stop",), box=2)))(); c.wait(1)
                    else: [c.show(cam, r.randrange(1000, 60000)) for _ in range(3)]; cam.stop()
                for box in 1, 2:
                    if c.busy(box) or a == "break" and c.count.get(box) and what and c.unit.r[LINK] >> 31 and pc and c.pc is m.computer: c.wait(box); what = None if not c.ask()[0] and c.call("threads") == c.before[1] else what
        except AssertionError as e: raise AssertionError("step %d, %s, %s: %s" % (step, what, a, e)) from None
        except TROUBLE as e: raise AssertionError("step %d, %s, %s: %s: %s" % (step, what, a, type(e).__name__, e)) from None
        assert not m.problems, (step, what, a, m.problems[:3])
    if what: c.call("usb_stop")
    m.computer = None; m.run(100); c.off(); assert c.same(); c.fine(); return ", ".join("%s %d" % x for x in sorted(done.items()))


@test(HIGH)
def stack(high):
    """how much of its stack the thread of the driver has needed"""
    c = Camera(); d = c.drive(high); d.start_like_windows(); c.check(d); c.set(gone=1); d.ready(); d.sense(); c.set(gone=0); d.ready(); d.sense(); a = c.call("stack_left"); c.stop(); cam = c.webcam(high); cam.start(640, 480); c.show(cam, 20000); b = c.call("stack_left"); c.stop(); c.fine()
    assert min(a, b) > 1500; return "never used: %d bytes as a drive, %d as a webcam (of 3072; the functions of the disk need some, too)" % (a, b)


# ------------------------------------------------------------------ start

def title(f, variant): return " ".join([f.__name__, *["high" if v is True else "full" if v is False else str(v) for v in variant.values()]])


def one(f, variant):
    """one test in a process of its own. Returns whether it has passed, and a line about it"""
    global IMAGE, S
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as b: IMAGE = b.read()
    S = make.symbols(NAME); start = time.time(); name = title(f, variant)
    try: text = f(**variant); return True, "%-26s ok %6.1f s  %s" % (name, time.time() - start, text or "")
    except Exception as e:
        lines = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_usb.py")]
        return False, "%-26s FAILED, lines %s: %s: %s" % (name, " ".join(map(str, lines[1:])), type(e).__name__, str(e)[:1500])


if __name__ == "__main__":
    start = time.time(); make.build(NAME, SOURCES); jobs = [(f, v) for f, v in TESTS if not sys.argv[1:] or any(w in title(f, v) for w in sys.argv[1:])]; failed = 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, *j) for j in jobs]): ok, text = r.result(); failed += not ok; print(text, flush=True)
    print("%d of %d tests failed, %.0f s" % (failed, len(jobs), time.time() - start)); sys.exit(failed > 0)
