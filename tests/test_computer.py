"""The USB unit of the chip (parts_usb.py) and the computer at the other end of the cable (computer.py) work together with a small drive and a small webcam of their own (computer_test.c): first without
a mistake, then with one mistake at a time, and every one of them has to be found.

    python tests/test_computer.py [word ...]         only the tests with one of these words in their name. VP_JOBS = number of processes, default 4"""
import concurrent.futures, os, random, re, struct, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
import make
from machine import Machine
from parts_usb import UsbUnit
from computer import Computer, Configuration, Video, Stall, Silence, Mistake, Refused, SYSTEMS, device_descriptor

NAME, TESTS = "computer_test", []
SWITCHES = {k: v for k, v in vars(UsbUnit).items() if isinstance(v, (bool, int)) and k not in ("base",)}                     # what nobody knows about the chip, see UsbUnit
OTHER = {**{k: not v for k, v in SWITCHES.items() if isinstance(v, bool)}, "buffers": 1, "room": 1}                         # the other answer to each question


def test(f): TESTS.append(f); return f


class Camera:
    """a camera with the test program. switches: attributes of UsbUnit"""
    def __init__(self, mistake="NONE", webcam=0, full=0, poll=0, protected=0, **switches):
        self.m = m = Machine(IMAGE, blocks=(UsbUnit,)); m.write(S["want"], struct.pack("<5I", MISTAKES.index(mistake), full, webcam, poll, protected)); self.unit = m.part(UsbUnit)
        for k, v in switches.items(): assert k in SWITCHES, k; setattr(self.unit, k, v)
        m.run(20)

    def plug(self, fast=True, system="windows", hasty=False): pc = self.m.computer = Computer(self.m, fast, system); pc.hasty = hasty; return pc.wait_ready()
    def drive(self, *a, **k): d = self.plug(*a, **k).drive(); d.capacity(); return d
    def seen(self, what): return self.m.r32(S["seen"] + 4 * ("resets", "configured", "commands", "pictures", "others").index(what))
    def disk(self, lba, n): return self.m.read(self.m.r32(S["disk"]) + lba * 512, n * 512)
    def show(self, d): self.m.write(self.m.r32(S["picture"]), d); self.m.w32(S["picture_bytes"], len(d))
    def fine(self): assert not self.m.problems, "%d problems\n%s" % (len(self.m.problems), "\n".join(self.m.problems[:5])); assert not self.m.over, self.m.over


def cdb(what, lba=0, n=0): return struct.pack(">BBIBHB", what, 0, lba, 0, n, 0)


def jpeg(w, h, n, seed=1):
    """not a real picture, but its beginning, its size and its end are right"""
    return b"\xFF\xD8\xFF\xC0\0\x11\x08" + struct.pack(">HH", h, w) + b"\3\1\x22\0\2\x11\1\3\x11\1" + bytes(x % 255 for x in random.Random(seed).randbytes(n - 23)) + b"\xFF\xD9"


def fails(kind, f, *a, **k):
    """the text of the error that f has to end with"""
    try: f(*a, **k)
    except kind as e: return str(e)
    raise AssertionError("no %s" % kind.__name__)


# ------------------------------------------------------------------ everything right

def drive_with(fast, full=0):
    lines = []
    for system, poll in ("windows", 0), ("linux", 0), ("macos", 0), ("windows", 1):
        c = Camera(poll=poll, full=full); m = c.m; d = c.plug(fast, system).drive(); found = d.start_like_windows(); data = random.Random(poll).randbytes(200 * 512); high = fast and not full
        assert (d.pc.fast, found.blocks, found.protected, found.name.product) == (high, 2048, False, "Test drive"), found; assert d.pc.device.vendor == 0x1209 and d.pc.strings[3] == "0123456789ABCDEF"
        assert system != "windows" or bool(d.pc.qualifier) == bool(d.pc.other_config) == (not full)
        t = m.ms; d.write(7, data); a = m.ms; assert c.disk(7, 200) == data; assert d.read(7, 200) == data; b = m.ms; c.fine(); speed = [len(data) / 1000 / x for x in (a - t, b - a)]
        if not poll:  # 19 packets of 64 bytes in 1 ms are the most that full speed can do
            assert all((4.5 if high else 1.1) < x < (5.3 if high else 1.217) for x in speed), speed; lines.append("%.2f and %.2f" % tuple(speed))
    return "MB/s writing and reading: " + ", ".join(lines)


