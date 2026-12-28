"""The rescue mode and the loader (src/drivers/rescue.c) in the model of the camera.

    python tests/test_rescue.py [word ...]          only the checks with one of these words in their name
    python tests/test_rescue.py --camera            not the model but a real camera that is in the USB rescue mode: the same programs one after the other, through tools/ram.py

This project contains nothing of the boot ROM. At the addresses that the loader calls lies a stand-in of our own. It looks whether everything is as docs/hardware/boot-rom.md
wants it, spoils everything that the real one may use, and plays the PC: it writes programs into the RAM and starts them. The programs are rescue_test.c with different jobs."""
import concurrent.futures, contextlib, functools, io, os, random, re, struct, sys, time, traceback, types
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]
import make, ram, rescue
from machine import Machine
from parts import Block, Cache, Card, Dma, Interrupts, Pins, System, Timers, CLOCK
from parts_camera import CameraScaler, Processor, NOWHERE
from parts_picture import Jpeg0, Jpeg1, Scaler
from parts_sound import Microphone, Speaker
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import *

NAME, SOURCES = "rescue_test", ["src/drivers/*", "tests/rescue_test.c"]
NOISE, RESCUE, RESTART, CRASH = 1, 2, 4, 8                                                      # jobs, like in rescue_test.c
LOADER, JOB, MAILBOX, SURVIVOR, NOTE = 0x7E0000, 0x7E8000, 0x7EF000, 0x7FF000, 0x7FFFFC
MAGIC, GO = 0x56504B31, 0x4C4C4143
AT_RESET, FROM_US = 0xF840001E, "a restart (83)"                                                # power.c: why a program has been started, and what one from the loader says about it
ROM, VARIABLES, USED, STACK = 0xF0000000, 0xF8000000, 0xE8 + 0x91C, 0xF8000F70
START = (0xF00024C0, 0, 0), (0xF0003646, 0x11, 1)                                               # functions of the ROM and what they get: these two once ...
LOOP = (0xF00030BC, 0, 0), (0xF0000E10, 0, 0), (0xF000085A, 0, 0)                               # ... and these again and again
UNDEFINED = struct.pack("<I", 0xE7F000F0) * (LOADER // 4)                                       # a RAM full of instructions that do not exist
SPOILED = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R12]
symbol = functools.cache(lambda name: make.symbols(NAME)[name])
MUCH = sum(i * 7 & 255 for i in range(0, 20000, 16))                                            # result of much_stack(7)
NOISY, CARD = ["camera 0", "speaker 0", "microphone 0", "sound comes"], {"card 0", "card -4"}    # the log of a program that has everything running; -4: there is no card in the slot

# What a program may have left behind, and what the loader has to make of it. All other bits belong to somebody else and stay. Where it is written: system.md, sound.md, scaler.md, jpeg.md, camera.md, usb.md
ALL = 0xFFFFFFFF
LEFT = {0xD0000010: (0x17, 0x7FFF), 0xD0000014: (0xC080, 0xEFFF), 0xD00000E0: (0x200, 0x193E),                                      # clock gates
        0xD0100038: (0, 1), 0xD0100030: (0x0F0F0F0F, ALL), 0xD0100034: (2, 0xF), 0xD0100054: (0xF0F0F0F0, ALL),                     # interrupts
        0xC00E0000: (0x100D, 0x104D), 0xD0000070: (0x41E, 0x1E),                                                                    # speaker, microphone
        0xD0300000: (0x498D, 0x200), 0xD0300040: (0x454D, 0x200), 0xD0300080: (0x109, 0x200), 0xD03000C0: (0x498D, 0x200),          # DMA, see copies()
        0xD1300000: (0x60441, 0), 0xD1400000: (0x461, 0), 0xD07023C0: (0x50A1, 0), 0xD04023C0: (0x4003022, 0),                      # scalers, JPEG
        0xD0500240: (0x1000000, 0), 0xD0500244: (0x4800, 0),                                                                        # image sensor
        0xC0000114: (0x205, 0x204), 0xC0000044: (0xF7F, 0xF8F), 0xC0000048: (0x20F, 0x2FF), 0xC000004C: (0x10F, 0x1FF),             # debug port, port C
        0xD1100080: (0xFFFF, 0xFFFF)}                                                                                               # USB
