"""Power, clock, battery and keys in the model of the camera: somebody presses keys, the battery gets empty, cables come and go. input_test.c
carries out the calls and notes what the keys send. Every job is a camera of its own.

    python tests/test_input.py [word ...]           only the jobs with one of these words in their name"""
import concurrent.futures, datetime, functools, itertools, os, random, struct, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.dirname(HERE)]
import machine, make
from machine import Machine, STUB
import parts
from parts import AlwaysOn, Cache, Converter, Flash, Interrupts, Pins, System, Timers
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_R0

NAME = "input_test"
SOURCES = ["src/drivers/%s.c" % n for n in ("reg", "gpio", "power", "rtc", "adc", "keys")] + ["tests/input_test.c"]
KEYS = dict(OK=1, PROJECTOR=2, LEFT=4, RIGHT=8, POWER=16, SHUTTER=32)
EVENTS = dict(PRESS=0x100, CLICK=0x200, HOLD=0x400, REPEAT=0x800, UP=0x1000)
KEY, ALARM, CHARGER, RESTART = range(4)                     # enum start_cause
E_HARDWARE, E_BAD_DATA = -3, -5
Date = datetime.datetime
seconds = lambda n: datetime.timedelta(seconds=n)
symbol = functools.cache(lambda name: next(a for n, a in make.symbols(NAME).items() if n.split(".")[0] == name))
image = functools.cache(lambda: open(os.path.join(HERE, "..", "build", NAME + ".bin"), "rb").read())
garbage = functools.cache(lambda: random.Random(0).randbytes(8 << 20))                          # what is in the RAM after switching on
NEEDED = Timers, Interrupts, Pins, System, AlwaysOn, Converter, Cache, Flash; CYCLES = machine.CYCLES
JOBS = []


def job(*values):
    """the function is a job for each of these values"""
    def add(f): JOBS.extend([(f.__name__, v) for v in values] or [(f.__name__,)]); return f
    return add


def check(right, what=""):
    if not right: raise AssertionError(what() if callable(what) else what)


class Line(Converter):
    """with the noise that was measured (docs/hardware/power.md), resistors that are not exact, and contacts that are just closing"""
    def level(self):
        m = self.m; c = sum(v * m.resistor.get(k, 1) for k, v in self.KEYS.items() if k in m.keys); v = (m.battery + 4095 * c) / (1 + c)
        if m.closing: m.closing -= 1; v = m.random.uniform(m.battery, v)
        return max(1, min(4095, round(m.random.gauss(v, m.noise))))