@test
def drive_high_speed(): return drive_with(True)
@test
def drive_full_speed(): return drive_with(False)
@test
def drive_forced_to_full_speed(): return drive_with(True, full=1)


def with_other_answers(fast):
    """the page leaves some questions open: a program has to work with both answers"""
    for k in [*OTHER, "all"]:
        c = Camera(**(OTHER if k == "all" else {k: OTHER[k]})); d = c.drive(fast); data = random.Random(k).randbytes(50 * 512); d.write(1000, data); assert d.read(1000, 50) == data
        d.wrong(b"USBC" + bytes(27)); assert d.read(1000, 50) == data; c.fine()
        assert (c.seen("others") > 1) == (k in ("all", "tells_all")), (k, c.seen("others"))
    c = Camera(webcam=1, **OTHER); d = jpeg(1280, 720, 30000); c.show(d); cam = c.plug(fast).webcam(); cam.start(1280, 720); assert cam.picture() == cam.picture() == d; c.fine()


@test
def other_answers_high_speed(): with_other_answers(True)
@test
def other_answers_full_speed(): with_other_answers(False)


@test
def thirteen_cases():
    """bulk only transport 1.0, 6.7: what the computer announces and what the drive wants do not fit together"""
    ready, read, write, one, two = cdb(0), lambda n: cdb(0x28, 5, n), lambda n: cdb(0x2A, 5, n), bytes(512), bytes(1024)
    cases = [                                                                                               # command, bytes to the computer, data to the drive: status, residue, bytes that came
        (ready, 0, None, 0, 0, 0), (read(1), 0, None, 2, 0, 0), (write(1), 0, None, 2, 0, 0), (ready, 512, None, 0, 512, 0), (read(1), 1024, None, 0, 512, 512), (read(1), 512, None, 0, 0, 512),
        (read(2), 512, None, 2, 512, 0), (write(1), 512, None, 2, 512, 0), (ready, 0, one, 0, 512, 0), (read(1), 0, one, 2, 512, 0), (write(1), 0, two, 0, 512, 0), (write(1), 0, one, 0, 0, 0),
        (write(2), 0, one, 2, 512, 0)]
    for fast in True, False:
        c = Camera(); d = c.drive(fast); n = 0
        for command, length, data, status, rest, moved in cases:
            n += 1; before = d.recoveries; got = d.command(command, length, data); assert (got[0], len(got[1]), got[2]) == (status, moved, rest), (n, got[0], len(got[1]), got[2])
            assert d.recoveries == before + (status == 2), n; assert d.ready()
        status, _, rest = d.command([0xDA] + [0] * 15, 512); assert (status, rest) == (1, 512) and d.sense() == (5, 0x20, 0); assert d.command(cdb(0x28, 2047, 2), 1024)[0] == 1 and d.sense() == (5, 0x21, 0); c.fine()


@test
def wrong_command_blocks():
    good = struct.pack("<IIIBBB", 0x43425355, 1, 0, 0, 0, 6) + bytes(16)
    for fast in True, False:
        c = Camera(); d = c.drive(fast)
        for block in good[:30], good + b"\0", b"X" + good[1:], good[:13] + b"\1" + good[14:], good[:14] + b"\0" + good[15:], good[:14] + b"\x11" + good[15:], bytes(1), bytes(512 if fast else 64):
            d.wrong(block); assert d.ready(), block
        assert d.recoveries == 8; c.fine()