OWN = {0xD0000028, 0xD000002C, 0xD0000088, 0xD000008C, 0xFF000000, 0xFF000010, *range(0xC0020000, 0xC0020100, 4)}                    # watchdog, cache, timers: other checks look at them


@functools.cache
def file(name):
    with open(os.path.join(ROOT, "build", name + ".bin"), "rb") as f: return f.read()


class Failed(Exception): pass
def check(ok, what="wrong"):
    if not ok: raise Failed(what() if callable(what) else what)


# ---------------------------------------------------------------- parts of the camera that this test looks at more closely

class Usb(Block):
    base, off = 0xD1100000, None                                                                # off: since when it is off the bus
    def write(self, o, v):
        if o == 0x80 and bool(v >> 31) != (self.off is not None): self.off = self.m.cycles if v >> 31 else None
        super().write(o, v)


class Clock(Timers):
    """Whoever waits for timer 1 looks at it only every 10 us, that saves the model a lot of work. With 6 MHz everything takes 24 times as long"""
    slower = 1
    def step(self, n): return super().step(n) * self.slower
    def tick(self): s = self.m.part(System).r; self.slower = 24 if s[0x5C] & 63 == 2 and s[0x1C] == 0x8000 else 1; super().tick()

    def read(self, o):
        if o == 0x30: self.m.cycles += CLOCK // 100000
        return super().read(o)


class Watchdog(System):
    """bites after 50 ms, nobody knows whether the real one waits any longer. A program that feeds it with masked interrupts has work to do"""
    TIMES, WORK = {3: 0.2, 5: 0.05}, 1 << 60
    def write(self, o, v):
        if o == 0x2C and self.end and self.m.cycles > self.end: self.m.problem("the watchdog has not been fed for more than 50 ms")
        super().write(o, v)


class Order(Cache):
    """switching off: first the write buffer, and no commands to a cache that is off"""
    last = 0
    def write(self, o, v):
        if o == 0x10 and not self.on(): self.m.problem("cache: a command although it is off")
        if o == 0 and self.on() and self.last != 0x10: self.m.problem("cache: switched off with a full write buffer")
        self.last = o; super().write(o, v)


class Quick(CameraScaler):
    """the pictures of the camera arrive as always, but nobody paints them"""
    def first(self, p, n, at): self.m.write(at & 0x7FFFFF, bytes([n & 255]) * 153600) if at != NOWHERE else None; return True
    def second(self, p, n, strip, at): self.m.write((at & 0x7FFFFF) + strip, bytes([n & 255]) * 1024) if at != NOWHERE else None