class Clock(Timers):
    """with 6 instead of 144 MHz everything takes longer, the program and the timers"""
    slower = 1
    def step(self, n): return super().step(n) * self.slower
    def next(self): t = super().next(); return min(t, self.m.cycles + parts.CLOCK // 1000) if t and self.slower > 1 else t
    def tick(self): s = self.m.part(System).r; self.slower = 24 if s[0x5C] & 63 == 2 and s[0x1C] == 0x8000 else 1; machine.CYCLES = CYCLES * self.slower; super().tick()


class Camera(Machine):
    """has just been switched on; the test image is in its flash chip"""
    def __init__(self, *held, usb=0, battery=490, blocks=(), clock=1, seed=1, time=None):
        super().__init__(blocks=(Line, Clock, *blocks))
        self.parts = {a: p for a, p in self.parts.items() if isinstance(p, NEEDED)}             # the others only cost time
        self.random, self.noise, self.resistor, self.closing = random.Random(seed), 6, {}, 0
        self.keys, self.usb, self.battery = set(held), usb, battery
        program = bytearray(image()); struct.pack_into("<I", program, symbol("with_clock"), clock); program += bytes(-len(program) % 32)
        head = struct.pack("<6I8B6I", 0x49495053, 0x30000200, 0x20000000, 0, len(program), 0x30000200 ^ 0x49495053, 16, 3, 0, 1, 1, 0, 1, 0, 0xD0000088, 0xA12B, 0xD000008C, 0x2495, 0xD0000028, 0x8005)
        self.flash[:0x200 + len(program)] = head.ljust(0x200, b"\xFF") + program
        self.write(0, garbage())
        if time: self.battery_part[2] = 0x15; self.turn_counter(time)                           # the clock has been set before
        self.boot()

    def boot(self): super().boot(); self.began = self.ms; self.run(1)

    def part(self, cls):                                                                        # the same as in the model, but it searches only once
        found = self.__dict__.setdefault("found", {}); return found.get(cls) or found.setdefault(cls, super().part(cls))

    def nothing_to_do(self):                                                                    # not before the timers run, see test_kernel.py
        if self.part(Timers).next() is not None: super().nothing_to_do()

    def _take_irq(self):                                                                        # like that of the model, but with "count": 8 times faster
        u, cpsr = self.u, self.u.reg_read(UC_ARM_REG_CPSR)
        if cpsr & 0x80 or not self.part(Interrupts).first(): return
        r0 = u.reg_read(UC_ARM_REG_R0); u.reg_write(UC_ARM_REG_R0, cpsr); u.emu_start(STUB, STUB + 8, count=2)
        u.reg_write(UC_ARM_REG_R0, r0); u.reg_write(UC_ARM_REG_LR, self.pc + 4); self.pc = 0x18

    # --- calls
    def go(self, *calls, box=0):
        at = symbol("boxes") + box * 644
        for i, (name, *v) in enumerate(calls): self.write(at + 4 + i * 20, struct.pack("<5I", symbol(name), *[x & 0xFFFFFFFF for x in (*v, 0, 0)[:2]], 0, 0))
        self.w32(at, len(calls))

    def wait(self, n=1, box=0, ms=5000):
        at = symbol("boxes") + box * 644; self.run(ms, lambda: not self.r32(at)); check(not self.r32(at), lambda: "hangs or is over: %s, %s" % (self.over, self.lines()))
        r = [struct.unpack("<iI", self.read(at + 16 + i * 20, 8)) for i in range(n)]; self.us = [x[1] for x in r]; return [x[0] for x in r]

    def call(self, *call, **more): self.go(call); return self.wait(**more)[0]

    # --- what comes back
    def heard(self):
        """[(ms, event, key)] since the last call"""
        at = symbol("heard"); n = self.r32(at); v = struct.unpack("<%dI" % (2 * n), self.read(at + 4, 8 * n)); self.w32(at, 0)
        return [(t, *[next(n for n, x in names.items() if x & e) for names in (EVENTS, KEYS)]) for t, e in zip(v[::2], v[1::2])]

    def names(self): return ["%s %s" % x[1:] for x in self.heard()]
    def down(self): v = self.call("keys_down"); return {k for k in KEYS if KEYS[k] & v}

    def until_down(self, keys, ms=1500):
        """waits until the camera believes that exactly these keys are down; returns the time"""
        start = self.ms
        while self.down() != set(keys): check(self.ms - start < ms, lambda: "%s instead of %s after %d ms, battery %d" % (self.down(), keys, ms, self.battery)); self.run(4)
        return self.ms - start

    def lines(self): at, text = self.r32(0x7FF000 + 268), self.read(0x7FF000 + 272, 3072); return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    def fine(self):
        check(not self.problems, lambda: self.problems[:5]); check(not self.over, self.over); check(not self.r32(0x7FF008), self.lines)
        i = next(i for i in range(20) if self.call("thread_get_info", i, symbol("dates")) and self.read(self.r32(symbol("dates")), 5) == b"keys\0")
        free = struct.unpack("<6I", self.read(symbol("dates"), 24))[3]; check(free >= 256, "only %d bytes of the stack are left" % free); return free

    # --- clock
    def turn_counter(self, date): self.battery_time += (int((date - Date(2020, 1, 1)).total_seconds() * 32768) - self.part(AlwaysOn).counter()) % (1 << 48)

    def counter(self):
        """what the clock of the always-on part says"""
        v = self.part(AlwaysOn).counter() % (1 << 48); return Date(2020, 1, 1) + seconds((v - (v >> 47 << 48)) / 32768)

    def put(self, d, i=0): at = symbol("dates") + i * 8; self.write(at, struct.pack("<H6B", d.year, d.month, d.day, 99, d.hour, d.minute, d.second)); return at

    def take(self, i=1):
        v = struct.unpack("<H6B", self.read(symbol("dates") + i * 8, 8)); d = Date(*v[:3], *v[4:]); check(v[3] == d.weekday(), "%s is no weekday %d" % (d, v[3])); return d

    def get(self): self.call("rtc_get", symbol("dates") + 8); return self.take()
    def set(self, d): return self.call("rtc_set", self.put(d))

    def pass_time(self, ms, counter=None):
        """lets the kernel and the always-on part believe that so much time has passed"""
        self.w32(symbol("now"), self.r32(symbol("now")) + ms); self.battery_time += int((ms if counter is None else counter) * 32768) // 1000


# ------------------------------------------------------------------ keys

@job(511, 465, 420)
def keys(battery):
    """every key alone"""
    m = Camera(battery=battery, seed=battery); m.run(300); slowest = 0
    for k in list(KEYS) * 3:
        start = m.ms; m.keys = {k}; check(m.run(200, lambda: m.r32(symbol("heard"))), "nothing comes from " + k); slowest = max(slowest, m.ms - start)
        m.run(80); check(m.down() == {k}, m.down); m.keys = set(); m.run(80); check(not m.down(), m.down); n = m.names(); check(n == ["PRESS " + k, "CLICK " + k], n)
    m.fine(); return "all are heard after at most %.0f ms" % slowest


@job(511, 435)
def pairs(battery):
    """two keys at the same time, in every order"""
    m = Camera(battery=battery, seed=battery); m.run(300); times = {}
    for a, b in itertools.permutations(KEYS, 2):
        m.keys = {a}; m.until_down({a}); m.run(20); m.keys = {a, b}
        if (a, b) == ("SHUTTER", "PROJECTOR"): m.run(200); check("SHUTTER" in m.down(), m.down); m.keys = set(); m.until_down({}); m.heard(); continue         # the one that cannot be told from SHUTTER + RIGHT
        times[a, b] = m.until_down({a, b}); m.run(100); check(m.down() == {a, b}, lambda: "%s became %s" % ((a, b), m.down())); m.keys = {b}; m.until_down({b}); m.keys = set(); m.until_down({})
        n = [x.replace("UP", "CLICK") for x in m.names() if "REPEAT" not in x and "HOLD" not in x]; check(n == ["PRESS " + a, "PRESS " + b, "CLICK " + a, "CLICK " + b], lambda: "%s: %s" % ((a, b), n))
    slow = sorted(times.items(), key=lambda x: -x[1]); m.fine(); return "%d pairs, slowest: %s" % (len(times), ", ".join("%s+%s %.0f ms" % (*k, t) for k, t in slow[:3]))


@job(*range(4))
def exactness(seed):
    """other cameras: resistors that differ by up to 2 %"""
    r = random.Random(seed); slowest = 0
    for n in range(4):
        m = Camera(battery=r.choice((420, 450, 490, 511)), seed=seed * 9 + n); m.resistor = {k: r.uniform(.98, 1.02) for k in KEYS}; m.run(300)
        for k in KEYS: m.keys = {k}; slowest = max(slowest, m.until_down({k})); m.run(100); m.keys = set(); m.run(80); e = m.names(); check(e == ["PRESS " + k, "CLICK " + k], lambda: "%s: %s, %s" % (k, e, m.resistor))
    return "4 cameras, slowest key %.0f ms" % slowest


@job()
def bouncing():
    """contacts that open and close many times, and values from the moment when they are closing"""
    m = Camera(); m.run(300); r = random.Random(3)
    for n in range(40):
        k = r.choice(list(KEYS))
        for goal in {k}, set():
            for _ in range(r.randrange(18)): m.keys = r.choice((set(), {k})); m.closing = r.randrange(2); m.run(1)
            m.keys = goal; m.run(r.randrange(70, 120))
        e = m.names(); check(e == ["PRESS " + k, "CLICK " + k], lambda: "%d %s: %s" % (n, k, e))
    m.fine(); return "40 times one press and one click"


@job()
def closing():
    """a key that is just closing while the converter looks: the battery must not seem to be fuller because of that"""
    m = Camera(); m.run(300); r = random.Random(7)
    for n in range(20): m.keys, m.closing = {r.choice(("PROJECTOR", "RIGHT", "LEFT"))}, 1; m.run(60); m.keys = set(); m.run(280); raw = m.call("battery_raw"); check(abs(raw - 490) < 7, "%d instead of 490" % raw)
    m.fine(); return "20 times no difference"


@job()
def quick():
    """from one key to the next without a pause or with a very short one: what was released comes first. After a pause the second key is known as soon as any other"""
    m = Camera(); m.run(300); r = random.Random(4); slowest = 0
    for n in range(35):
        a, b = r.sample(list(KEYS), 2); m.keys = {a}; m.run(90); m.keys = set(); pause = r.choice((0, 15, 25)); m.run(pause); m.keys = {b}; start = m.ms; m.run(1000, lambda: m.r32(symbol("heard")) > 2)
        if pause: slowest = max(slowest, m.ms - start); check(slowest < 75, lambda: "%s after %s only after %.0f ms" % (b, a, slowest))
        m.run(80); m.keys = set(); m.run(90)
        e = [x for x in m.names() if "REPEAT" not in x]; check([x.replace("UP", "CLICK") for x in e] == ["PRESS " + a, "CLICK " + a, "PRESS " + b, "CLICK " + b], lambda: "%s %s: %s" % (a, b, e))
    m.fine(); return "35 times in the right order, after a pause the second one is known after at most %.0f ms" % slowest


@job()
def times():
    """click, hold, repeat"""
    m = Camera(); m.run(300)
    def press(k, ms): m.press(k, ms=ms, after=100); e = m.heard(); check(all(x[2] == k for x in e), e); return [(n, t - e[0][0]) for t, n, _ in e]
    def same(found, right): check([x[0] for x in found] == [x[0] for x in right] and all(b <= a <= b + 25 for (_, a), (_, b) in zip(found, right)), "%s instead of %s" % (found, right))
    for k in KEYS:
        if k in ("LEFT", "RIGHT"):
            e = press(k, 350); check([x[0] for x in e] == ["PRESS", "CLICK"], e)
            same(press(k, 1250)[:-1], [("PRESS", 0)] + [("REPEAT", t) for t in range(400, 1201, 100)]); check(press(k, 600)[-1][0] == "UP", "no UP")
        else:
            e = press(k, 650); check([x[0] for x in e] == ["PRESS", "CLICK"], e); e = press(k, 1200); same(e[:-1], [("PRESS", 0), ("HOLD", 700)]); check(e[-1][0] == "UP" and e[-1][1] < 1260, e)
    m.keys = {"RIGHT"}; m.run(200); m.keys |= {"OK"}; m.run(900); m.keys -= {"OK"}; m.run(200); m.keys = set(); m.run(100); e = m.heard()           # everybody has a time of his own
    check([x[1] for x in e if x[2] == "OK"] == ["PRESS", "HOLD", "UP"] and [x[1] for x in e if x[2] == "RIGHT"] == ["PRESS"] + ["REPEAT"] * 9 + ["UP"], e)
    m.fine(); return "hold after 700 ms, repeat after 400 ms and then every 100 ms"


@job()
def switching_on():
    """the keys that are down from switching on are known early, but they send nothing until they have been released"""
    m = Camera("POWER", "SHUTTER"); m.run(60); check(m.down() == {"POWER", "SHUTTER"} and m.call("now_ms") < 70, m.down); early = m.call("now_ms")
    m.run(1500); check(not m.names()); m.keys = {"POWER"}; m.run(100); check(m.down() == {"POWER"} and not m.names())
    m.press("SHUTTER"); check(m.names() == ["PRESS SHUTTER", "CLICK SHUTTER"]); m.keys = set(); m.run(100); check(not m.names()); m.press("POWER"); check(m.names() == ["PRESS POWER", "CLICK POWER"])
    for k in KEYS: m = Camera(k, battery=425, clock=0); m.run(60); check(m.down() == {k}, m.down); m.run(100); m.keys = set(); m.run(100); check(not m.names()); m.press(k); check(len(m.names()) == 2)
    m.fine(); return "known after less than %d ms, silent until they are released" % early


@job()
def queue_full():
    m = Camera(); m.run(200); m.w32(symbol("deaf"), 1); m.run(30)
    for _ in range(20): m.press("OK", ms=60, after=60)
    m.keys = {"LEFT"}; m.run(600); check(m.down() == {"LEFT"}, "the thread hangs"); m.keys = set(); m.run(60); m.w32(symbol("deaf"), 0); m.run(60); e = m.names(); check(e == ["PRESS OK", "CLICK OK"] * 16, e)
    m.press("RIGHT"); check(m.names() == ["PRESS RIGHT", "CLICK RIGHT"]); m.fine(); return "32 events are kept, the others are lost, nobody waits"


@job("while a program hangs", "from switching on")
def last_resort(how):
    """POWER for 8 seconds"""
    m = Camera(*["POWER"] * (how == "from switching on")); m.run(200) if not m.keys else None; start = m.ms if not m.keys else m.began; m.keys = {"POWER"}; m.call("pin_write", 0x26, 1); check(m.lamp())
    m.run(start + 7700 - m.ms); m.go(("hang", 5000)); m.run(start + 7950 - m.ms); check(m.lamp() and not m.over, "too early"); m.run(200); check(not m.lamp() and not m.over, "nothing happens"); m.run(500); check(not m.over)
    m.keys = set(); m.run(200); check(m.over == "off", m.over); check(not m.problems, m.problems); return "off as soon as POWER is released"


# ------------------------------------------------------------------ battery

@job()
def levels():
    """the first value, and whether the camera has to go off at once"""
    for battery, level, empty in (405, 0, True), (425, 0, False), (445, 1, False), (460, 2, False), (475, 3, False), (495, 4, False):
        m = Camera("POWER", battery=battery, seed=battery); check(m.call("battery_level") == 4 and m.call("battery_raw") == 0 and not m.call("battery_empty"), "it knows something too early")
        m.run(150); check(m.call("battery_level") == level and m.call("battery_empty") == empty and abs(m.call("battery_raw") - battery) < 9, lambda: "%d: %s" % (battery, [m.call("battery_" + x) for x in ("level", "empty", "raw")]))
        if empty: m.usb = 1; check(not m.call("battery_empty"), "empty with a charger"); m.fine()
    return "known after 0.15 s"


@job()
def slowly():
    """the level follows slowly, does not flicker at a limit, and nothing is measured while a key is down"""
    m = Camera(battery=503); m.run(300); seen = [4]
    def look(ms):
        for _ in range(ms // 200): m.run(200); v = m.call("battery_level"); seen.append(v) if v != seen[-1] else None
    m.battery = 470; look(3000); m.battery = 503; look(2000); check(seen == [4], seen)                             # the lamp for a moment
    m.battery = 486; look(7000); check(seen == [4], seen); m.battery = 460; look(7500); check(seen == [4, 3], seen); look(5500); check(seen == [4, 3, 2], seen); m.battery = 468; look(7000); check(seen == [4, 3, 2], seen)
    raw = m.call("battery_raw"); m.battery = 425; m.keys = {"LEFT"}; m.run(500); check(m.call("battery_raw") == raw); m.keys = set(); look(13000); check(seen == [4, 3, 2, 1, 0], seen)
    m.battery = 450; look(6500); check(seen[-1] == 1, seen); m.fine(); return "4 to 0 in steps, and back"


@job()
def fading():
    """the battery goes down while somebody plays"""
    m = Camera(battery=511); m.run(300); r = random.Random(5)
    for n in range(80):
        k = r.choice(list(KEYS)); m.battery -= 1; m.press(k, ms=r.randrange(60, 130), after=60); e = m.names(); check(e == ["PRESS " + k, "CLICK " + k], lambda: "%s at %d: %s" % (k, m.battery, e))
    m.fine(); return "80 keys, battery down to %d" % m.battery


@job()
def charging():
    m = Camera(battery=480); m.run(300); check([m.call("power_charger"), m.call("power_charging")] == [0, 0]); m.usb = 1; seen = []
    for m.battery in 480, 505, 505, 495, 495, 485, 485, 495, 495: m.run(500); seen.append(m.call("power_charging"))
    check(seen == [1, 0, 0, 0, 0, 1, 1, 1, 1], seen); m.battery = 505; m.run(500); m.usb = 0; check(m.call("power_charging") == 0 and m.call("power_charger") == 0); m.battery = 495; m.usb = 1; m.run(500); check(m.call("power_charging") == 1)
    m.fine(); return "full from 500 on, charging again below 490"


class DeadConverter(Line):
    def tick(self): self.end = None


class BadConverter(Line):
    """some conversions never end, others say that they have failed"""
    def tick(self):
        if not self.end or self.m.cycles < self.end: return
        x = self.m.random.random()
        if x < .05: self.end = None; return
        super().tick()
        if x < .1: self.flags |= 0x10 << self.m.random.randrange(2); self.r[8] = self.m.random.randrange(4096) << 4
        elif x < .13: self.flags &= ~0x80; self.r[8] = self.m.random.randrange(4096) << 4


@job()
def bad_converter():
    m = Camera(blocks=[DeadConverter]); m.run(300); m.press("POWER"); check(m.names() == ["PRESS POWER", "CLICK POWER"]); check([m.call("battery_" + x) for x in ("raw", "level", "empty")] == [0, 4, 0])
    m = Camera(blocks=[BadConverter]); m.run(600); check(abs(m.call("battery_raw") - 490) < 6)
    for k in KEYS: m.press(k, ms=250); e = m.names(); check(e == ["PRESS " + k, "CLICK " + k], e)
    m.fine(); return "POWER works without it, errors do no harm"


# ------------------------------------------------------------------ clock

SOME = Date(2027, 5, 17, 9, 30, 12)


@job()
def dates():
    """set and get, also over midnight, February and new year. The calendar itself is tested in dead_clock"""
    r = random.Random(6); m = Camera(); m.run(50)
    special = [Date(2000, 1, 1), Date(2000, 2, 29, 23, 59, 59), Date(2019, 12, 31, 23, 59, 58), Date(2020, 1, 1), Date(2099, 12, 31, 23, 59, 50), Date(2068, 1, 19, 3, 14, 8), Date(2088, 2, 29), Date(2096, 12, 31), Date(2026, 12, 28)]
    for d in special + [Date(2000, 1, 1) + seconds(r.randrange(36525 * 86400)) for _ in range(25)]:
        check(m.set(d) == 0, "%s refused" % d); g = m.get(); check(g == d, "%s became %s" % (d, g)); check(0 <= (m.counter() - d).total_seconds() < .1, lambda: "the counter says %s instead of %s" % (m.counter(), d))
    for d in (2027, 12, 31), (2028, 2, 28), (2027, 2, 28), (2028, 2, 29), (2019, 12, 31), (2031, 4, 30):
        d = Date(*d, 23, 59, 59); m.set(d); m.run(1050); check(m.get() == d + seconds(1), m.get); m.call("rtc_init"); check(m.get() == d + seconds(1), m.get)
    before = m.get()
    for bad in (2027, 2, 29, 0, 0, 0), (2028, 2, 30, 0, 0, 0), (2027, 4, 31, 0, 0, 0), (2027, 0, 1, 0, 0, 0), (2027, 13, 1, 0, 0, 0), (2027, 1, 0, 0, 0, 0), (2027, 1, 1, 24, 0, 0), (2027, 1, 1, 0, 60, 0), (2027, 1, 1, 0, 0, 60), (1999, 12, 31, 0, 0, 0), (2100, 1, 1, 0, 0, 0):
        m.write(symbol("dates"), struct.pack("<H6B", *bad[:3], 0, *bad[3:])); check(m.call("rtc_set", symbol("dates")) == E_BAD_DATA, bad)
    check((m.get() - before).total_seconds() < 2); m.fine(); return "%d dates, 6 changes of day, month and year" % (len(special) + 25)


@job()
def running():
    """the seconds go on evenly and stay with the counter, but the counter is read only once a minute"""
    m = Camera(time=SOME); m.run(50); part = m.part(AlwaysOn); commands = []; write = part.write; part.write = lambda o, v: (commands.append(m.ms) if o == 0x0C else None, write(o, v))
    check(m.call("look_often", 400, 10) in (4, 5, 6)); check(len(commands) < 3, "%d transfers in 4 s" % len(commands)); check(m.call("look_often", 2000, 0) in (1, 2)); quickest = m.us[0] / 2000
    for n in range(300): m.pass_time(777); m.run(7); a, b = m.get(), m.counter(); check(abs((b - a).total_seconds() - .5) < .52, "%s, but the counter says %s" % (a, b))
    check(len(commands) < 20 * 12, "%d transfers" % len(commands))
    for n in range(300): m.pass_time(1500, 1512); check(abs((m.counter() - m.get()).total_seconds() - .5) < 1.2, "drifts away")         # one of the clocks goes wrong by 8 per mille
    m.fine(); return "rtc_get takes %.0f us" % quickest


@job()
def torn():
    """the counter goes on while its bytes are read"""
    m = Camera(time=SOME); m.run(50); n = 0
    for goal in Date(2027, 5, 17, 9, 31, 0), Date(2024, 2, 19, 9, 4, 0), Date(2020, 1, 1, 18, 12, 16), Date(2020, 1, 1, 0, 8, 32), Date(2019, 12, 31, 23, 59, 58), Date(2088, 1, 19, 3, 14, 8):
        for early in range(0, 2500, 100):                                                       # us
            m.turn_counter(goal - datetime.timedelta(microseconds=early)); m.w32(symbol("checked"), m.r32(symbol("now")) - 70000); a, b = m.get(), m.counter(); n += 1; check(-.02 < (b - a).total_seconds() < 1.02, "%s, but the counter says %s" % (a, b))
    m.fine(); return "%d times right" % n


@job()
def restarts():
    """the clock goes on while the camera is off, and starts again after the supply was lost"""
    first = Date(2027, 1, 1, 12); m = Camera("POWER"); m.keys = set(); m.run(50); check(abs((m.get() - first).total_seconds()) < 2, m.get); check(m.battery_part[2] == 0x15 and abs((m.counter() - first).total_seconds()) < 2, m.counter)
    m.set(SOME); m.run(500); m.go(("system_restart",)); m.run(2000); check(m.over == "watchdog"); before = m.counter(); m.boot(); m.run(20); check(0 <= (m.get() - before.replace(microsecond=0)).total_seconds() <= 1, m.get)
    m.go(("power_off",)); m.run(500); check(m.over == "off"); m.battery_time += 7 * 86400 * 32768; m.keys = {"POWER"}; m.boot(); m.run(20); check(0 <= (m.get() - before.replace(microsecond=0) - seconds(7 * 86400)).total_seconds() <= 3, m.get)
    m.battery_part.clear(); m.battery_time = 0x123456789ABC; m.boot(); m.run(20); check(abs((m.get() - first).total_seconds()) < 2, m.get); m.run(3000); m.boot(); m.run(20); check(2 <= (m.get() - first).total_seconds() < 5, m.get)
    m.fine(); return "goes on after a restart and after a week, 1 January 2027 after a loss of the supply"


class DeadAlwaysOn(AlwaysOn):
    """from the time m.dies on it is never ready, or a byte never arrives in its register"""
    def read(self, o):
        v, dead = super().read(o), self.m.ms >= self.m.dies
        return 0 if dead and o == 0x10 and self.m.how == "silent" else v | 0x10 if dead and o == 0x14 and self.r.get(4) == 0 and self.m.how == "stuck" else v


@job("silent", "stuck")
def dead_clock(how):
    """the always-on part does not answer"""
    class Broken(Camera): dies = 0
    Broken.how = how; first = Date(2027, 1, 1, 12); m = Broken(blocks=[DeadAlwaysOn]); start = m.call("now_ms"); check(start < 160, "%d ms until the program goes on" % start); check(m.call("power_start_cause") == RESTART)
    check(abs((m.get() - first).total_seconds()) < 2, m.get); m.run(2000); check(abs((m.get() - first).total_seconds() - 2) < 2, m.get)
    check(m.set(SOME) == E_HARDWARE and m.us[0] < 1000, m.us); m.pass_time(70000); check(0 <= (m.get() - SOME).total_seconds() - 70 < 2 and m.us[0] < 1000, m.get); check(m.call("rtc_alarm_set", m.put(SOME + seconds(73))) == E_HARDWARE)
    check(not m.call("rtc_alarm_rang") & 1); m.run(3500); check(m.call("rtc_alarm_rang") & 1); m.press("OK"); check(m.names() == ["PRESS OK", "CLICK OK"]); lines = [x for x in m.lines() if "always-on" in x]; check(len(lines) == 1, lines); m.fine()
    m.go(("power_off",)); m.run(500); check(m.over == "off")
    Broken.dies = 1e9; m = Broken(blocks=[DeadAlwaysOn], time=SOME); m.run(200); check(abs((m.get() - SOME).total_seconds()) < 2, m.get); m.dies = 0; m.pass_time(61000, 0 if how == "silent" else 61000); d = m.get(); check(abs((d - SOME).total_seconds() - 61) < 2, d); check(m.us[0] < 110000, m.us)
    m.get(); check(m.us[0] < 1000, m.us); m.set(SOME); check(m.call("every_day") == 0, "the calendar is wrong"); m.fine(); return "the camera works without it, start after %d ms; every day from 2000 to 2099 is right" % start


class LazyAlwaysOn(AlwaysOn):
    """nobody has measured how long a transfer takes; here it is so long that other threads get the processor meanwhile"""
    more, longer = parts.CLOCK // 3000, parts.CLOCK // 1000                                      # for a transfer, for storing
    def write(self, o, v):
        ready, slow = self.ready, self.slow; super().write(o, v)
        if self.ready != ready: self.ready += self.more
        if self.slow != slow: self.slow += self.longer


@job()
def two_threads():
    """both use the bus to the always-on part"""
    m = Camera(time=SOME, blocks=[LazyAlwaysOn]); m.run(200); m.go(("quarrel", 0xA8, 8), box=1); check(m.call("quarrel", 0xA9, 8, ms=20000) == 0, "errors"); check(m.wait(box=1, ms=20000) == [0], "errors"); m.run(100)
    check(0 <= (m.counter() - m.get()).total_seconds() < 1.1, lambda: "%s, but the counter says %s" % (m.get(), m.counter())); m.fine(); return "no quarrel, although every transfer takes 0.4 ms"


@job()
def background():
    """a less urgent thread has a number in two spare registers, like the system for its failed starts. Nobody may disturb it in the middle of a transfer, and it may not disturb anybody"""
    class Seen(System):
        def write(self, o, v):
            if o == 0x64 and self.r[o] & 1 and not v & 1: p = self.m.part(AlwaysOn); self.m.cut.append(self.m.cycles < max(p.ready, p.slow))
            super().write(o, v)
    m = Camera("POWER", time=SOME, blocks=[LazyAlwaysOn, Seen]); m.keys = set(); m.run(200); part, n = m.part(AlwaysOn), 0; m.go(("count_starts", 50), box=1)
    while m.r32(symbol("boxes") + 644): m.w32(symbol("checked"), m.r32(symbol("now")) - 70000); a, b = m.get(), m.counter(); n += 1; check(-.02 < (b - a).total_seconds() < 1.02, "%s, but the counter says %s" % (a, b))
    check(m.wait(box=1) == [0], "wrong numbers"); check(n > 20, n); check([m.battery_part[i] for i in (0xA8, 0xA9)] == [49, 206], m.battery_part)
    part.longer = parts.CLOCK // 100                                                            # so the next look at the clock comes 150 ms after the answer "not stored yet"
    for number in 0x40, 0x50: m.go(("always_on_write", number, 0), box=1); check(m.run(50, lambda: part.r[4] == 0), "never slow"); m.go(("hang", 150)); m.wait(); check(m.wait(box=1) == [0], "gives up, although only somebody else has been busy")
    m.fine(); del part.longer
    for early in range(6):                                                                      # a transfer goes over a tick now, so power_off wakes up in the middle of it every second time
        m.cut = []; m.part(AlwaysOn).more = parts.CLOCK // 700; m.go(("count_starts", 9999), box=1); m.run(20 + early); m.go(("power_off",)); m.run(200); check(m.over == "off" and m.cut == [False], "the supply goes in the middle of a transfer: %s %s" % (m.over, m.cut))
        m.keys = {"POWER"}; m.boot(); m.keys = set(); m.run(60)
    m.fine(); return "%d times the time meanwhile, 2 waits of 150 ms, 6 times switched off" % n


# ------------------------------------------------------------------ alarm

@job()
def alarm():
    m = Camera(time=SOME); m.run(50); at, a = symbol("dates") + 16, m.battery_part; get = lambda: m.call("rtc_alarm_get", at) & 1 and m.take(2); rang = lambda: m.call("rtc_alarm_rang") & 1
    check(not get() and not rang()); goal = SOME + seconds(4); check(m.call("rtc_alarm_set", m.put(goal)) == 0 and get() == goal)
    v = int((goal - Date(2020, 1, 1)).total_seconds()) << 15; check([a.get(0x21 + i) for i in range(5)] == [v >> 8 + i * 8 & 255 for i in range(5)] and a[0x50] == 2 and a[0x81] == 0x55 and a[0x82] == 0xAA, a)
    while m.counter() < goal: check(not rang(), "too early"); m.run(50)
    m.run(30); check(rang(), "too late"); check(not rang() and not get(), "again"); check(a[0x50] == 0 and a[0x40] == 0, a)
    for d in SOME, m.get(): check(m.call("rtc_alarm_set", m.put(d)) == E_BAD_DATA)
    far = SOME + seconds(40 * 365 * 86400); check(m.call("rtc_alarm_set", m.put(far)) == 0); m.go(("system_restart",)); m.run(2000); m.boot(); m.run(20); check(get() == far and a[0x50] == 2, "lost by a restart"); check(m.call("rtc_alarm_set", 0) == 0 and not get() and a[0x50] == 0)
    near = m.get() + seconds(60); m.call("rtc_alarm_set", m.put(near)); m.go(("power_off",)); m.run(500); m.battery_time += 90 * 32768; m.keys = {"POWER"}; m.boot(); m.run(20); check(not get() and a[0x50] == 0 and not rang(), "an alarm that is over")
    m.battery_part.clear(); m.boot(); m.run(20); check(not get()); m.fine(); return "rings once, survives switching off"


@job()
def forget():
    """another firmware takes over: it finds no alarm, and a clock that has never been set"""
    m = Camera(time=SOME); m.run(50); a, part, at, wrote = m.battery_part, m.part(AlwaysOn), symbol("dates") + 16, []; ours = lambda: (a[0x50], a[0x40], a[2]); goal = SOME + seconds(3); none = lambda: not m.call("rtc_alarm_get", at) & 1
    m.call("rtc_alarm_set", m.put(goal)); a[0x40] = 2; check(ours() == (2, 2, 0x15) and not none()); m.call("rtc_forget"); check(ours() == (0, 0, 0xA5), ours); check(none(), "the alarm is still there")
    write = part.write; part.write = lambda o, v: (wrote.append(part.r[4]) if o == 0x0C and v & 1 else None, write(o, v))
    check(m.call("rtc_alarm_set", m.put(goal)) < 0 and none(), "takes a new alarm"); check(m.call("rtc_alarm_set", 0) == 0); m.run(4000); check(not m.call("rtc_alarm_rang") & 1, "rings"); m.call("rtc_init")
    m.pass_time(61000); d = m.get(); check(0 <= (m.counter() - d).total_seconds() < 1.1 and d > goal, d); check(not wrote, lambda: "writes %s" % ["%02X" % n for n in wrote])
    d = Date(2031, 3, 4, 5, 6, 7); check(m.set(d) == 0 and m.get() == d, m.get); check(set(wrote) == set(range(0x10, 0x16)), wrote); m.call("rtc_forget"); check(ours() == (0, 0, 0xA5), ours); m.fine()
    m.go(("system_restart",)); m.run(2000); check(m.over == "watchdog" and ours() == (0, 0, 0xA5)); m.boot(); m.run(50); check("the clock has lost the time" in str(m.lines()), m.lines); check(abs((m.get() - Date(2027, 1, 1, 12)).total_seconds()) < 2, m.get)
    check(none() and a[2] == 0x15); check(m.call("rtc_alarm_set", m.put(goal)) == 0 and ours() == (2, 0, 0x15), "not even after the restart"); m.fine(); return "no alarm, no time; nothing writes there until the restart"


@job(1, 0)
def alarm_with_cable(clock):
    """the camera looks switched off but is not: it has to notice the alarm itself"""
    m = Camera(time=SOME, usb=1, clock=clock); m.run(100); goal = SOME + seconds(2)
    if clock: m.call("rtc_alarm_set", m.put(goal))
    else: v = int((goal - Date(2020, 1, 1)).total_seconds()) << 15; m.battery_part.update({0x50: 2, **{0x21 + i: v >> 8 + i * 8 & 255 for i in range(5)}})               # from before; this is the recovery
    m.go(("power_off",)); check(m.run(5000, lambda: m.counter() >= goal) and not m.over, m.over); m.run(600); check(m.over == "watchdog", "sleeps on"); m.boot(); m.run(20); check(m.call("power_start_cause") == ALARM); m.fine(); return "restarted by the alarm"


# ------------------------------------------------------------------ on and off

@job()
def causes():
    cause = lambda m: (m.run(20), m.call("power_start_cause"))[1]
    m = Camera("POWER"); check(cause(m) == KEY); m.keys = set(); m.call("power_init"); check(cause(m) == KEY, "forgotten by the second program"); check(m.part(System).r[0x64] & 0x701 == 0x101, "supply")
    m.boot(); check(cause(m) == RESTART); m.usb = 1; m.boot(); check(cause(m) == RESTART); m.keys = {"POWER"}; m.boot(); check(cause(m) == KEY)                      # the program has been running before
    check(m.r32(0x7FFFFC) == 0x6E757221, "the note is not where all versions expect it"); m = Camera(); check(cause(m) == RESTART); m = Camera(usb=1); check(cause(m) == CHARGER); m.call("power_init"); check(cause(m) == CHARGER)
    m = Camera(usb=1); m.battery_part.update({0x40: 2, 0x50: 2}); m.boot(); check(cause(m) == ALARM); m.call("power_init"); check(cause(m) == ALARM); m.boot(); check(cause(m) == RESTART)
    m.battery_part.update({0x40: 2, 0x50: 0}); m.boot(); check(cause(m) == RESTART); m.battery_part.update({0x40: 4, 0x50: 6}); m.boot(); check(cause(m) == RESTART); m.battery_part.update({0x40: 2, 0x50: 2}); m.keys = {"POWER"}; m.boot(); check(cause(m) == KEY); m.fine()
    return "key, alarm, charger, restart; the second program gets the same answer"


@job()
def analog():
    """the level of the regulator is only changed while bit 4 of the always-on register 3 is 0; for the sensor directly after pin 0x24"""
    m = Camera(); m.battery_part[3] = 0x5F; m.boot(); s, pins, seen = m.part(System), m.part(Pins), []; write, output = s.write, pins.write
    s.write = lambda o, v: (seen.append((v & 15, pins.output(0x24), m.battery_part[3] & 0x10)) if o == 0x50 else None, write(o, v)); m.run(50)
    check(s.r[0x50] & 15 == 0xC and m.battery_part[3] == 0x4F and not pins.output(0x24), "start"); level = s.r[0x50]; seen.clear(); check(m.call("power_analog_on") is not None)
    check(seen == [(0xA, 1, 0)] and s.r[0x50] == level & ~15 | 0xA and pins.output(0x24), seen); m.go(("quarrel", 0xA8, 5), box=1); m.call("quarrel", 0xA9, 5); m.wait(box=1); check(s.r[0x50] & 15 == 0xA and pins.output(0x24))
    m.fine(); m.go(("power_off",)); m.run(200); check(m.over == "off" and not pins.output(0x24)); return "0xC at the start, 0xA together with the pin"


@job()
def off():
    """on battery"""
    for held in False, True:
        m = Camera("POWER"); m.run(100); m.keys = set(); m.run(100); s, pins = m.part(System).r, m.part(Pins)
        for p in range(0x24, 0x28): m.call("pin_write", p, 1); check(pins.output(p))
        if held: m.keys = {"POWER"}
        m.go(("power_off",)); m.run(2000 if held else 5); check(not any(pins.output(p) for p in range(0x24, 0x28)), "not dark")
        if held: check(s[0x64] & 1 and not m.over, "off while POWER is pressed"); [(setattr(m, "keys", k), m.run(7)) for k in (set(), {"POWER"}) * 3]; check(s[0x64] & 1); m.keys = set()
        m.run(100); check(m.over == "off", m.over); check(not m.problems, m.problems); m.keys = {"POWER"}; m.boot(); m.run(20); check(m.call("power_start_cause") == KEY)
    m.keys = set(); m.run(100); m.go(("power_off",)); m.run(200); m.boot(); m.run(20); check(m.call("power_start_cause") == RESTART); m.fine(); return "dark at once, off when POWER has been released"


@job()
def off_with_cable():
    m = Camera(usb=1); m.run(100); m.call("pin_write", 0x26, 1); m.go(("power_off",)); m.run(150); s = m.part(System).r; check(not m.over, m.over); check(not m.lamp())
    check(not s[0x64] & 0x701 and s[0x64] & 0xF0 == 0x40 and s[0x18] == 0x1C and s[0x5C] & 63 == 2 and s[0x1C] == 0x8000 and s[0x10] == 0x17 and s[0x14] == 0xC080 and not s[0x28] & 0x8000, "registers: %s" % {hex(k): hex(v) for k, v in s.items()})
    m.run(1500); check(not m.over, "the watchdog is still on"); m.keys = {"POWER"}; m.run(12); m.keys = set(); m.run(20); check(not m.over, "a short touch"); m.keys = {"POWER"}; start = m.ms; m.run(3000); check(m.over == "watchdog", m.over); wait = m.ms - start
    m.keys = set(); m.boot(); m.run(20); check(m.call("power_start_cause") == KEY, "forgets why"); check(m.call("power_init") is not None and m.call("power_start_cause") == KEY); m.boot(); m.run(20); check(m.call("power_start_cause") == RESTART); m.run(100); m.fine()
    m.go(("power_off",)); m.run(300); check(not m.over); m.usb = 0; m.part(System).tick(); check(m.over == "off", m.over); m.usb = 1; m.boot(); m.run(20); check(m.call("power_start_cause") == CHARGER); return "comes back %.0f ms after the key (in the model), goes off with the cable" % wait


def one(name, *v):
    start = time.process_time()                             # of the processor, others may be busy, too
    try: return True, " ".join(map(str, (name, *v))), globals()[name](*v), time.process_time() - start
    except Exception as e: line = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_input.py")]; return False, " ".join(map(str, (name, *v))), "lines %s, %s: %s" % (line[1:], type(e).__name__, str(e)[:1200]), time.process_time() - start


if __name__ == "__main__":
    start = time.time(); print("%d bytes" % os.path.getsize(make.build(NAME, SOURCES))); jobs = [j for j in JOBS if not sys.argv[1:] or any(w in j[0] for w in sys.argv[1:])]; failed = 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, *j) for j in jobs]):
            ok, name, text, s = r.result(); failed += not ok; print("%s %s (%.1f s): %s" % ("ok    " if ok else "FAILED", name, s, text), flush=True)
    print("%d of %d jobs failed, %.0f s" % (failed, len(jobs), time.time() - start) if failed else "%d jobs, %.0f s" % (len(jobs), time.time() - start)); sys.exit(failed > 0)