@test
def in_the_middle():
    """the computer loses its patience in the middle of a transfer, or somebody pulls the cable out"""
    data = random.Random(1).randbytes(64 * 512)
    for writing in True, False:
        for how in "bus", "request", "cable", "another computer":
            for after in (0, 5000, 20000) if how in ("bus", "request") else (5000,):
                c = Camera(); d = c.drive(); pc, m = d.pc, c.m; d.begin(cdb(0x2A if writing else 0x28, 9, 64), len(data), data if writing else None, after); resets = c.seen("resets")
                if how == "bus": pc.reset(); pc.wait_ready()
                elif how == "request": d.recover()
                elif how == "cable": pc.unplug(); m.run(300); pc.plug(); pc.wait_ready()
                else: m.computer = None; m.run(300); d = c.drive(False, "linux")
                assert c.seen("resets") == resets + {"bus": 1, "request": 0, "cable": 2}.get(how, 2); d.write(9, data); assert d.read(9, 64) == data; c.fine()


@test
def cable_and_sleep():
    c = Camera(); m = c.m; m.usb = 1; m.run(3000); assert c.seen("resets") == 0 and m.usb; c.fine()                                           # a charger never says anything
    c = Camera(); pc = c.plug(); d = pc.drive(); pc.suspend(); c.m.run(500); fails(Silence, d.ready); pc.resume(); assert d.ready(); c.fine()
    pc.unplug(); assert not c.m.usb; text = fails(Silence, d.ready); assert "not plugged in" in text, text; pc.plug(); assert fails(Mistake, d.ready); pc.wait_ready(); assert d.ready(); c.fine()
    c = Camera(); pc = c.m.computer = Computer(c.m); pc.unplug(); c.m.run(1000); assert c.seen("resets") == 0; pc.plug(); pc.wait_ready(); assert c.seen("configured") == 1; c.fine()
    # a camera that only looks who is there, and comes back
    c = Camera(); m = c.m; pc = m.computer = Computer(m); assert m.run(3000, until=lambda: c.unit.count); m.usb = 0; m.run(450); m.usb = 1; pc.wait_ready(); assert pc.drive().ready(); c.fine()


@test
def control_requests():
    """what the unit answers itself and what the program has to refuse"""
    for o in {}, OTHER:
        c = Camera(**o); pc = c.plug(system="linux"); d = pc.drive(); assert pc.control(0x80, 0, 0, 0, 2) == b"\1\0" and pc.control(0x80, 8, 0, 0, 1) == b"\1" and pc.control(0x81, 10, 0, 0, 1) == b"\0"
        pc.control(2, 3, 0, 0x81); assert pc.control(0x82, 0, 0, 0x81, 2) == b"\1\0"; fails(Stall, pc.bulk_in, 13, 100); pc.clear_stall(0x81); assert pc.control(0x82, 0, 0, 0x81, 2) == b"\0\0"; assert d.ready()
        for r in (0x80, 6, 0x0F00, 0, 5), (0x80, 6, 0x0304, 0x409, 255), (0x81, 6, 0x2200, 0, 64), (0xC0, 1, 0, 0, 4), (0x40, 1, 0, 0, 0), (0x40, 1, 0, 0, b"1234"), (0xA1, 0xFE, 1, 0, 1), (0x21, 0x0A, 0, 0, 0), (1, 11, 1, 0, 0):
            fails(Stall, pc.control, *r)
        assert pc.control(0x80, 6, 0x0302, 0x409, 64)[:2] == b"\x40\3" and len(pc.control(0x80, 6, 0x0302, 0x409, 63)) == 63 and len(pc.control(0x80, 6, 0x0302, 0x409, 65)) == 64; assert d.drives() == 1 and d.ready(); c.fine()