class Rom:
    CODE = struct.pack("<8H", 0xB5F0, 0x46C0, 0x2B00, 0xD100, 0xBDF0, 0x4710, 0x46C0, 0x46C0)   # push {r4-r7, lr} ; nop: called() ; cmp r3, #0 ; bne 1f ; pop {r4-r7, pc} ; 1: bx r2

    def __init__(self, m):
        self.m, self.u, self.random = m, m.u, random.Random(1); self.variables = self.random.randbytes(0xE8)
        self.place = None                                                                       # number of calls since the loader has started; None = a program is running
        self.starts = self.waited = 0; self.takes = CLOCK // 10000; self.target = None; self.left = b""
        self.u.mem_map(ROM, 0x8000); m.write(ROM + 0x4910, self.variables)
        for at, *_ in START + LOOP: m.write(at, self.CODE); self.u.hook_add(UC_HOOK_CODE, self.called, None, at + 2, at + 2)
        self.u.hook_add(UC_HOOK_CODE, self.entered, None, LOADER, LOADER)

    def entered(self, *_):
        """the first instruction of the loader: from now on everything below belongs to the PC, which may overwrite all of it"""
        self.clean = bool(self.u.reg_read(UC_ARM_REG_CPSR) & 0x80) and not self.m.part(Cache).on()
        self.m.part(Speaker).empty = None; self.m.problems[:] = [p for p in self.m.problems if "microphone: words are lost" not in p]              # after a crash nobody serves these two for a while, that is no mistake
        self.m.part(System).WORK = Watchdog.WORK; self.m.write(0, UNDEFINED); self.starts += 1; self.place = 0; self.target = None; self.left = b""

    def called(self, u, at, *_):
        m, a, b, sp = self.m, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_SP); call = START[self.place] if self.place < 2 else LOOP[(self.place - 2) % 3]
        if (at - 2, a, b) != call: m.problem("ROM: %X(%X, %X) called instead of %X(%X, %X)" % (at - 2, a, b, *call))
        if u.reg_read(UC_ARM_REG_CPSR) & 0xFF != 0xF3: m.problem("ROM: cpsr %X" % u.reg_read(UC_ARM_REG_CPSR))
        if not u.reg_read(UC_ARM_REG_LR) & 1: m.problem("ROM: pop {pc} would come back to ARM code in Thumb state")
        if sp + 20 != STACK: m.problem("ROM: stack at %X" % (sp + 20))
        for what in self.loud(): m.problem("ROM: " + what)
        if self.place == 0: self.waited = m.cycles - m.part(Usb).off if m.part(Usb).off is not None else 0
        if self.place == 0 and self.waited < 400 * CLOCK // 1000: m.problem("ROM: off the bus for only %.1f ms" % (self.waited * 1000 / CLOCK))
        if m.read(VARIABLES, USED) != (self.left or self.variables + bytes(0x91C)): m.problem("ROM: wrong variables")
        if self.place == 1: m.part(Usb).write(0x80, m.part(Usb).r.get(0x80, 0) & 0x7FFFFFFF)
        self.place += 1; self.left = self.random.randbytes(USED); m.write(VARIABLES, self.left + self.random.randbytes(sp - VARIABLES - USED))
        for r in SPOILED: u.reg_write(r, self.random.getrandbits(32))
        m.cycles += self.takes; go = self.target is not None and self.place > 2 and self.place % 3 == 2; u.reg_write(UC_ARM_REG_R3, go)
        if go: u.reg_write(UC_ARM_REG_R2, self.target); self.place = self.target = None         # the command "jump"

    def loud(self):
        """what the program before has left switched on"""
        m = self.m; s, i, t, pins, c = m.part(System).r, m.part(Interrupts).r, m.part(Timers), m.part(Pins), m.part(CameraScaler); out = []
        if m.part(Cache).r.get(0, 0): out.append("the cache is on")
        if (i[0x38], i[0x30], i[0x54]) != (1, 0xFFFFFFFF, 0xFFFFFFFF): out.append("interrupts are not masked")
        if not s[0x28] & 0x8000: out.append("the watchdog is off")
        if s[8] & 0x8100: out.append("the transceiver is off")
        out += ["timer %d is running" % n for n in range(8) if t.t[n] and (n != 1 or t.r[n * 32] & 0x4000)]
        out += ["DMA channel %d is running" % n for n in m.part(Dma).jobs]
        if c.r.get(0, 0) & 1 or s[8] & 0x10: out.append("the camera is running")
        if m.part(Scaler).steps or m.part(Jpeg0).steps or m.part(Jpeg1).steps: out.append("a picture unit is working")
        if not m.part(Speaker).r[0] & 0x40 or m.part(Speaker).period(): out.append("the speaker is not mute")
        if m.part(Microphone).period(): out.append("the microphone is on")
        if [pins.output(n) for n in (0x24, 0x25, 0x26, 0x27)] != [0, 0, 0, 1]: out.append("sensor, light, lamp or LED")
        return out


