"""The drivers of screen, flash chip, memory card and DMA in the model of the camera. The calls are carried out by drivers_test.c.

    python tests/test_drivers.py [word ...]         only the tests with one of these words in their name. VP_JOBS = number of processes, default 4"""
import array, concurrent.futures, os, random, re, struct, sys, time, traceback, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
import make
from machine import Machine, UC_ARM_REG_CPSR
from parts import *
from parts import CLOCK

E_TIMEOUT, E_NO_MEMORY, E_HARDWARE, E_NOT_THERE, E_BAD_DATA, E_FULL, E_BUSY = range(-1, -8, -1)
BYTES = 320 * 240 * 2
NAME = "drivers_test"
DRIVERS = ["src/drivers/%s.c" % n for n in ("reg", "gpio", "dma", "lcd", "flash", "card")]
CALLS, CALL = 200, 28                                       # like in drivers_test.c
TESTS = []


def test(f): TESTS.append(f); return f


class Prompt(Block):
    """no part of the camera: lets the model look soon whether interrupts are allowed again, if one is waiting. Otherwise it may come up to 1 ms late"""
    base, since = 0xFFFE0000, None
    def next(self):
        if not self.m.u.reg_read(UC_ARM_REG_CPSR) & 0x80 or not self.m.part(Interrupts).first(): self.since = None; return None
        if self.since is None: self.since = self.m.cycles
        return self.m.cycles + 100 + (self.m.cycles - self.since) // 8


class Camera:
    """a camera that runs the test program"""
    def __init__(self, *blocks, flash=None, card=None):
        self.m = m = Machine(IMAGE, flash=flash, blocks=(Prompt, *blocks)); m.card = card; self.us = []; jump = m.nothing_to_do
        m.nothing_to_do = lambda: None if m.u.reg_read(UC_ARM_REG_CPSR) & 0x80 else jump()          # with interrupts off it is not the idle thread that feeds the watchdog
        m.run(5)

    def go(self, *calls, box=0):
        """lets one of the three threads work: calls = (function, up to 4 numbers); 0 = normal, 1 = urgent, 2 = patient"""
        at = S["boxes"] + box * (4 + CALLS * CALL); assert len(calls) <= CALLS
        for i, (name, *v) in enumerate(calls): self.m.write(at + 4 + i * CALL, struct.pack("<7I", S[name], *[int(x) & 0xFFFFFFFF for x in v + [0] * (4 - len(v))], 0, 0))
        self.m.w32(at, len(calls))

    def wait(self, box=0, ms=60000):
        """until this thread is ready; returns its results. self.us = how long the calls have taken"""
        at = S["boxes"] + box * (4 + CALLS * CALL)
        count = next(i for i in range(CALLS) if i + 1 == CALLS or not self.m.r32(at + 4 + (i + 1) * CALL)) + 1
        assert self.m.run(ms, until=lambda: not self.m.r32(at)), "hangs or is over: %s, log: %s" % (self.m.over, self.log())
        self.m.write(at + 4 + count * CALL, bytes(4)) if count < CALLS else None
        r = [struct.unpack("<iI", self.m.read(at + 4 + i * CALL + 20, 8)) for i in range(count)]
        self.m.write(at + 4, bytes(CALLS * CALL)); self.us = [x[1] for x in r]; return [x[0] for x in r]

    def calls(self, *calls, box=0, ms=60000): self.go(*calls, box=box); return self.wait(box, ms)
    def call(self, name, *v, box=0, ms=60000): return self.calls((name, *v), box=box, ms=ms)[0]
    def memory(self, data): at = self.call("mem_alloc", len(data) + 64); assert at > 0; at = at + 63 & ~63; self.m.write(at, data); return at

    def log(self):
        at, text = self.m.r32(0x7FF000 + 268), self.m.read(0x7FF000 + 272, 3072); return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    def fine(self, *lines):
        """nothing has happened that the real parts would not accept, and the log contains exactly these lines (beginnings)"""
        assert not self.m.problems, self.m.problems[:5]
        assert not self.m.over, self.m.over
        log = [re.sub(r"^\W*[\d.]+\W+", "", x) for x in self.log()]
        assert len(log) == len(lines) and all(l in x for l, x in zip(lines, log)), "log: %s" % log


# ------------------------------------------------------------------ screen

def pattern(k):
    """a picture in which (nearly) every dot is different, as bytes"""
    return array.array("H", [(i * k + (i >> 16) * 77) & 0xFFFF for i in range(320 * 240)]).tobytes()


def for_panel(picture):
    """the same picture in the order of the panel, with the high byte first (docs/hardware/display.md)"""
    a = array.array("H", picture); out = array.array("H", [a[y * 320 + x] for x in range(320) for y in range(239, -1, -1)]); out.byteswap(); return out.tobytes()


def table(name, chapter):
    """the rows of the first table of a chapter in docs/hardware"""
    with open(os.path.join(ROOT, "docs/hardware", name + ".md"), encoding="utf-8") as f: text = f.read().split("\n" + chapter + "\n")[1]
    rows = []
    for line in text.splitlines():
        if line.startswith("|"): rows.append([x.strip() for x in line.strip("|").split("|")])
        elif rows: break
    return rows[2:]


class Watched(Display):
    """remembers every picture that has arrived: when it was started, how long after a pulse, its first dot, whether it has only one colour"""
    def __init__(self, m): super().__init__(m); self.pictures = []

    def write(self, o, v):
        idle = not self.end; super().write(o, v)
        if idle and self.end: i = self.m.part(Interrupts); self.begin = self.m.ms, (self.m.cycles - (i.pulse - i.PULSE)) * 1000 / CLOCK

    def tick(self):
        n = self.m.panel.frames; super().tick()
        if self.m.panel.frames > n: d = self.before; self.pictures.append((*self.begin, d[0], d == d[:1] * BYTES))


class Turning(Rotator):
    """also notices when somebody draws into the picture that is being turned"""
    def write(self, o, v):
        super().write(o, v)
        if o == 0x14 and self.end: self.before = self.m.read(self.r[0] & 0x7FFFFF, BYTES)

    def tick(self):
        if self.end and self.m.cycles >= self.end and self.m.read(self.r[0] & 0x7FFFFF, BYTES) != self.before: self.m.torn += 1
        super().tick()


def screen(*blocks, **more):
    c = Camera(Watched, Turning, *blocks, **more); assert c.call("lcd_init") is not None; return c