@test
def refused_writes():
    """the stall that the page describes, and why it is dangerous: a hasty computer has sent all data before it"""
    data = bytes(4096)
    for protected in 1, 2:
        for poll, hasty in (0, False), (1, False), (0, True), (1, True):
            for empties in (False, True)[:protected]:
                c = Camera(protected=protected, poll=poll, stall_empties=empties); d = c.plug(hasty=hasty).drive(); assert d.start_like_windows().protected
                for n in (8, 1, 3) if protected == 1 or not poll and not hasty else (8,):                                                 # few packets may all be in the unit before the stall comes: then it hits the next command
                    try: d.write(9, data[:n * 512]); assert False
                    except Refused as e: assert e.sense == (7, 0x27, 0)
                assert d.ready() and d.recoveries == 0; c.fine()
    c = Camera(protected=2, poll=1); d = c.plug(hasty=True).drive(); assert "stalls a correct command block" in fails(Mistake, d.write, 9, data[:512])


def webcam_with(fast, full=0):
    lines = []
    for system in SYSTEMS:
        c = Camera(webcam=1, full=full, poll=system == "linux"); m = c.m; pc = c.plug(fast, system); cam = pc.webcam(); high = fast and not full
        assert cam.sizes == [(1280, 720), (640, 360)] and cam.look() == {"brightness": (-64, 64, 1, 0, 0)}
        cam.set("brightness", -20); assert cam.get("brightness") == -20
        for w, h, n in (1280, 720, 66000), (640, 360, 9000), (1280, 720, 1012 * 9):                                                       # the last one ends with a full packet
            d = jpeg(w, h, n); c.show(d); a = cam.start(w, h); assert (a.interval, a.packet, a.setting) == (333333, 1024 if high else 512, 3 if high else 2), a
            for i in range(3 if high or n < 10000 else 1): assert cam.picture(500) == d
            if n == 66000 and high: lines.append("%.1f MB/s" % (n / 1000 / (cam.times[-1] - cam.times[-2])))
            cam.stop(); m.run(20)
        small = jpeg(640, 360, 5000); c.show(small); assert cam.start(640, 360, 15).interval == 666666; assert cam.picture(500) == small; pc.unplug()
        assert "pulled out" in fails(Silence, cam.picture); m.run(300); c.show(d); pc.plug(); pc.wait_ready(); cam = pc.webcam(); cam.start(1280, 720); assert cam.picture(500) == d
        pc.reset(); pc.wait_ready(); cam = pc.webcam(); cam.start(1280, 720); assert cam.picture(500) == d; c.fine(); assert c.seen("pictures") > 8 or not high
    return ", ".join(lines)


@test
def webcam_high_speed(): return webcam_with(True)
@test
def webcam_full_speed(): webcam_with(False); webcam_with(True, full=1)


@test
def restart():
    """the camera starts again while it is connected: for the computer it is a new device"""
    c = Camera(); m = c.m; d = c.drive(); pc = d.pc; m.boot(); assert m.over == "usb"; assert "not running" in fails(Silence, d.ready)          # nothing is in the flash chip
    c = Camera(); m = c.m; pc = c.plug(); m.run(5); unit = m.part(UsbUnit); assert unit.attached(); unit.__init__(m); m.run(5); assert not pc.on and not pc.ready; assert "nobody has connected" in fails(Silence, pc.wait_ready, 100)


# ------------------------------------------------------------------ a computer with bad nerves: anything in any order, and it gives up at any time

def any_camera(r, **o): return Camera(poll=r.random() < .3, **{k: v for k, v in OTHER.items() if r.random() < .5}, **o)
def any_computer(r): return r.random() < .7, r.choice(SYSTEMS), r.random() < .4


def exchange(c, r):
    """the cable changes to another computer"""
    c.m.computer = None; c.m.run(r.randrange(1, 400)); return c.plug(*any_computer(r))