class Camera(Machine):
    def __init__(self, usb=1, keys=(), seed=1):
        self.found = {}; super().__init__(blocks=(Usb, Clock, Watchdog, Order, Quick)); self.usb = usb; self.keys = set(keys); self.card = Card(bytearray(4 << 20))
        self.parts = {a: p for a, p in self.parts.items() if type(p) is not Block}              # the others only cost time
        self.write(0, random.Random(seed).randbytes(8 << 20)); self.rom = Rom(self)

    def part(self, cls):
        if cls not in self.found: self.found[cls] = super().part(cls)
        return self.found[cls]

    @property
    def pc(self): return self.at | self.u.reg_read(UC_ARM_REG_CPSR) >> 5 & 1                    # bit 0 tells the emulator that it goes on in Thumb code
    @pc.setter
    def pc(self, v): self.at = v

    def _write(self, u, o, size, v, p):
        if self.rom.place == 0 and p.base not in (0xD0000000, 0xFF000000) and any(self.part(System).r[a & 255] != LEFT[a][1] for a in (0xD0000010, 0xD0000014, 0xD00000E0)):
            self.problem("%X written before all units have a clock" % (p.base + o))              # that can stop the whole chip
        super()._write(u, o, size, v, p)

    def _patience(self): return super()._patience() if self.rom.place is None else 500 if self.rom.takes < CLOCK // 1000 else 50              # there the time runs much faster than the instructions

    # --- programs ----------------------------------------------------------------------------
    def begin(self, job, name=NAME, at=0):
        """starts a program as if it came from the flash chip"""
        self.write(at, file(name)); self.w32(JOB, job); self._start(at)

    def reset(self):
        """the watchdog has bitten: all units begin again, the RAM keeps its content"""
        self.over = self.rom.place = None
        for p in self.parts.values(): p.__init__(self)

    def send(self, job, size=1 << 20):
        """the PC writes a program and starts it; behind it lies anything"""
        check(self.read(LOADER, len(file("loader"))) == file("loader"), "the loader has changed")
        self.write(0, file(NAME) + random.Random(job).randbytes(size - len(file(NAME)))); self.w32(JOB, job); self.rom.target = 0
        self.until(lambda: self.rom.place is None, 100, "the PC cannot start its program")

    def until(self, done, ms, what): check(self.run(ms, done), lambda: "%s: %s, %.1f ms, %s, log: %s" % (what, self.over, self.ms, self.problems[:4], self.log_lines()[-3:]))

    def rescue(self, ms, starts):
        """waits until the loader has started so many times and USB is on, then looks whether it is really quiet"""
        self.until(lambda: self.rom.starts == starts and (self.rom.place or 0) > 1, ms, "no rescue mode"); a = self.read(0, LOADER); self.run(200)
        b = self.read(0, LOADER); check(a == b, lambda: "somebody writes into the RAM at %X" % next(i for i in range(LOADER) if a[i] != b[i])); self.fine()
        check(self.read(AT_RESET, 1) == b"\x83", "the next program would think that the boot ROM has started it")

    def fine(self): check(not self.problems and not self.over, lambda: "%s %s" % (self.over, self.problems[:5]))

    # --- what the PC can see -----------------------------------------------------------------
    def survivor(self): return struct.unpack("<3I256sI3072sI", self.read(SURVIVOR, 3348))
    def log_lines(self): s = self.survivor(); at = s[4] % 3072; return (s[5][at:] + s[5][:at]).replace(b"\0", b"").decode("latin-1").splitlines()
    def registers(self): return {a + o: v for a, p in self.parts.items() for o, v in p.r.items()}
    def mailbox(self): return struct.unpack("<9I", self.read(MAILBOX, 36))
    def led(self): return self.part(Pins).output(0x27)

    def call(self, function, *a, ms=100):
        """has a function called through the mailbox: (result, number of finished calls)"""
        self.write(MAILBOX + 4, struct.pack("<5I", function, *a, *[0] * (4 - len(a)))); self.w32(MAILBOX, GO); done = self.mailbox()[7]
        self.until(lambda: self.mailbox()[7] != done, ms, "the function has not been called"); return self.mailbox()[6]


class Drive:
    """what the PC sees of all this on USB: the commands of docs/hardware/boot-rom.md"""
    def __init__(self, m): self.m = m
    def close(self): pass

    def send(self, c, direction, data=b"", n=0):
        m, (number, at), size = self.m, struct.unpack_from(">HI", c), (c[7] << 8 | c[8]) * 512; m.run(1)
        if (m.rom.place or 0) < 2: raise OSError("nobody answers")
        if c[14:] != b"GP" or number in (0xFF28, 0xFF2A) and (at % 512 or size != (n or len(data))): raise OSError("the camera refuses the command")
        if number == 0xF0F0: return struct.pack(">H", sum(c[2:9]) ^ 0x4750)
        if number == 0xFF28: return m.read(at, size)
        if number == 0xFF2A: m.write(at, data)
        if number == 0xFD28: return struct.pack(">I", m.r32(at) if at < 8 << 20 else 0)
        if number == 0xFD2A: m.w32(at, *struct.unpack(">I", data))
        if number == 0xFFFF: n = m.rom.starts; m.rom.target = at; m.until(lambda: m.rom.place is None or m.rom.starts > n, 100, "the PC cannot start its program")             # or a loader
        return b""