@test
def screen_start():
    c = Camera(); m = c.m; m.panel.memory[:] = b"\xAA" * BYTES; lights = []
    pins = m.part(Pins); write = pins.write
    pins.write = lambda o, v: (write(o, v), lights.append(m.light() | m.lamp()))
    c.call("lcd_init"); rows = table("display", "## Start sequence")
    expected = [[int(r[1], 16), bytes.fromhex(r[2])] for r in rows]; found = [[a, bytes(b)] for a, b, _ in m.panel.log]
    assert found == expected, found
    for r, (_, _, t), (_, _, then) in zip(rows, m.panel.log, m.panel.log[1:]):
        wait = int(r[3].split()[0]) if r[3] else 0; assert then - t >= wait, "only %.1f ms after command %s" % (then - t, r[1])
    assert m.panel.log[28][2] >= 120                        # end of sleep: not before the panel has had 120 ms
    assert bytes(m.panel.memory) == bytes(BYTES) and m.panel.frames == 1 and m.panel.on
    assert not any(lights) and not c.call("light_get"); black = m.ms
    c.calls(("lcd_show", c.memory(bytes(BYTES))), ("lcd_wait",))
    for a, home, *_ in table("display", "## Check list"):   # the same registers as on the running camera, as far as they belong to the screen
        a, home = int(a, 16), int(home, 16)
        mask = {0xC0000004: 0xFF, 0xC0000024: 0x0F, 0xC0000028: 0x0F, 0xC000002C: 0x0F, 0xC0000108: 1 << 27 | 1 << 13, 0xD0100030: 1 << 26 | 1 << 5 | 1}.get(a, ~0)
        if a in (0xC0000044, 0xC0000064, 0xC0000068, 0xC0240000, 0xC0240004, 0xD05001E0, 0xD05002E8) or a >> 16 == 0xD000: continue         # light, other drivers, changes all the time, not modelled
        v = m.parts[a & 0xFFFF0000].read(a & 0xFFFF); assert v & mask == home & mask, "%08X is %08X" % (a, v)
    c.fine(); return "%d commands as in display.md, black picture after %.0f ms" % (len(found), black)