def nervous_drive(seed):
    r = random.Random(seed); c = any_camera(r); d = c.plug(*any_computer(r)).drive(); shadow = bytearray(2048 * 512)
    for _ in range(25):
        n = r.choice((1, 2, 7, 8, 32, 33, 64, 100)); at = r.randrange(2048 - n); data = r.randbytes(n * 512); place = slice(at * 512, (at + n) * 512); what = r.randrange(13)
        if what < 3: d.write(at, data); shadow[place] = data
        elif what < 6: assert d.read(at, n) == shadow[place]
        elif what == 6: d.wrong(r.randbytes(r.choice((1, 30, 31, 32, 64))))
        elif what == 7: d.pc.suspend(); c.m.run(r.randrange(50)); d.pc.resume()
        elif what == 8: d.command([0xDA] + [0] * 9, 512); assert d.sense()[0] == 5
        elif what == 9:                                                                                                                  # control requests without an end
            for _ in range(4):
                first = r.choice(((0x80, 6, 0x200, 0, 255), (0x80, 6, 0x302, 0x409, 255), (0x80, 6, 0x3EE, 0, 18), (0xA1, 0xFE, 0, 0, 1), (0x80, 0, 0, 0, 2), (0x21, 0xFF, 0, 0, 0)))
                wait = r.choice((0, 5, 20, 60, 100, 200, 500, 1000, 3000))
                def begins(): assert d.pc.port.setup(d.pc.address, struct.pack("<BBHHH", *first)); yield wait
                d.pc.do(begins(), 100); assert len(d.pc.control(0x80, 6, 0x100, 0, 64)) == 18
                if first[0] == 0x21: d.recover()
        else:
            writing, how = r.random() < .5, r.randrange(4); d.begin(cdb(0x2A if writing else 0x28, at, n), len(data), data if writing else None, r.randrange(0, n * 512 + 1, 512)); c.m.run(r.choice((0, 0, .1, 1, 30)) * r.random())
            if how == 0: d.pc.reset(); d.pc.wait_ready()
            elif how == 1: d.recover()
            elif how == 2: d.pc.unplug(); c.m.run(r.randrange(1, 400)); d.pc.plug(); d.pc.wait_ready()
            else: d = exchange(c, r).drive()
            if writing: d.write(at, data); shadow[place] = data
        c.fine()


def nervous_webcam(seed):
    r = random.Random(seed); c = any_camera(r, webcam=1, full=r.random() < .2); m = c.m; cam = c.plug(*any_computer(r)).webcam(); d, size, running = b"", None, False
    for _ in range(20):
        what = r.randrange(12)
        if not size or what > 7 and not running: m.run(20); size = r.choice(cam.sizes); d = jpeg(*size, r.choice((600, 1012, 1012 * 3, 5000, 20000, 1012 * 30, 70000)), r.random()); c.show(d)
        if not running: cam.start(*size, r.choice((None, 15, 30))); running = True
        if what < 5: assert cam.picture() == d
        elif what == 5: v = r.randrange(-64, 65); cam.set("brightness", v); assert cam.get("brightness") == v
        elif what < 9: cam.stop(); running = False; cam.look() if what == 6 else None
        else:
            m.run(r.random() * r.choice((1, 10, 60))); running = False; size = None
            if what == 9: cam.pc.reset(); cam.pc.wait_ready(); cam = cam.pc.webcam()
            elif what == 10: cam.pc.unplug(); m.run(r.randrange(1, 400)); cam.pc.plug(); cam.pc.wait_ready(); cam = cam.pc.webcam()
            else: cam = exchange(c, r).webcam()
        c.fine()


# ------------------------------------------------------------------ descriptors: every single wrong byte