def ended(lines, job, *more):
    """does the log say that the last program has done its job?"""
    l = [x.split(" ", 1)[-1] for x in lines]; first = max((i for i, x in enumerate(l) if re.fullmatch(r"job \d+", x)), default=0)
    return l[first:first + 1] == ["job %d" % job] and all(x in l[first:] for x in ["job %d ends" % job, *more, *(NOISY if job & NOISE else [])]) and (not job & NOISE or bool(CARD & set(l[first:])))


def started(lines):
    """what the last program says about its start"""
    return next((x.split(" started by ")[1] for x in reversed(lines) if " started by " in x), None)


def over_usb(jobs):
    """program after program through tools/ram.py, then functions through the mailbox. The first program has to be RESCUE: it brings its loader itself, so it does not matter which one is running before"""
    words = lambda c: struct.unpack("<9I", c.read(MAILBOX, 36)); starts = None; ours = file("loader")
    for job in jobs:
        c = rescue.find(60); c.write(JOB, struct.pack("<I", job)); print("\n---- job %d" % job, flush=True); out = io.StringIO()
        if starts is None: c.write(SURVIVOR, struct.pack("<I", MAGIC).ljust(3344, b"\0") + struct.pack("<I", LOADER))                    # otherwise the tool writes its loader over the one that is running
        c.drive.close()
        with contextlib.redirect_stdout(out): ram.run(os.path.join(ROOT, "build", NAME + ".bin"), 60)
        print(out.getvalue(), flush=True); lines = out.getvalue().splitlines(); c = rescue.find(10); now = words(c)[8]
        check(c.read(LOADER, len(ours)) == ours, "this is not our loader"); check(ended([l for l in lines if re.match(r"\d+\.\d+ ", l)], job), "the program has not done its job")
        check(("STOPPED: main: as planned" in lines) == bool(job & CRASH), "crash"); check(starts in (None, now - 1), "the loader has not started exactly once")
        check(starts is None or started(lines) == FROM_US, "started by %s" % started(lines)); starts = now; c.drive.close()
    c = rescue.find(10); c.write(0, file(NAME))

    def call(function, *a):
        b = c.read(MAILBOX, 512); done = words(c)[7]; b = struct.pack("<6I", 0, function, *a, *[0] * (4 - len(a))) + b[24:]; c.write(MAILBOX, b); c.write(MAILBOX, struct.pack("<I", GO) + b[4:])
        for _ in range(100):
            if words(c)[7] != done: return words(c)[6]
        raise Failed("the function has not been called")
    r = call(symbol("sum"), 10, 200, 3000, 40000), call(symbol("thumb_sum") | 1, 10, 200, 3000, 40000), call(symbol("much_stack"), 7); c.drive.close()
    check(r == (169410, 209410, MUCH), r); return "%d programs and 3 functions" % len(jobs)


# ---------------------------------------------------------------- the checks

def programs():
    """from a busy program into the rescue mode, then program after program over USB, each of 1 MB"""
    m = Camera(); m.begin(NOISE | RESCUE); m.rescue(5000, 1); s = m.survivor(); check((s[0], s[6]) == (MAGIC, LOADER), "nobody would come back"); starts = m.mailbox()[8]; check(m.rom.clean, "interrupts or cache on")
    check(ended(m.log_lines(), 3, "card 0"), m.log_lines)
    for n, job in enumerate((RESTART, NOISE | RESTART, NOISE | RESCUE, CRASH, NOISE | CRASH, RESCUE, RESTART)):
        m.send(job)
        if job & CRASH: m.until(lambda: m.survivor()[3][0] and "as planned" in m.log_lines()[-1], 3000, "no crash"); m.part(System).WORK = 0            # 10 seconds for the text
        m.rescue(13000, n + 2); check(m.mailbox()[8] == starts + n + 1, "wrong number of starts"); check(m.rom.clean, "interrupts or cache on")                  # as kernel.h promises
        check(ended(m.log_lines(), job, *["card 0"] * (job & NOISE)), m.log_lines); s = m.survivor(); check((s[0], s[6]) == (MAGIC, LOADER), "nobody would come back"); check(started(m.log_lines()) == FROM_US, m.log_lines)
    check(m.survivor()[2] == 2, "crashes"); return "%d programs, off the bus for %.1f ms, log and loader still there" % (n + 1, m.rom.waited * 1000 / CLOCK)