@test
def screen_exact():
    c = screen(); m = c.m; a, b = pattern(1), pattern(40503); pa, pb = c.memory(a), c.memory(b)
    for p, d in (pa, a), (pb, b), (pa, a):
        c.calls(("lcd_show", p), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(d)
    assert c.us[0] < 300, c.us                              # does not wait for its own picture
    assert m.read(pa, BYTES) == a and m.read(pb, BYTES) == b
    c.fine(); return "76800 dots are right; lcd_show returns after %d us, the picture is there after %.1f ms" % (c.us[0], sum(c.us) / 1000)


def consecutive(c, first, count):
    """these pictures have arrived one after the other, whole and in the right order"""
    p = c.m.part(Display).pictures[first:]
    assert [x[2:] for x in p] == [(i & 255, True) for i in range(1, count + 1)], [x[2:] for x in p][:20]; assert not c.m.torn; return p


@test
def screen_fast():
    text = []
    for pulses, pause in (True, 0), (False, 0), (True, 15):
        c = screen(); m = c.m; a, b = c.memory(bytes(BYTES)), c.memory(bytes(BYTES)); n = m.panel.frames
        if not pulses: m.part(Interrupts).PULSE = 1 << 60; m.part(Interrupts).pulse = 1 << 60; m.run(100)
        ms = c.call("play", a, b, 120, pause); p = consecutive(c, n, 120)
        if pulses: assert all(x[1] < .3 for x in p), max(x[1] for x in p)                                          # right after the pulse
        c.fine(); text.append("%.1f per s%s%s" % (120000 / ms, "" if pulses else " without pulses", " if drawing takes %d ms" % pause if pause else ""))
    return ", ".join(text)


@test
def screen_pulses():
    """the pulses of the panel are missing from the start, come, disappear and come back"""
    c = screen(); m = c.m; i = m.part(Interrupts); a, b = c.memory(bytes(BYTES)), c.memory(bytes(BYTES)); never = 1 << 60; m.run(200)
    def play(n): k = m.panel.frames; ms = c.call("play", a, b, n, 0); return ms / n, consecutive(c, k, n)
    good, _ = play(10)
    i.pulse = never; stop, p = play(10); assert stop * 10 < 10 * good + 120, stop                                   # one time limit, then without
    assert p[-1][0] - p[1][0] < 9 * 13, "waits for pulses that do not come"
    i.pulse = m.cycles + i.PULSE; m.run(40); again, p = play(10); assert abs(again - good) < 3 and all(x[1] < .3 for x in p)
    c.fine("no pulses from the panel"); return "%.1f ms per picture, %.1f when they stop, %.1f after they are back" % (good, stop, again)


class Broken:
    """part of the camera that can stop working"""
    broken = False


class BrokenRotator(Broken, Turning):
    def tick(self): super().tick() if not self.broken else None
    def next(self): return super().next() if not self.broken else None


class BrokenDisplay(Broken, Watched):
    """stops somewhere in the picture; switching it off (which is a guess) breaks the transfer off"""
    def write(self, o, v):
        if o == 0x2C0 and not v and self.end: self.end = None; self.m.panel.pixels(bytes(1000))
        super().write(o, v)

    def tick(self): super().tick() if not self.broken else None
    def next(self): return super().next() if not self.broken else None


@test
def screen_broken_rotator():
    c = screen(BrokenRotator); m = c.m; a, b = pattern(1), pattern(40503); pa, pb = c.memory(a), c.memory(b); r = m.part(Rotator)
    r.broken = True; longest = 0
    for p, d in ((pa, a), (pb, b)) * 7:
        c.calls(("lcd_show", p), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(d); longest = max(longest, sum(c.us))
    r.broken = False; c.calls(("lcd_show", pa), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(a) and sum(c.us) < 30000
    c.fine(*["the rotator does not answer"] * 10); return "right all the same, %.0f ms per picture" % (longest / 1000)


@test
def screen_broken_display():
    c = screen(BrokenDisplay); m = c.m; a, b = pattern(1), pattern(40503); pa, pb = c.memory(a), c.memory(b); d = m.part(Display)
    d.broken = True; longest = 0
    for _ in range(12): c.calls(("lcd_show", pa), ("lcd_wait",)); longest = max(longest, sum(c.us))
    assert longest < 130000, longest; d.broken = False
    for p, x in (pb, b), (pa, a): c.calls(("lcd_show", p), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(x)
    c.fine(*["the picture is not sent"] * 10); return "goes on after %.0f ms, the next picture that arrives is right" % (longest / 1000)


@test
def screen_sleep():
    c = screen(); m = c.m; a, b = pattern(1), pattern(40503); pa, pb = c.memory(a), c.memory(b)
    c.calls(("lcd_show", pa), ("lcd_sleep", 1), ("lcd_sleep", 1)); assert bytes(m.panel.memory) == for_panel(a); assert not m.panel.on
    n = len(m.panel.log); assert [x[0] for x in m.panel.log[-3:]] == [0x2C, 0x28, 0x10]; frames = m.panel.frames
    c.calls(("lcd_show", pa), ("lcd_show", pb), ("lcd_wait",)); m.run(100); assert m.panel.frames == frames and len(m.panel.log) == n
    c.calls(("lcd_sleep", 0), ("lcd_sleep", 0)); wake = c.us[0]; assert bytes(m.panel.memory) == for_panel(b) and m.panel.on
    log = m.panel.log[n - 1:]; assert [x[0] for x in log] == [0x10, 0x11, 0x29, 0x2C] and log[1][2] - log[0][2] >= 120 and log[2][2] - log[1][2] >= 120
    c.calls(("lcd_show", pa), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(a)
    c.calls(("lcd_sleep", 1), ("lcd_sleep", 0), ("lcd_show", pb), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(b)
    log = m.panel.log[-4:]; assert [x[0] for x in log] == [0x10, 0x11, 0x29, 0x2C] and log[1][2] - log[0][2] >= 120
    c.fine(); return "waking up takes %.0f ms, the picture that was shown meanwhile is there" % (wake / 1000)


@test
def screen_restart():
    """another program takes over while the panel is on and pictures are on their way; the same after a restart of the chip alone"""
    for chip in False, True:
        for ms in 1, 2, 3, 5, 8, 12, 20:
            c = screen(); m = c.m; a = pattern(1); pa = c.memory(a); c.go(("light_set", 1), ("play", pa, pa, 1000, 0)); m.run(100 + ms)
            m.panel.log.clear()
            if chip:
                for p in m.parts.values(): p.__init__(m) if type(p) is not Block else p.r.clear()
            m.write(0, IMAGE); m._start(0); m.run(5); c.call("lcd_init")
            assert [x[0] for x in m.panel.log[-31:]] == [int(r[1], 16) for r in table("display", "## Start sequence")]; assert bytes(m.panel.memory) == bytes(BYTES) and not m.light()
            pa = c.memory(a); c.calls(("lcd_show", pa), ("lcd_wait",)); assert bytes(m.panel.memory) == for_panel(a)
            assert not [x for x in m.problems if "address changed" not in x], m.problems
    return "14 cases"


@test
def screen_raw():
    """the text of a panic: nothing works any more except the processor"""
    a, b = pattern(1), pattern(40503); right = for_panel(b); times = []
    def show(c, *before, run=0):
        pa, pb = c.memory(a), c.memory(b); c.calls(*[(n, *(pa if x == "a" else x for x in v)) for n, *v in before]) if before else None; c.m.run(run) if run else None; t = c.m.ms
        c.go(("show_dead", pb)); assert c.m.run(3000, until=lambda: c.m.r32(S["dead_ready"])), "does not come back: %s" % c.m.over
        times.append(c.m.ms - t); c.m.run(20); assert bytes(c.m.panel.memory) == right and not c.m.over and c.m.panel.on, c.m.over
        assert not c.m.problems, c.m.problems
    show(Camera())                                          # before lcd_init
    show(screen())
    for run in 1, 2, 3, 6, 9, 14: show(screen(), ("lcd_show", "a"), run=run)
    show(screen(), ("lcd_show", "a"), ("lcd_sleep", 1))
    c = screen(BrokenRotator); c.m.part(Rotator).broken = True; show(c, ("lcd_show", "a"))
    c = screen(BrokenDisplay); c.m.part(Display).broken = True; show(c, ("lcd_show", "a"))                         # over the pins
    c = Camera(BrokenDisplay); c.m.part(Display).broken = True; show(c)
    return "%d cases, there after %.0f to %.0f ms" % (len(times), min(times), max(times))


@test
def pins():
    c = Camera(); p = c.m.part(Pins); before = dict(p.r)
    for name, v in ("light", 1), ("lamp", 1), ("light", 0), ("light", 1), ("lamp", 0), ("light", 0): c.call(name + "_set", v); assert c.call(name + "_get") == v == getattr(c.m, name)()
    assert p.r == before
    state = lambda pin: tuple(p.r.get((pin >> 4) * 32 + o, 0) >> (pin & 15) & 1 for o in (8, 12, 4)); IN, UP, DOWN, OUT = range(4)
    for pin in 0x14, 0x2D, 0x3B:
        seen = []; write = p.write; p.write = lambda o, v: (write(o, v), seen.append(state(pin)))
        for mode, right in (UP, (0, 0, 1)), (DOWN, (0, 0, 0)), (IN, (0, 1, 0)): c.call("pin_setup", pin, mode); assert state(pin) == right, (mode, state(pin))
        for v in 1, 0: seen.clear(); c.calls(("pin_write", pin, v), ("pin_setup", pin, OUT)); assert state(pin) == (1, 1, v) and all(x == (1, 1, v) for x in seen if x[0]); c.call("pin_setup", pin, IN)
        p.write = write; p.level[pin >> 4] = 1 << (pin & 15); assert c.call("pin_read", pin) == 1; p.level[pin >> 4] = 0xFFFF ^ 1 << (pin & 15); assert c.call("pin_read", pin) == 0
    c.fine()


@test
def pins_shared():
    """a thread and an interrupt change neighbours in the same register: no change gets lost"""
    c = Camera(); assert c.call("pins_together", 200000) == 0; c.fine(); return "%d ms" % (c.us[0] // 1000)


# ------------------------------------------------------------------ DMA

class Listed(Dma):
    """remembers the control values, and how often a piece came only after the one before had ended. ms: how long a piece takes, 0 = as long as copying"""
    def __init__(self, m): super().__init__(m); self.started = []; self.gaps = self.ms = 0

    def begin(self, n):
        super().begin(n)
        if self.ms: self.jobs[n].end = self.m.cycles + self.ms * CLOCK // 1000

    def write(self, o, v):
        n, k = divmod(o, 64); self.gaps += n < 4 and k == 12 and self.r.get(n * 64, 0) & 1 and n not in self.jobs; super().write(o, v)
        if n < 4 and not k and v & 1: self.started.append(v)


class Strict(Cache):
    """what has been forgotten before the unit was ready does not count"""
    early = False


COPY, FILL, FROM_UNIT, WORDS, HALVES = 0x109, 0x189, 0x498D, 0x2000, 0x1000


@test
def dma():
    c = Camera(Listed, Strict); m = c.m; d = m.part(Dma); data = random.Random(1).randbytes(70000); a, b = c.memory(data), c.memory(bytes(70000))
    for to, at, n, control in (0, 0, 65536, 0x22109), (32, 64, 32, 0x22109), (16, 0, 64, 0x12109), (0, 48, 16, 0x12109), (4, 8, 4096, 0x2109), (0, 0, 4, 0x2109):
        m.write(b, bytes(70000)); assert c.calls(("dma_copy", b + to, a + at, n), ("memcmp", b + to, a + at, n)) == [0, 0]
        assert m.read(b, 70000) == bytes(to) + data[at:at + n] + bytes(70000 - to - n); assert d.started[-1] == control, "%X" % d.started[-1]
    # a unit that never asks for data: the card controller without a card
    order = c.memory(struct.pack("<6I", 0, FROM_UNIT + WORDS, b, 0xC0260004, 128, 24)); c.call("dma_order", order); assert d.r[0x1F4] & 15 == 8 and d.r[0x1F8] == 0x101 and d.started[-1] == 0x2698D
    assert c.call("dma_wait", 0, 100) == E_TIMEOUT and 95000 < c.us[0] < 115000, c.us; assert not d.jobs
    c.fine()


@test
def dma_stream():
    """endless streams: every piece is started after the one before it, or one is always waiting; or the next one comes late"""
    c = Camera(Listed, Strict); m = c.m; d = m.part(Dma); data = random.Random(1).randbytes(70000); a, b = c.memory(data), c.memory(bytes(70000)); size = {COPY: 1, COPY + HALVES: 2}; d.ms = 2
    for ahead in 0, 1:
        for kind in COPY, COPY + HALVES, COPY + WORDS, FILL + WORDS:
            for pieces in 6, 2, 1:
                n = 1600 * size.get(kind, 4); right = data[:4] * (n // 4 * pieces) if kind & 0x80 else data[:n * pieces]; m.write(b, bytes(70000)); d.gaps = 0
                c.call("stream_start", c.memory(struct.pack("<10I", b, a, 1600, pieces, kind, 0, ahead, 0, 0, 0))); m.run(30)
                assert m.read(b, 70000) == right.ljust(70000, b"\0") and d.started[-1] == kind and d.gaps == (0 if ahead else pieces - 1), (ahead, kind, pieces, d.gaps)
                assert struct.unpack("<3I", m.read(S["stream"] + 28, 12)) == (pieces, pieces, sum(right)); assert not d.jobs and not d.waiting and not d.r[0x80] & 1
    m.write(b, bytes(70000)); c.call("dma_handler", 2, S["nothing"])
    for i in range(4):                                      # nothing written in time: the channel stops, and the next piece starts it again
        if i: c.call("dma_next", 2, b + i * 512, a + i * 512, 128)
        else: c.call("dma_order", c.memory(struct.pack("<6I", 2, COPY + WORDS, b, a, 128, 0)))
        m.run(3); assert m.read(b, 4096) == data[:i * 512 + 512].ljust(4096, b"\0") and c.call("memcmp", b, a, i * 512 + 512) == 0
    c.fine()


# ------------------------------------------------------------------ flash chip

def flash_open(c):
    f = c.m.part(Flash); return f.open and not f.chip_busy() and [f.r.get(o, 0) for o in (0, 4, 8, 0x1C, 0x20, 0x24, 0x2C)] == [0x2001, 3, 0x4000, 0, 32, 0x700, 1]


def with_flash(*blocks, seed=1, error=0, **more):
    content = bytearray(random.Random(seed).randbytes(0x800000)); c = Camera(*blocks, flash=content, **more); r = c.call("flash_init"); assert r == error, r; assert flash_open(c)
    c.content = content; return c


@test
def flash_start():
    c = with_flash(); assert c.m.r32(0xD000005C) >> 9 & 31 == 11 and c.m.r32(0xD000005C) & 0x3F == 29 and set(c.m.part(Flash).count) == {5, 0x9F}; c.fine()

    class Other(Flash):
        def start(self, v): super().start(v); self.words = [0x851740C8] if v & 255 == 0x9F else self.words
    c = with_flash(Other, error=E_HARDWARE); to = c.memory(bytes(5000))
    assert c.calls(("flash_read", 0x1234, to, 5000), ("flash_erase", 0x10000, 0x1000), ("flash_write", 0x20000, to, 256)) == [0, E_HARDWARE, E_HARDWARE]
    assert c.m.read(to, 5000) == c.content[0x1234:0x1234 + 5000] and c.m.flash == c.content; c.fine("flash: unknown chip, id 851740c8")


@test
def flash_random():
    """reads, erases and writes of all sizes against a copy"""
    c = with_flash(); m = c.m; r = random.Random(2); flash = m.part(Flash); base = c.memory(bytes(0x40000)); amount = [0, 0, 0]; flash.TIMES = {0x20: 3, 0xD8: 5, 2: .7}
    for _ in range(15):
        calls, checks = [], []; to = base
        for _ in range(60):
            kind = r.random(); at = r.choice((0, 0x100000, 0x7E0000)) + r.randrange(0x20000)
            if kind < .15: at &= ~0xFFF; n = min(r.choice((1, 1, 1, 2, 5, 16, 17, 32)) * 0x1000, 0x800000 - at); calls.append(("flash_erase", at, n)); c.content[at:at + n] = b"\xFF" * n; amount[0] += n
            elif kind < .4:
                n = min(r.choice((1, 3, 100, 256, 257, 700, 4096)), 0x1000 - at % 0x1000); n0 = at & ~0xFFF; c.content[n0:n0 + 0x1000] = b"\xFF" * 0x1000; to = to + 3 & ~3 | r.randrange(4)
                d = bytearray(r.randbytes(n)); hole = r.randrange(n); d[hole:hole + 300] = b"\xFF" * len(d[hole:hole + 300])
                if to + n > base + 0x3F000: break
                m.write(to, d); calls += [("flash_erase", n0, 0x1000), ("flash_write", at, to, n)]; c.content[at:at + n] = d; to += n; amount[1] += n
            else:
                n = min(r.choice((0, 1, 2, 5, 31, 32, 33, 64, 500, 3000, 9000)), 0x800000 - at); to = to + 31 & ~31 | r.choice((0, 0, r.randrange(32)))
                if to + n + 32 > base + 0x3F000: break
                m.write(to, bytes(n + 32)); calls.append(("flash_read", at, to, n)); checks.append((to, n, bytes(c.content[at:at + n]))); to += n + 32; amount[2] += n
        assert c.calls(*calls) == [0] * len(calls); assert flash_open(c) and m.flash == c.content
        for to, n, right in checks: assert m.read(to, n + 32) == right + bytes(32)                                   # and nothing behind it
    n = flash.count; assert n[0xD8] and n[0x20] and n[6] == n[0xD8] + n[0x20] + n[2]; c.fine(); return "%d KB erased, %d KB written, %d KB read" % tuple(x // 1024 for x in amount)


@test
def flash_aligned():
    """every position in a line of 32 bytes with every position in memory"""
    c = with_flash(); r = random.Random(3); base = c.memory(bytes(0x10000)); cases = [(a, b) for a in range(32) for b in range(32)]
    for i in range(0, 1024, 128):
        part = [(0x4000 + 1000 * k + a - (0x4000 + 1000 * k) % 32, base + 32 + 480 * k + b, r.randrange(1, 400)) for k, (a, b) in enumerate(cases[i:i + 128])]
        c.m.write(base, bytes(0x10000)); assert not any(c.calls(*[("flash_read", *x) for x in part]))
        for at, to, n in part: assert c.m.read(to - 32, n + 64) == bytes(32) + c.content[at:at + n] + bytes(32)      # and nothing around it
    c.fine()


@test
def flash_skips():
    """pages of 0xFF are not written, a place that is not erased is noticed, impossible orders are refused"""
    c = with_flash(); m = c.m; f = m.part(Flash); d = bytes(1000) + b"\xFF" * 3000 + bytes(96); a = c.memory(d); before = bytes(m.flash)
    assert c.calls(("flash_erase", 0x5000, 0x1000), ("flash_write", 0x5000, a, 4096)) == [0, 0] and f.count[2] == 5 and m.flash[0x5000:0x6000] == d
    m.flash[:] = before; n = dict(f.count)
    bad = [("flash_erase", 0x7FF000, 0x2000), ("flash_erase", 0x800000, 0x1000), ("flash_erase", 0xFFFFF000, 0x2000), ("flash_erase", 0x1080, 0x1000), ("flash_erase", 0x1000, 0x80),
           ("flash_write", 0x7FFFFF, a, 2), ("flash_write", 0xFFFFFF00, a, 0x200), ("flash_read", 0x7FFFFF, a, 2), ("flash_read", 0x900000, a, 1), ("flash_read", 4, a, 0xFFFFFFFF)]
    assert c.calls(*bad) == [E_BAD_DATA] * 10; assert f.count == n and m.flash == before
    assert c.calls(("flash_erase", 0x1000, 0), ("flash_read", 0x800000, a, 0), ("flash_read", 0x7FFFFF, a, 1)) == [0, 0, 0]
    m.write(a, b"\xFF" * 256); m.flash[0x6000:0x7000] = bytes(0x1000); assert c.calls(("flash_write", 0x6000, a, 256), ("flash_write", 0x6010, a + 4, 9)) == [E_BAD_DATA] * 2; assert m.flash[0x6000:0x7000] == bytes(0x1000); c.fine()


@test
def flash_together():
    """another thread reads all the time, an interrupt looks into the window every 250 us, and nobody ever meets a closed window"""
    c = with_flash(); m = c.m; right = c.memory(c.content[0x100000:0x103000]); new = random.Random(4).randbytes(0x9000); a = c.memory(new); w = S["watch"]
    c.go(("read_again_and_again", 0x100000, right, 0x3000, 1), box=1); c.go(("read_again_and_again", 0x100200, right + 0x200, 0x700, 0), box=2); c.call("peek_start", 0x100000, right)
    assert c.calls(("flash_erase", 0x200000, 0x30000), ("flash_erase", 0x230000, 0x9000), ("flash_write", 0x230000, a, 0x9000)) == [0, 0, 0]
    m.w32(w, 1); c.wait(1); c.wait(2); c.call("peek_stop"); _, reads, wrong, errors, peeks, busy, peeks_wrong = struct.unpack("<7I", m.read(w, 28))
    assert not wrong and not errors and not peeks_wrong and reads > 50 and peeks > 50 and busy > 1000, (reads, wrong, errors, peeks, busy, peeks_wrong)
    assert m.flash[0x200000:0x230000] == b"\xFF" * 0x30000 and m.flash[0x230000:0x239000] == new; c.fine()
    return "%d reads, %d looks of the interrupt, %d times the chip was busy" % (reads, peeks, busy)


@test
def flash_speed():
    c = with_flash(); d = random.Random(5).randbytes(0x10000); a = c.memory(d)
    c.calls(("flash_erase", 0x40000, 0x10000), ("flash_write", 0x40000, a, 0x10000), ("flash_read", 0x40000, a, 0x10000)); e, w, _ = c.us; assert c.m.flash[0x40000:0x50000] == d
    c.fine(); return "64 KB: erasing %d ms (the chip needs 300), writing %d ms = %.2f ms per page (the chip needs 0.79)" % (e // 1000, w // 1000, w / 256000)


@test
def flash_never_ready():
    c = with_flash(); m = c.m; f = m.part(Flash); a = c.memory(bytes(256)); text = []
    for name, v, code, limit in ("flash_erase", (0x3000, 0x1000), 0x20, 1000), ("flash_erase", (0x30000, 0x10000), 0xD8, 3000), ("flash_write", (0x3000, a, 256), 2, 20):
        m.flash[0x3000:0x4000] = b"\xFF" * 0x1000; f.TIMES = {**Flash.TIMES, code: 1e7}; before = bytes(m.flash)
        assert c.call(name, *v) == E_BUSY and limit <= c.us[0] / 1000 < limit + 30, c.us; text.append("%d" % (c.us[0] // 1000))
        r = [f.r.get(o, 0) for o in (0, 4, 8, 0x1C, 0x20, 0x2C)]; assert r == [0x2001, 3, 0x4000, 0, 32, 1], r         # window mode in any case, only the chip does not answer yet
        assert c.calls(("flash_read", 0, a, 256), ("flash_erase", 0x8000, 0x1000)) == [E_BUSY, E_BUSY] and c.us[0] < 3000 and c.us[1] < 40000, c.us
        f.busy = 0; f.TIMES = Flash.TIMES; c.content[:] = m.flash
        assert c.calls(("flash_read", 0x2F00, a, 256), ("flash_erase", 0x8000, 0x1000)) == [0, 0] and m.read(a, 256) == c.content[0x2F00:0x3000] and flash_open(c); m.write(a, bytes(256))
    c.fine("flash: command 20 at 3000: error -7", "flash: command 20 at 8000: error -7", "flash: command d8", "flash: command 20 at 8000", "flash: command 2 at 3000", "flash: command 20 at 8000")
    return "gives up after %s ms" % ", ".join(text)


@test
def flash_protected():
    c = with_flash(); m = c.m; f = m.part(Flash); f.protected = 0x1C; a = c.memory(bytes(256)); before = bytes(m.flash)
    assert c.calls(("flash_erase", 0x3000, 0x1000), ("flash_write", 0x3000, a, 256), ("flash_read", 0x3000, a, 256)) == [E_HARDWARE, E_HARDWARE, 0]
    assert m.flash == before and flash_open(c) and m.read(a, 256) == before[0x3000:0x3100]; c.fine("flash: command 20 at 3000: error -3, status 1c", "flash: command 2 at 3000: error -3, status 1c")


@test
def flash_dead_controller():
    """the controller itself stops answering in the middle of a command"""
    class Dead(Flash):
        dead = None
        def read(self, o): return super().read(o) & ~1 if o == 0 and self.dead else super().read(o)
        def start(self, v): super().start(v); self.dead = self.dead or (False if self.dead is False and v & 255 == 0x20 else None)
    c = with_flash(Dead); m = c.m; f = m.part(Flash); a = c.memory(bytes(256)); f.dead = True
    assert c.call("flash_erase", 0x3000, 0x1000) == E_TIMEOUT; t = c.us[0] / 1000; assert t < 600, t; assert c.call("flash_read", 0x3000, a, 256) == E_TIMEOUT
    f.dead = None; assert c.call("flash_read", 0x3000, a, 256) == 0 and m.read(a, 256) == c.content[0x3000:0x3100] and flash_open(c); return "gives up after %d ms" % t


# ------------------------------------------------------------------ memory card

SECTORS = 4096


class Port(CardPort):
    """like CardPort, but the checksum of a block comes after its last word and not in advance, and after a stop only one old word is left"""
    late = 0

    def command(self, v):
        super().command(v)
        if v == 0x40: del self.queue[4:]; self.late = 0

    def fill(self):
        self.status |= self.late; self.late = 0; card = self.m.card
        if not card or self.job[1] >= card.blocks(): return
        if self.job[1] in card.bad_blocks or card.fail_next: self.late = 0x400; card.fail_next = max(0, card.fail_next - 1)
        self.queue += card.image[self.job[1] * 512:self.job[1] * 512 + 512]; self.job[1] += 1

    def after_data(self, n):
        super().after_data(n)
        if not self.job: self.status |= self.late; self.late = 0

    def tick(self):
        if self.m.card: self.m.card.busy_now = self.m.cycles < self.m.card.busy
        super().tick()


class Exact(Card):
    """answers only commands that are allowed in its state, and only with its own address, like a real card"""
    busy_now = False
    def reset(self): super().reset(); self.stage = "idle"

    def command(self, code, arg):
        mine = arg >> 16 == 7; own = code not in (7, 9, 13, 55) or mine or (code == 55 and self.stage in ("idle", "ready")); app = self.app
        stages = {0: "", 8: "idle", 55: "idle standby transfer", 41: "idle" * app, 2: "ready", 3: "named standby", 7: "standby transfer", 9: "standby", 13: "standby transfer reading writing", 12: "reading writing",
                  6: "transfer", 16: "transfer", 51: "transfer" * app, 17: "transfer", 18: "transfer", 24: "transfer", 25: "transfer"}
        if code and (self.stage not in stages[code].split() or not own and code != 7): self.app = False; return None, None
        if self.busy_now and code not in (0, 12, 13): self.app = False; return None, None
        answer, data = super().command(code, arg)
        if code == 41 and answer[0] >> 31: self.stage = "ready"
        self.stage = {2: "named", 3: "standby", 7: "transfer" if mine else "standby", 18: "reading", 25: "writing", 12: "transfer"}.get(code, self.stage)
        if code == 13: answer = [{"standby": 3, "transfer": 7 if self.busy_now else 4, "reading": 5, "writing": 6}[self.stage] << 9 | (not self.busy_now) << 8]
        return answer, data


def new_card(kind=Exact, seed=1, **more): return kind(bytearray(random.Random(seed).randbytes(SECTORS * 512)), **more)


def with_card(*blocks, card=None, **more):
    c = Camera(Port, Strict, *blocks, card=card or new_card(**more)); assert c.calls(("card_present",), ("card_start",), ("card_sectors",)) == [1, 0, SECTORS]; c.m.card.log.clear(); return c


def pull(c):
    """the card out of the slot; what controller and DMA are waiting for does not come any more"""
    card, c.m.card = c.m.card, None; card.reset(); c.m.part(CardPort).job = None
    for j in c.m.part(Dma).jobs.values(): j.end = None if j.v & 0xC00 else j.end
    return card


def appears(c, ms=1600):
    """until card_present says yes (or no, if there is none); how long it has taken"""
    t = c.m.ms
    while bool(c.call("card_present")) != bool(c.m.card): assert c.m.ms - t < ms, "%s after %d ms" % (c.m.card, ms); c.m.run(20)
    return c.m.ms - t


@test
def card_beginning():
    """the commands in the order of docs/hardware/card.md, for new and old cards, with and without high speed"""
    text = []
    for new, fast in (True, True), (True, False), (False, True), (False, False):
        c = Camera(Port, Strict, card=new_card(new=new, fast=fast)); m = c.m; card = m.card; assert c.call("card_present") == 1; card.log.clear()
        assert c.calls(("card_start",), ("card_sectors",), ("card_flush",)) == [0, SECTORS, 0]; text.append("%d" % (c.us[0] // 1000))
        found = [x[0] for x in card.log]; right = [0, 0, 8, *[55, 41] * 5, 2, 3, 7, 55, 51, *[6, 6] * fast, 7, 9, 7, *[16] * (not new), 17]; assert found == right, found
        assert [x[1] for x in card.log if x[0] == 41] == [0x40200000 if new else 0x200000] * 5; assert [x[1] for x in card.log if x[0] == 6] == [0xFFFF01, 0x80FFFF01] * fast
        r = m.part(CardPort).r; assert (r[0x18], r[0x1C], r[0x24], r[0x28]) == (0x2000A00 | (1 if new and fast else 2), 0, 3, 219), "%X" % r[0x18]
        p = m.part(Pins).r; assert [p.get(o, 0) & 0x2C00 for o in (0x64, 0x68, 0x6C, 0x70)] == [0x2400, 0, 0x800, 0] and p[0x108] >> 23 & 3 == 2, [hex(p.get(o, 0)) for o in (0x64, 0x68, 0x6C, 0x70, 0x108)]
        assert card.log[-1][2] - card.log[-2][2] >= 100; c.fine()
    return "ready after %s ms" % ", ".join(text)


@test
def card_random():
    """reads and writes of all sizes at all addresses against a copy"""
    amount = [0, 0]
    for new in True, False:
        c = with_card(new=new, fast=new); m = c.m; r = random.Random(7); base = c.memory(bytes(0x40000)); copy = bytearray(m.card.image)
        for _ in range(10):
            calls, checks, to = [], [], base + 64
            while len(calls) < 100:
                n = r.choice((1, 1, 1, 2, 3, 7, 8, 9, 16, 17, 64, 127, 128, 129, 200)); at = r.choice((r.randrange(SECTORS - n), SECTORS - n, 0)); to = (to + 63 & ~31) + r.choice((0, 0, 4, 16, r.randrange(32)))
                if to + n * 512 + 64 > base + 0x40000: break
                if r.random() < .45: d = r.randbytes(n * 512); m.write(to, d); calls.append(("card_write", at, to, n)); copy[at * 512:(at + n) * 512] = d; amount[1] += n
                else: d = bytes(copy[at * 512:(at + n) * 512]); m.write(to - 16, bytes(n * 512 + 32)); calls += [("card_read", at, to, n), ("crc32", 0, to, n * 512)]; checks.append((len(calls) - 1, to, d)); amount[0] += n
                to += n * 512
            found = c.calls(*calls); assert not any(x for x, y in zip(found, calls) if y[0] != "crc32"), found; assert m.card.image == copy
            for i, to, d in checks: assert m.read(to - 16, len(d) + 32) == bytes(16) + d + bytes(16) and found[i] & 0xFFFFFFFF == zlib.crc32(d)
        a = base + 32; assert c.calls(("card_read", SECTORS, a, 1), ("card_write", SECTORS - 1, a, 2), ("card_read", 1, a, 0xFFFFFFFF), ("card_read", 0xFFFFFFFF, a, 2), ("card_read", SECTORS, a, 0)) == [E_BAD_DATA] * 4 + [0]
        assert m.card.image == copy; c.fine()
    return "%d KB read, %d KB written" % tuple(x // 2 for x in amount)


@test
def card_speed():
    """one command for many blocks, and what that means in MB per second"""
    text = []
    for fast in True, False:
        c = with_card(fast=fast); log = c.m.card.log; n = 1000; d = random.Random(8).randbytes(n * 512); a = c.memory(d + bytes(64)); rate = lambda: n * 512 / c.us[0]
        for name, code, to in ("card_write", 25, a), ("card_read", 18, a), ("card_read", 18, a + 4), ("card_write", 25, a + 4):
            log.clear(); assert c.call(name, 0, to, n) == 0; assert [x[0] for x in log] == [code, 12, *[13] * (code == 25)], log; text.append("%.2f" % rate())
        assert c.calls(*[("card_read", i, a, 1) for i in range(100)]) == [0] * 100; text.append("%.2f ms" % (sum(c.us) / 100000)); assert c.calls(*[("card_write", i, a, 1) for i in range(100)]) == [0] * 100; text.append("%.2f ms" % (sum(c.us) / 100000)); c.fine()
    return "MB/s writing, reading, both not aligned; one sector: 36 MHz %s, %s, %s, %s; %s, %s | 24 MHz %s, %s, %s, %s; %s, %s" % tuple(text)


@test
def card_none():
    """an empty slot, for both ways in which the controller may behave then"""
    text = []
    for silent in False, True:
        c = Camera(Port, Strict); m = c.m; m.part(CardPort).silent = silent; assert c.call("card_present") == 0; look = c.us[0]; a = c.memory(bytes(1024))
        assert c.calls(("card_start",), ("card_sectors",), ("card_read", 0, a, 1), ("card_write", 0, a, 1), ("card_flush",)) == [E_NOT_THERE, 0] + [E_NOT_THERE] * 3; start = c.us[0]; assert start < 400000 and look < 25000, (look, start)
        assert not any(c.calls(*[("card_present",), ("sleep_ms", 9)] * 100)[::2]); t = c.us[::2]; assert 1 <= sum(x > 1000 for x in t) <= 3, t            # mostly the last answer
        m.card = new_card(); t = appears(c); assert c.calls(("card_start",), ("card_read", 5, a, 2)) == [0, 0] and m.read(a, 1024) == m.card.image[2560:3584]; c.fine("card: does not start, error -4")
        text.append("a look takes %.1f ms, card_start %.0f ms, a card is noticed after %.0f ms" % (look / 1000, start / 1000, t))
    return "; ".join(text)


@test
def card_pulled():
    """the card is pulled out while it is working, and comes back"""
    r = random.Random(9); longest = 0; count = 0
    for silent in False, True:
        c = with_card(); m = c.m; m.part(CardPort).silent = silent; a = c.memory(r.randbytes(0x40000))
        for name in "card_read", "card_write":
            for n in 1, 2, 400, 400:
                c.go((name, 100, a + 4 * r.randrange(2), n)); m.run(r.random() * (.6 if n < 3 else 60)); card = pull(c); e = c.wait(ms=6000)[0]; longest = max(longest, c.us[0]); count += e != 0; assert e in (0, E_NOT_THERE), e
                e = c.calls(("card_read", 0, a, 1), ("card_write", 0, a, 9)); assert e == [E_NOT_THERE] * 2, e; appears(c, 800)
                m.card = card; assert c.call("card_present") == 0; appears(c); assert c.calls(("card_start",), ("card_write", 7, a, 300), ("card_read", 7, a + 0x20000, 100)) == [0] * 3
                assert m.read(a + 0x20000, 51200) == m.read(a, 51200) == card.image[7 * 512:107 * 512]
        assert not m.problems, m.problems[:5]; assert not m.over
    assert longest < 1300000; return "%d of 16 transfers were disturbed, each of them came back after %d ms at most" % (count, longest // 1000)


@test
def card_errors():
    """a checksum error: one more try, with the lower speed; blocks that are always bad; the next command works in any case"""
    c = with_card(); m = c.m; card = m.card; r = m.part(CardPort).r; a = c.memory(random.Random(10).randbytes(0x30000)); before = bytes(card.image); lines = []
    for name in "card_read", "card_write":
        for n in 1, 8, 300: card.fail_next = 1; assert c.calls((name, 50, a, n), ("card_read", 49, a + 0x28000, 1)) == [0, 0]; lines.append("card: %s 50 + %d: error -5" % ("reading" if "read" in name else "writing", n)); assert m.read(a, n * 512) == card.image[50 * 512:(50 + n) * 512]
    assert r[0x18] == 0x2000A02 and card.image[50 * 512:350 * 512] == before[50 * 512:350 * 512]; assert c.call("card_start") == 0 and r[0x18] == 0x2000A01
    card.bad_blocks = {1000}
    for name, at, n in ("card_read", 1000, 1), ("card_read", 990, 20), ("card_write", 1000, 1), ("card_write", 700, 400):
        assert c.calls((name, at, a, n), ("card_read", 900, a, 100), ("card_read", 1001, a, 100), ("card_write", 1001, a, 1)) == [E_BAD_DATA, 0, 0, 0]; lines.append("card: %s %d + %d: error -5" % ("reading" if "read" in name else "writing", at, n))
    c.fine(*lines); return "%d errors" % len(lines)


@test
def card_exchanged():
    """another card comes instead of the first one, faster than anybody can ask"""
    class Other(Exact):
        def command(self, code, arg): answer, data = super().command(code, arg); return [1, 2, 3, 4] if code == 2 and answer else answer, data
    for name, n in ("card_write", 1), ("card_write", 200), ("card_read", 200):
        c = with_card(); m = c.m; a = c.memory(bytes(0x20000)); other = new_card(Other, seed=2); before = bytes(other.image)
        c.go((name, 100, a, n)); m.run(2.5); pull(c); m.card = other; e = c.wait(ms=6000)[0]; assert e == E_NOT_THERE or n == 1 and not e, e        # one sector may already be there
        assert c.calls((name, 100, a, n), ("card_present",)) == [E_NOT_THERE, 0]; assert other.image == before and not other.writes
        appears(c); assert c.calls(("card_start",), ("card_read", 3, a, 1)) == [0, 0] and m.read(a, 512) == before[1536:2048]
        pull(c); m.card = new_card(); m.run(400); assert c.call("card_present") == 0 and c.call("card_read", 3, a, 1) == E_NOT_THERE; appears(c); assert c.calls(("card_start",), ("card_read", 3, a, 1)) == [0, 0] and m.read(a, 512) == m.card.image[1536:2048]
        assert not m.problems, m.problems


@test
def card_together():
    """another thread asks all the time whether the card is there: it never waits, and does not disturb"""
    c = with_card(); m = c.m; a = c.memory(random.Random(11).randbytes(0x40000)); c.go(*[("card_present",), ("sleep_ms", 2)] * 100, box=1); c.go(*[("card_read", 5, a + 0x30000, 1), ("sleep_ms", 5)] * 40, box=2)
    assert c.calls(*[("card_write", 1000, a, 300), ("card_read", 1000, a, 300)] * 3) == [0] * 6; assert not any(c.wait(2)[::2]); r = c.wait(1); t = c.us[::2]; assert r[::2] == [1] * 100 and max(t) < 6000, max(t)
    assert m.read(a, 150000) == m.card.image[512000:662000] and m.read(a + 0x30000, 512) == m.card.image[2560:3072]; c.fine(); return "%d us at most" % max(t)


@test
def card_slow():
    """a card that needs a lot of time after writing, and one that is busy for ever"""
    c = with_card(); m = c.m; a = c.memory(bytes(range(256)) * 200); m.card.busy_ms = 240
    assert c.calls(("card_write", 1, a, 1), ("card_write", 2, a, 1), ("card_write", 3, a, 50), ("card_read", 1, a, 52)) == [0] * 4; c.fine(); t = c.us[:3]; assert all(230000 < x < 260000 for x in t), t
    m.card.busy_ms = 1e6; assert c.call("card_write", 1, a, 1) < 0; t = c.us[0] / 1e6; assert t < 16 and not m.over; m.card.busy = 0; m.card.busy_ms = 2
    appears(c, 4000); m.run(800); appears(c); assert c.calls(("card_start",), ("card_write", 1, a, 5)) == [0, 0]; assert not m.problems, m.problems; return "gives up after %.1f s" % t


@test
def card_bad():
    """something in the slot answers, but never gets ready"""
    class Bad(Exact):
        def command(self, code, arg): self.tries = 0; return super().command(code, arg)
    c = Camera(Port, Strict, card=new_card(Bad)); m = c.m; assert c.calls(("card_present",), ("card_start",)) == [1, E_TIMEOUT]; t = c.us[1] / 1e6; assert t < 3.5
    for _ in range(20): assert c.call("card_present") == 1; m.run(100)
    pull(c); appears(c); m.card = new_card(); appears(c); assert c.call("card_start") == 0; c.fine("card: does not start, error -1"); return "card_start gives up after %.1f s" % t


@test
def card_restart():
    """another program takes over in the middle of a transfer"""
    for name in "card_read", "card_write":
        for n, ms in (1, .2), (1, .4), (400, 1), (400, 20), (400, 45):
            c = with_card(); m = c.m; a = c.memory(bytes(0x40000)); c.go((name, 100, a, n)); m.run(ms); m.write(0, IMAGE); m._start(0); m.run(5); a = c.memory(bytes(1024))
            assert c.calls(("card_start",), ("card_read", 5, a, 2)) == [0, 0] and m.read(a, 1024) == m.card.image[2560:3584]; assert not m.problems, m.problems
    return "10 cases"


# ------------------------------------------------------------------ all of them

@test
def everything():
    """pictures, card and flash chip at the same time, each in a thread of its own"""
    r = random.Random(12); content = bytearray(r.randbytes(0x800000)); c = Camera(Watched, Turning, Port, Strict, flash=content, card=new_card()); m = c.m; new = r.randbytes(0x20000); a = c.memory(new); b = c.memory(bytes(0x40000))
    assert c.calls(("lcd_init",), ("flash_init",), ("card_start",))[1:] == [0, 0]; p, q = c.memory(bytes(BYTES)), c.memory(bytes(BYTES)); n = m.panel.frames
    c.go(*[("card_write", 512, a, 256), ("card_read", 512, b, 256), ("memcmp", a, b, 0x20000)] * 8, box=1); c.go(("flash_erase", 0x100000, 0x10000), ("flash_write", 0x100000, a, 0x10000), *[("flash_read", 0x100000, b + 0x20000, 0x10000), ("memcmp", a, b + 0x20000, 0x10000)] * 8, box=2)
    ms = c.call("play", p, q, 90, 0); consecutive(c, n, 90); assert not any(c.wait(1)) and not any(c.wait(2)); assert m.card.image[0x40000:0x60000] == new and m.flash[0x100000:0x110000] == new[:0x10000] and flash_open(c)
    c.fine(); return "%.1f pictures per s meanwhile" % (90000 / ms)


# ------------------------------------------------------------------ start

def one(f):
    """one test in a process of its own. Returns whether it has passed, and a line about it"""
    global IMAGE, S
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as b: IMAGE = b.read()
    S = make.symbols(NAME); start = time.time()
    try: text = f(); return True, "%-22s ok %6.1f s  %s" % (f.__name__, time.time() - start, text or "")
    except Exception as e:
        lines = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_drivers.py")]
        return False, "%-22s FAILED, line %d: %s: %s" % (f.__name__, lines[-1], type(e).__name__, str(e)[:1500])


if __name__ == "__main__":
    start = time.time(); make.build(NAME, DRIVERS + ["tests/drivers_test.c"]); jobs = [f for f in TESTS if not sys.argv[1:] or any(w in f.__name__ for w in sys.argv[1:])]; failed = 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, f) for f in jobs]): ok, text = r.result(); failed += not ok; print(text, flush=True)
    print("%d of %d tests failed, %.0f s" % (failed, len(jobs), time.time() - start)); sys.exit(failed > 0)