@test
def damaged_descriptors():
    """changes one byte after the other. What is not found has to be a value that may be anything"""
    out = []
    for cam in 0, 1:
        for full in 0, 1:
            c = Camera(webcam=cam, full=full); pc = c.plug(); fast = not full; device, config, n = pc.device, pc.config, 0; free = {}
            for i in range(len(config.raw)):
                for v in {config.raw[i] ^ 1, config.raw[i] ^ 0x80, config.raw[i] + 1 & 255, 0, 255} - {config.raw[i]}:
                    d = bytearray(config.raw); d[i] = v; n += 1
                    try:
                        x = Configuration(bytes(d), fast); x.check(device, pc.strings, fast)
                        if cam: Video(x, pc.strings)
                        free.setdefault(i, []).append(v)
                    except Mistake: pass
            for i, l in free.items():                                                                                                    # which field is it?
                at = 0
                while at + config.raw[at] <= i: at += config.raw[at]
                k, o = config.raw[at + 1], i - at
                assert o in HARMLESS.get((k, config.raw[at + 2] if k == 0x24 else 0), ()), "%s: byte %d (byte %d of a descriptor of type %02X) may be %s and nobody complains" % ("webcam" if cam else "drive", i, o, k, l)
            out.append("%d of %d" % (n - sum(map(len, free.values())), n))
    raw = device.raw
    for i in range(18):
        for v in 0, 255, raw[i] ^ 1:
            d = bytearray(raw); d[i] = v
            if v != raw[i]:
                try: device_descriptor(bytes(d), True); assert i in (4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16), i
                except Mistake: pass
    return "found: " + ", ".join(out)


# (type, subtype): the bytes whose value no rule fixes: versions, attributes, clock, focal lengths, controls, bit rates, one free endpoint number instead of another
HARMLESS = {(2, 0): (5, 6, 8), (4, 0): (5, 6, 7, 8), (5, 0): (2, 4, 5, 6), (11, 0): (7,), (0x24, 1): (7, 8, 9, 10, 11, 13), (0x24, 2): range(6, 14), (0x24, 3): (6, 8), (0x24, 4): (6,), (0x24, 5): (5, 6, 8, 9, 10), (0x24, 6): range(5, 11),
            (0x24, 7): (*range(4, 21), 30, 31, 32, 33)}


# ------------------------------------------------------------------ mistakes in the program