def alone():
    """build/loader.bin, started by the PC on a camera without a firmware: nothing has been set up, and the RAM contains anything"""
    m = Camera(); m.part(System).r.update({0x10: 0x1234, 0x14: 0x10, 0xE0: 0}); m.begin(0, "loader", LOADER); before = m.mailbox()[8]; m.rescue(1000, 1); s = m.survivor()
    check((s[0], s[6]) == (MAGIC, LOADER) and not any(s[1:3]) and not any(s[3]) and not s[4] and not any(s[5]), "SURVIVOR is not clean"); check(m.mailbox()[8] == before + 1 & 0xFFFFFFFF)
    g = m.part(System).r; check((g[0x10], g[0x14], g[0xE0]) == (0x7FFF, 0xEFFF, 0x193E), "units without a clock"); m.send(RESTART, LOADER); m.rescue(1000, 2); return "%d bytes, a program may be as large as %d" % (len(file("loader")), LOADER)


def left_over():
    """the watchdog restarts the camera, but the loader and its address are still in the RAM. The next program comes from the flash chip and must not end in the rescue mode"""
    for job in RESTART, CRASH:
        m = Camera(); m.begin(RESCUE); m.rescue(1000, 1); m.reset(); check(m.survivor()[6] == LOADER); m.begin(job); m.until(lambda: m.survivor()[3][0] or not job & CRASH, 1000, "no crash")
        m.part(System).WORK = 0; m.until(lambda: m.over or m.rom.starts > 1, 13000, "goes on"); check((m.over, m.rom.starts, m.survivor()[6]) == ("watchdog", 1, 0), "back to the old loader"); check(started(m.log_lines()) == "a restart (24)", m.log_lines)
    return "the boot ROM gets the camera, not the old loader"


def copies():
    """DMA when the loader begins: a copy has to come to its end, for ever nobody waits, and a transfer with a unit is broken off at once"""
    copy, fill, slow, out, into = 0x22109, 0x22189, 0x2109, (0x554D, 0x100000, 0xC00E0004), (0x698D, 0xC0200014, 0x200000)                                    # slow: one word at once
    for jobs, wanted in (({}, 0), ({2: out, 3: into}, 0), ({1: (copy, 103)}, 103), ({0: (fill, 95), 1: (slow, 20), 2: out, 3: (copy, 60)}, 95), ({0: into, 3: (copy, 199)}, 199), ({1: (copy, 9999), 2: (copy, 9999)}, 200)):
        m = Camera(); m.write(LOADER, file("loader")); m._start(LOADER); d = m.part(Dma); start, ends = m.cycles, {}
        for n, (control, *more) in jobs.items():
            source, target = more if control & 0xC00 else (n << 20, 0x500000 + (n << 19))
            for o, v in ((4, source), (8, target), (12, 0x100), (0, control)): d.write(n * 64 + o, v)
            if not control & 0xC00: ends[n] = d.jobs[n].end = start + more[0] * CLOCK // 1000
        m.until(lambda: m.part(Usb).off is not None, 300, "waits for ever"); took = (m.part(Usb).off - start) * 1000 / CLOCK; check(wanted <= took < wanted + 1, "%s: goes on after %.1f ms" % (jobs, took)); check(not d.jobs, "DMA is running")
        early = [n for n in ends if not d.flags >> n & 1]; broken = [p for p in m.problems if "broken off" in p]; check(len(early) == len(broken) == (len(ends) if wanted == 200 else 0), "%s: broken off: %s %s" % (jobs, early, broken))
        m.problems[:] = [p for p in m.problems if p not in broken]; m.rescue(1000, 1)
    return "waits up to 200 ms for copies, not for units"


def states():
    """whatever the processor is doing when the loader begins, and everything is on that can be on"""
    for n, (mode, cache) in enumerate(((0xD3, 0), (0x13, 3), (0x1F, 3), (0x92, 3), (0xD7, 3), (0xDB, 0))):
        m = Camera(seed=mode); m.write(LOADER, file("loader")); m._start(LOADER); m.u.reg_write(UC_ARM_REG_CPSR, mode); m.u.reg_write(UC_ARM_REG_SP, 0xDEAD0000); m.write(SURVIVOR, struct.pack("<3I", MAGIC, 5, 6))
        m._take_irq = lambda: None; clock = n % 2; colour = {0xD0000008: (0x8319 if clock else 0x8309, 0x200), 0xD0800228: (0x10A0, 0x1090 if clock else 0x10A0)}       # without its clock nobody may touch the colour processor
        for a, (v, _) in (LEFT | colour).items(): m.parts[a & 0xFFFF0000].r[a & 0xFFFF] = v
        m.part(Speaker).update()
        for k in range(8): m.part(Timers).write(k * 32 + 8, 0xF000); m.part(Timers).write(k * 32, 0x6061)
        m.part(Cache).r[0] = cache; before = m.registers(); m.rescue(1000, 1); after = m.registers(); wanted = before | {a: v for a, (_, v) in (LEFT | colour).items()}
        wrong = ["%X: %X instead of %X" % (a, after[a], wanted.get(a, 0)) for a in sorted(after) if after[a] != wanted.get(a, 0) and a not in OWN]; check(not wrong, wrong)
        s = m.survivor(); check(s[:3] == (MAGIC, 5, 6) and s[6] == LOADER, "SURVIVOR has been damaged")
    return "6 states of the processor, %d registers" % (len(LEFT) + 2)


def mailbox():
    m = Camera(); m.begin(RESCUE); m.rescue(1000, 1); m.write(0, file(NAME)); f = {n: symbol(n) for n in ("sum", "thumb_sum", "much_stack", "no_return")}; first = m.mailbox()[7]
    check(m.call(f["sum"], 10, 200, 3000, 40000) == 169410, "ARM code"); check(m.call(f["thumb_sum"] | 1, 10, 200, 3000, 40000) == 209410, "Thumb code"); check(m.call(f["much_stack"], 7) == MUCH, "stack")
    r = random.Random(3)
    for i in range(50): a = [r.getrandbits(32) for _ in range(4)]; check(m.call(f["sum"], *a) == a[0] + 2 * a[1] + 3 * a[2] + 4 * a[3] & 0xFFFFFFFF, "result")
    check(m.mailbox()[7] - first & 0xFFFFFFFF == 53 and not m.mailbox()[0], "number of calls"); m.w32(MAILBOX, GO - 1); m.run(20); check(m.mailbox()[7] - first & 0xFFFFFFFF == 53, "called without the right word"); m.fine()
    starts = m.mailbox()[8]; m.w32(MAILBOX + 4, f["no_return"]); m.w32(MAILBOX, GO); m.until(lambda: m.rom.starts == 2, 100, "not called"); m.run(1000); m.fine()
    check(m.mailbox()[0] == 0 and m.mailbox()[8] == starts + 1 and m.mailbox()[7] - first & 0xFFFFFFFF == 53 and m.rom.starts == 2, "a function that does not come back is called again"); return "53 calls, and one that does not come back"


def power(usb):
    """POWER is the only key that somebody looks at"""
    m = Camera(usb, keys=["POWER"]); m.begin(RESCUE); m.rescue(1000, 1); m.run(3000); check(m.led(), "still pressed since the start"); m.keys = set(); m.run(100)
    for takes in 0.1, 15, 0.1: m.rom.takes = int(takes * CLOCK / 1000); m.keys = {"POWER"}; m.run(900); check(m.led(), "too early"); m.keys = set(); m.run(100)
    m.fine(); start = m.ms; m.keys = {"POWER"}; m.until(lambda: not m.led(), 1200, "POWER does nothing"); held = m.ms - start; check(1000 <= held < 1050, held)
    m.run(500); check(not m.over and m.part(System).r[0x64] & 1, "off, but the key is still pressed"); check(m.part(Usb).off is not None and m.part(System).r[8] & 0x8100 == 0x8100, "USB is still on"); m.keys = set()
    for _ in range(3): m.run(7); m.keys = {"POWER"}; m.run(3); m.keys = set()                    # the contact bounces
    check(m.part(System).r[0x64] & 1, "too early"); m.run(100); check(not m.problems, m.problems); check((m.survivor()[6], m.r32(NOTE)) == (0, 0), "the next program would jump to the loader")
    if not usb: check(m.over == "off", m.over); return "off %.0f ms after the key has been pressed" % held
    s = m.part(System).r; check(not m.over and not s[0x64] & 1, m.over); m.run(300); check((s[0x10], s[0x14], s[0x64] & 0x701, s[0x28] & 0x8000, s.get(0x18), s[0x5C] & 63, s[0x1C]) == (0x17, 0xC080, 0, 0, 0x1C, 2, 0x8000), "does not save current")
    for _ in range(3): m.keys = {"POWER"}; m.run(150); m.keys = set(); m.run(50)
    check(not m.over and not m.problems, "a short touch switches it on"); m.keys = {"POWER"}; start = m.ms; m.until(lambda: m.over, 1000, "cannot be switched on"); check(m.over == "watchdog", m.over); check(m.ms - start < 600, m.ms - start)
    m.keys = set(); m.reset(); m.begin(0); m.run(100); check("started by the key" in " ".join(m.log_lines()[-3:]), m.log_lines); check(m.survivor()[6] == 0); return "with a cable: starts again when POWER is held"