# name in computer_test.c: (what has to be found, how the camera is started)
FOUND = {
    # switching on
    "TOO_EARLY": "connected .* ms after the cable was put in, not 100", "TRANSCEIVER_OFF": "written while the transceiver is off", "BIT_15": "connected with 0xD0000008 bit 15 = 1",
    "NO_RESET": "written before the reset of the unit", "NO_RESET_WAIT": "written while the unit is still being reset", "STEP_LEFT_OUT": r"step 9 is missing: \+0x358",
    "NO_STALL_VALUE": "step 9 is missing: STALL = 0x3700", "FLAGS_LAST": "step 11 in the wrong place: FLAG_A", "NO_A2": "step 11 is missing: ON_A = 0x70005",
    "NO_TUNING": "six values of the transceiver have not been written", "TUNE_IN_A_HURRY": "the next value comes before TUNE bit 0 is 0", "MODE_LATER": "MODE written while connected",
    "UNKNOWN_REGISTER": r"\+0x204 written, which nobody ever does", "NO_DISCONNECT_TIME": "connected again after 6. ms: only for 400 ms",
    # endpoint 0
    "SETUP_ONCE": "the setup packet has not been read yet", "WRONG_COUNT0": "COUNT0 = 19, but 18 bytes have been written", "NO_MASK0": "DATA0 used without writing the mask",
    "WRONG_MASK0": "COUNT0 = 18, but 20 bytes have been written", "MORE_THAN_WANTED": "32 bytes, but only 9 are wanted",
    "NO_PIECES": ("more than 64 bytes written into DATA0", dict(webcam=1)), "NO_EMPTY_PACKET": "needs an empty packet at the end",
    "STATUS_FOR_THE_UNIT": "Send one packet for endpoint 0, but no request waits for an answer. The last one, 00 09 .* is answered by the unit itself",
    "STALL_FOR_THE_UNIT": ("a stall for endpoint 0, but no request waits .* by the unit itself", dict(tells_all=True)), "ENABLE_FIRST": "Send one packet: ON_A changed",
    "FLAG_STAYS": "Send one packet, step 5 is missing: FLAG_A = 0x10", "BIT_8_STAYS": "Send one packet, step 5 is missing: EP0 bit 8 = 0",
    "NO_STATUS": "last request: GET_DESCRIPTOR device, 64 bytes, the computer waits for the status",
    "NO_ANSWER": "last request: GET_DESCRIPTOR string 238, 18 bytes, the computer waits for the data",
    # bus reset, bulk transfers
    "NO_CLEAN_UP": "After a bus reset, step 1 is missing", "ARMED_TOO_EARLY": "started before the computer has chosen the configuration",
    "NO_PREPARE": "Receive one packet, step 1 is missing", "PREPARE_AT_ONCE": r"Receive one packet, step 1 is missing: BULK \|= 0x1", "NO_ABORT": "Receive with DMA, step 2 is missing",
    "WRONG_DMA_LENGTH": "412 bytes are no multiple of 512", "ODD_ADDRESS": "is no multiple of 4", "NOT_ALIGNED": "is not aligned to 16",
    "OLD_LENGTH": "Receive with DMA: 16448 bytes are no multiple", "BULK_BEFORE_DMA": "Receive with DMA, step 6 in the wrong place",
    "NO_FORGET": "which a unit has written, without forgetting the cache", "NO_FLUSH": "the write buffer was not emptied", "FLAG_B_STAYS": "Receive with DMA, step 8 is missing: FLAG_B",
    "BUFFER_NOT_FREED": r"Receive one packet, step 10 is missing: BULK \|= 0x8", "WRONG_BUFFER": "the length is in the other pair",
    "NO_LENGTH": "the length of the received packet has not been read", "NO_MASK1": "DATA1 used without writing the mask", "READS_TOO_MUCH": "DATA1 read, but there are no data any more",
    "BIG_PACKET": ("more than 64 bytes written into DATA1, a packet holds no more in full speed", dict(fast=False)), "CHANGED_TOO_EARLY": "the data were changed while they were being sent",
    "STALL_TAKEN_BACK": "takes a stall back", "SHORT_TRANSFER": "has said NAK for 300 ms .Receive with DMA: 12288 bytes are missing",
    "NO_ABORT_AFTER_RESET": "the transfer before was stopped in the middle and the DMA not emptied", "OPEN_INTERRUPT": "ON_A is changed by the interrupt .* and also by a thread",
    # descriptors
    "WRONG_PACKET_SIZE": "a bulk endpoint has to have packets of", "WRONG_TOTAL": "the configuration says that it has 31 bytes, 32 came",
    "WRONG_ENDPOINT": "endpoint 84 at address . does not answer at all", "NO_QUALIFIER": "has to answer the request for the device qualifier", "RUBBISH_STRING": "string EE does not exist",
    "SHORT_SERIAL": "a drive needs a serial number of at least 12", "LANGUAGE": "does not offer English",
    # drive
    "WRONG_TAG": "the status has the tag", "WRONG_SIGNATURE": "the status begins with 43425355", "WRONG_REST": "the residue has to be 0, not 1",
    "SHORT_STATUS": "the status has to have 13 bytes, 12 came", "NO_STALL_AT_THE_END": "the status comes while the computer still waits for data",
    "NO_PHASE_ERROR": "the command moves 1024 bytes, only 512 are announced. That is a phase error", "TAKES_WRONG_COMMANDS": "after a wrong command block of 31 bytes the drive sends",
    "SENSE_LENGTH": "REQUEST SENSE: 18 bytes",
    # webcam
    "NO_END_MARK": "Sending a picture, step 5 is missing", "WRONG_HEADER": "VHEAD = 2, but the header has 12 bytes",
    "WRONG_VIDEO_TOTAL": "wTotalLength is 90, but the class descriptors have 89 bytes", "WRONG_TERMINAL": "bTerminalLink is 2, but that is no output terminal",
    "WRONG_DEFAULT_SIZE": "size 3 cannot be the default", "HALF_PICTURE": "a picture of 4500 bytes has no end", "PROBE_TOO_SHORT": "26 bytes have to come, not 22",
}