def cable():
    """while the camera only looks switched off, the cable is pulled out"""
    m = Camera(); m.begin(RESCUE); m.rescue(1000, 1); m.keys = {"POWER"}; m.run(1200); m.keys = set(); m.run(300); check(not m.over, m.over); m.usb = 0; m.run(20); check(m.over == "off", m.over); return "off"


def tool():
    """tools/ram.py and tools/rescue.py as they are, with this camera instead of a drive"""
    m = Camera(); m.begin(RESCUE); m.rescue(1000, 1)

    def sleep(s):
        for _ in range(int(s * 10)):
            if m.rom.place is None and m.r32(SURVIVOR + 8): m.part(System).WORK = 0             # a crash, its text stays for 10 seconds
            m.run(100); check(not m.over, "the camera has gone: %s" % m.over)                    # its time stands still then, and the tool would wait for ever

    class Found(Drive):
        all = staticmethod(lambda: ["camera"])
        def __init__(self, path): super().__init__(m)
    rescue.WindowsDrive = rescue.LinuxDrive = Found; rescue.time = ram.time = types.SimpleNamespace(sleep=sleep, monotonic=lambda: m.ms / 1000)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            text = over_usb((RESCUE, RESTART, CRASH, NOISE | RESTART)); m.w32(SURVIVOR, 0); m.w32(JOB, RESTART); m.write(AT_RESET, b"\x24"); n = m.rom.starts
            ram.run(os.path.join(ROOT, "build", NAME + ".bin"), 60); check(m.rom.starts > n and ended(m.log_lines(), RESTART) and started(m.log_lines()) == FROM_US, "with the loader of the tool")
    except SystemExit as e: raise Failed(e)
    m.fine(); return text


def pieces():
    """one piece of code: inside of a program it is the same as build/loader.bin"""
    a, b = file(NAME), file("loader"); check(len(b) <= 4096, len(b)); check(a.count(b) == 1 and a.endswith(b) and len(a) - len(b) == symbol("loader_image"), "not the same"); check(make.symbols("loader")["loader_start"] == LOADER); return "%d bytes" % len(b)


CHECKS = [(programs,), (power, 1), (power, 0), (tool,), (states,), (copies,), (mailbox,), (left_over,), (alone,), (cable,), (pieces,)]                             # the longest first


def one(f, *a):
    start = time.time(); name = " ".join([f.__name__, *map(str, a)])
    try: return True, name, f(*a), time.time() - start
    except Exception as e: return False, name, "%s: %s" % (type(e).__name__, e) if isinstance(e, Failed) else traceback.format_exc(), time.time() - start


if __name__ == "__main__":
    make.build("loader", make.PROGRAMS["loader"]); make.build(NAME, SOURCES); failed = 0; jobs = [j for j in CHECKS if not sys.argv[1:] or any(w in j[0].__name__ for w in sys.argv[1:])]
    if sys.argv[1:] == ["--camera"]: print(over_usb((RESCUE, RESTART, CRASH, NOISE | RESCUE, NOISE | RESTART, NOISE | CRASH))); sys.exit()
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, *job) for job in jobs]):
            ok, name, text, s = r.result(); failed += not ok; print("%s %s (%.1f s): %s" % ("ok    " if ok else "FAILED", name, s, text), flush=True)
    print("%d of %d checks failed" % (failed, len(jobs)) if failed else "%d checks" % len(jobs)); sys.exit(failed > 0)