def everything_once(mistake, fast=True, **o):
    """uses the camera in all ways one after the other, whatever goes wrong meanwhile. Returns everything that has been found"""
    webcam = o.pop("webcam", mistake in ("NO_END_MARK", "WRONG_HEADER", "WRONG_VIDEO_TOTAL", "WRONG_TERMINAL", "WRONG_DEFAULT_SIZE", "HALF_PICTURE", "PROBE_TOO_SHORT")); c = Camera(mistake, webcam=int(webcam), **o); found = []

    def go(f, *a, **k):
        try: return f(*a, **k)
        except (Stall, Silence, Mistake, Refused) as e: found.append("%s: %s" % (type(e).__name__, e))
    go(c.plug, fast); pc = c.m.computer
    if pc.ready and webcam:
        c.show(jpeg(1280, 720, 9000)); cam = go(pc.webcam)
        if cam: go(cam.look); go(cam.start, 1280, 720); go(cam.picture, 300); go(cam.picture, 300); go(cam.stop)
    elif pc.ready:
        d = go(pc.drive); d.limit = 300; go(d.start_like_windows); go(pc.wait_ready); data = random.Random(3).randbytes(40 * 512); go(d.write, 5, data)
        for _ in 1, 2: go(d.read, 5, 40)
        go(d.command, cdb(0x28, 5, 1), 1024); go(d.command, cdb(0x28, 5, 2), 512); go(d.wrong, b"USBC" + bytes(27)); go(d.begin, cdb(0x2A, 5, 40), data=data, after=5000); go(d.recover); go(d.inquiry)
    return c.m.problems + found


@test
def no_mistake(): assert [*FOUND] == MISTAKES[1:], set(FOUND) ^ set(MISTAKES[1:]); l = [everything_once("NONE", webcam=w, fast=f) for w in (0, 1) for f in (True, False)]; assert l == [[]] * 4, l


def mistake(name):
    want, o = FOUND[name] if isinstance(FOUND[name], tuple) else (FOUND[name], {}); found = everything_once(name, **o)
    assert any(re.search(want, x) for x in found), "%s is not found, only\n%s" % (want, "\n".join(found[:5]))


# ------------------------------------------------------------------ start

def one(f, *a):
    """one test in a process of its own. Returns whether it has passed, and a line about it"""
    global IMAGE, S, MISTAKES
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as b: IMAGE = b.read()
    with open(os.path.join(HERE, NAME + ".c"), encoding="utf-8") as b: MISTAKES = re.findall(r"\w+", re.sub(r"/\*.*?\*/", "", re.search(r"enum mistake \{(.*?)\};", b.read(), re.S)[1], flags=re.S))
    S = make.symbols(NAME); start = time.time(); name = " ".join([f.__name__, *a])
    try: text = f(*a); return True, "%-28s ok %6.1f s  %s" % (name, time.time() - start, text or "")
    except Exception as e:
        lines = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_computer.py")]
        return False, "%-28s FAILED, line %s: %s: %s" % (name, " ".join(map(str, lines[1:])), type(e).__name__, str(e)[:1500])


if __name__ == "__main__":
    start = time.time(); make.build(NAME, ["tests/computer_test.c"]); failed = found = 0
    jobs = [*((f,) for f in TESTS), *((f, seed) for f in (nervous_drive, nervous_webcam) for seed in "1234"), *((mistake, name) for name in FOUND)]
    jobs = [j for j in jobs if not sys.argv[1:] or any(w in " ".join([j[0].__name__, *j[1:]]) for w in sys.argv[1:])]
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, *j) for j in jobs]):
            ok, text = r.result(); failed += not ok; quiet = ok and text.startswith("mistake "); found += quiet
            if not quiet: print(text, flush=True)
    print("%d of %d tests failed, %d mistakes found, %.0f s" % (failed, len(jobs), found, time.time() - start)); sys.exit(failed > 0)
