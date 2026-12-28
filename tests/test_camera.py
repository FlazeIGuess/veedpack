"""The camera driver in the model of the camera. The calls are carried out by camera_test.c.

    python tests/test_camera.py [word ...]          only the checks with one of these words in their name

What arrives is compared with the scene in front of the model, see parts_camera.py. Every check is a camera of its own; VP_JOBS of them run at the same time, usually 4.
VP_PICTURES=folder stores some of the pictures there, because numbers do not show everything."""
import collections, colorsys, concurrent.futures, functools, os, random, re, struct, sys, time, traceback
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
import make
from machine import Machine, UC_ARM_REG_LR, UC_ARM_REG_R0
from parts import Block, Cache, Pins, System, CLOCK
from parts_camera import CameraScaler, Processor, Receiver, Sensor, TwoWire, chart, NOWHERE, TINT
from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE

NAME, SOURCES = "camera_test", ["src/drivers/%s.c" % n for n in ("reg", "gpio", "camera")] + ["tests/camera_test.c"]
SUPPLY = ["src/drivers/power.c", "src/drivers/rtc.c"]       # only both together; camera_test.c can do without them
E_NO_MEMORY, E_HARDWARE, E_NOT_THERE, E_BAD_DATA, E_BUSY = -2, -3, -4, -5, -7
CALLS, CALL = 40, 28                                        # like in camera_test.c
BYTES, BAR = 320 * 240 * 2, 30 * 320 * 2                    # a live picture; black above and below the picture of a wide camera
FIELDS = (200, 40, 40), (40, 170, 60), (50, 70, 200), (220, 200, 50), (60, 190, 200), (190, 60, 180), (128, 128, 128)       # of the chart, from left to right
Shot = collections.namedtuple("Shot", "ms n last at data")  # when it came, number of the picture, number of the last complete picture at that moment, address, content
TESTS = []


def test(*cases):
    """the function is a check, once for every case"""
    def add(f): TESTS.extend((f.__name__, x) for x in cases or [()]); return f
    return add


symbols = functools.cache(lambda: make.symbols(NAME))


@functools.cache
def image():
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as f: return f.read()


# ------------------------------------------------------------------ the camera

class Watched(CameraScaler):
    """remembers which picture is where, and tells the camera below which buffer it begins to fill. As long as pictures come nobody has to stop it while it writes"""
    def __init__(self, m): super().__init__(m); self.last = -1; self.late = 0; self.where = {}; self.begins = lambda k, at: None

    def write(self, o, v):
        busy = o == 0 and not v & 1 and any(self.old.get(x, NOWHERE) != NOWHERE for x in self.filling if x) and self.m.part(Processor).running() and self.m.part(TwoWire).sensor.regular
        if busy: self.m.problem("scaler 1: stopped in the middle of a picture")
        super().write(o, v); self.late += o in (0x28, 0x2C, 0x78, 0x7C) and self.r[o] & 1

    def take(self, k):
        at = super().take(k)
        if at != NOWHERE: self.begins(k, at & 0x7FFFFF)
        return at

    def first(self, p, n, at):
        self.last = n; self.where[at & 0x7FFFFF] = n; return super().first(p, n, at)

    def second(self, p, n, strip, at): self.where[at & 0x7FFFFF] = n; super().second(p, n, strip, at)


class Blind(Watched):
    """does not paint the pictures, that saves time if only the numbers matter"""
    def first(self, p, n, at): self.last = n; return True
    def second(self, p, n, strip, at): pass


class Parts(dict):
    """most of the chip is empty: nobody has to ask these parts all the time whether they have something to do"""
    def values(self):
        if not hasattr(self, "busy"): self.busy = [p for p in super().values() if type(p) is not Block]
        return self.busy


class Camera:
    """a camera that runs the test program. got, large: the pictures that arrived there; wrong: what must never happen"""
    def __init__(self, *blocks, light=1.0, scene=None):
        self.m = m = Machine(image(), blocks=(Watched, *blocks)); m.parts = Parts(m.parts); m.brightness, m.scene = light, scene; self.s = s = symbols(); self.scaler = m.part(Watched)
        self.got, self.large, self.wrong, self.mine, self.films, self.writes, self.us, self.width, self.allowed = [], [], [], [], {}, [], [], 960, {}
        cache = m.part(Cache); self.wrote = cache.unit_wrote; cache.unit_wrote = self._wrote; cache.early = False           # the driver forgets a range only after the unit has finished with it
        self.scaler.begins = self._begins
        for name in "got", "drawn", "filmed", "camera_large": m.u.hook_add(UC_HOOK_CODE, getattr(self, "_" + name), None, s[name], s[name])
        m.run(5)

    bar = property(lambda self: BAR if self.width == 1280 else 0)
    sensor = property(lambda self: self.m.part(TwoWire).sensor)
    def time_of(self, n): return (self.sensor.since + n * self.sensor.period()) * 1000 / CLOCK                # ms at which picture n was taken

    def _wrote(self, at, n):
        """allowed is only the memory that the driver has got, and large buffers that somebody has handed in: address and length"""
        at &= 0x7FFFFF; self.writes.append((self.m.ms, at, n)); own = [(a, BYTES) for a in struct.unpack("<4I", self.m.read(self.s["buffers"], 16)) if a]
        if not any(a <= at and at + n <= a + size for a, size in own + list(self.allowed.items())): self.wrong.append("%.1f ms: a unit writes to %X, that belongs to somebody else" % (self.m.ms, at))
        self.wrote(at, n)

    # --- what the test program tells
    def _begins(self, k, at):
        """the unit begins to fill a buffer. Whoever is in camera_picture may just have given his older picture back"""
        if k == 0 and at - self.bar in [a for a, _ in self.mine[:2 - self.m.r32(self.s["asking"])]]: self.wrong.append("%.1f ms: the unit gets a live picture that belongs to somebody" % self.m.ms)
        if k == 1 and at in self.films: self.wrong.append("%.1f ms: the unit gets a large picture that belongs to somebody" % self.m.ms)

    def _same(self):
        for at, data in self.mine:
            if self.m.read(at, BYTES) != data: self.wrong.append("%.1f ms: the picture at %X has changed" % (self.m.ms, at))
        for at, data in self.films.items():
            if self.m.read(at, len(data)) != data: self.wrong.append("%.1f ms: the large picture at %X has changed" % (self.m.ms, at))

    def _got(self, u, *_):
        at = u.reg_read(UC_ARM_REG_R0); self._same()
        if not at: self.got.append(None); return
        data = self.m.read(at, BYTES); self.got.append(Shot(self.m.ms, self.scaler.where.get(at + self.bar), self.scaler.last, at, data)); self.mine = [(at, data), *self.mine[:1]]

    def _drawn(self, u, *_): at = u.reg_read(UC_ARM_REG_R0); assert self.mine[0][0] == at; self.mine[0] = at, self.m.read(at, BYTES)

    def _filmed(self, u, *_):
        at = u.reg_read(UC_ARM_REG_R0)
        if not at: self.large.append(None); return
        data = self.m.read(at, self.width * 1080); self.large.append(Shot(self.m.ms, self.scaler.where.get(at), self.scaler.last, at, data)); self.films[at] = data

    def _camera_large(self, u, *_): at = u.reg_read(UC_ARM_REG_R0); self.films.pop(at, None); self.allowed[at] = self.width * 1080

    # --- calls
    def go(self, *calls, box=0):
        """lets one of the two threads work: calls = (function, up to 4 numbers)"""
        at = self.s["boxes"] + box * (4 + CALLS * CALL); assert len(calls) <= CALLS
        for i, (name, *v) in enumerate(calls): self.m.write(at + 4 + i * CALL, struct.pack("<7I", self.s[name], *[int(x) & 0xFFFFFFFF for x in v + [0] * (4 - len(v))], 0, 0))
        self.m.w32(at, len(calls))

    def wait(self, box=0, ms=60000):
        """until this thread is ready; returns its results. self.us = how long the calls have taken"""
        at = self.s["boxes"] + box * (4 + CALLS * CALL); count = self.m.r32(at)
        assert self.m.run(ms, until=lambda: not self.m.r32(at)), "hangs or is over: %s, log: %s" % (self.m.over, self.log())
        r = [struct.unpack("<iI", self.m.read(at + 4 + i * CALL + 20, 8)) for i in range(count)]; self.us = [x[1] for x in r]; return [x[0] for x in r]

    def calls(self, *calls, box=0): self.go(*calls, box=box); return self.wait(box)
    def call(self, name, *v, box=0): return self.calls((name, *v), box=box)[0]
    def run(self, ms): self.m.run(ms)

    def start(self, width=960): self.width = width; self.mine = []; r = self.call("camera_start", width); assert r == 0, (r, self.m.problems, self.log())
    def stop(self): self.call("camera_stop"); self.mine = []; self.films = {}; self.allowed = {}
    def info(self): at = self.memory(32); self.call("camera_get_info", at); r = struct.unpack("<8I", self.m.read(at, 32)); self.call("mem_free", at); return collections.namedtuple("Info", "pictures lost large lines gain red blue brightness")(*r)
    def memory(self, n): at = self.call("mem_alloc", n); assert at > 0; return at

    def log(self):
        at, text = self.m.r32(0x7FF000 + 268), self.m.read(0x7FF000 + 272, 3072); return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    def fine(self, *lines):
        """nothing has happened that the real parts would not accept, nobody has lost a picture that belongs to him, and the log contains exactly these lines (parts of them)"""
        assert not self.m.problems, self.m.problems[:5]
        assert not self.wrong, self.wrong[:5]
        assert not self.m.over, self.m.over
        log = self.log(); assert len(log) == len(lines) and all(l in x for l, x in zip(lines, log)), "log: %s" % log


# ------------------------------------------------------------------ pictures

def rgb(data): a = np.frombuffer(data, "<u2").reshape(240, 320).astype(int); return np.stack([(a >> 11) * 255 / 31, (a >> 5 & 63) * 255 / 63, (a & 31) * 255 / 31], -1)


def rgb_large(data, width):
    """from "4:2:0 in lines": brightness of a line, Cb Cr Cb Cr ... for both lines, brightness of the next line"""
    a = np.frombuffer(data, np.uint8).reshape(360, 3, width).astype(float); y = a[:, (0, 2)].reshape(720, width); b, r = [np.repeat(np.repeat(a[:, 1, k::2] - 128, 2, 0), 2, 1) for k in (0, 1)]
    return np.clip(np.stack([y + 1.402 * r, y - .344 * b - .714 * r, y + 1.772 * b], -1), 0, 255)


def store(name, a):
    if os.environ.get("VP_PICTURES"): from PIL import Image; os.makedirs(os.environ["VP_PICTURES"], exist_ok=True); Image.fromarray(np.asarray(a).astype(np.uint8)).save(os.path.join(os.environ["VP_PICTURES"], name + ".png"))


def view(width): return (width - 1280) // -2, width / 320, width == 1280 and 30      # of a live picture: column of the scene at its left side, dots of the scene in one dot, black lines above


def measure(a, left=0, size=1, top=0):
    """the average colours of the seven fields and of the wall, and the column of the scene that is the middle of the white square"""
    part = lambda x0, x1, y0, y1: a[int(top + y0 / size + 1):int(top + y1 / size), int((x0 - left) / size + 1):int((x1 - left) / size)].reshape(-1, 3).mean(0)
    line = a[int(top + 110 / size):int(top + 170 / size)].min(-1).mean(0); bright = np.nonzero(line > 220)[0]
    return [part(180 + 134 * i + 8, 290 + 134 * i - 8, 430, 650) for i in range(7)], part(600, 700, 260, 380), left + (bright.mean() + .5) * size if len(bright) else None


def right(a, ms, *where, grey=8.5):
    """is this the chart, taken at this time? Its fields have the right colours, grey is grey (one step of red and blue is 8.2), the white square is in its place"""
    fields, wall, square = measure(a, *where); hue = lambda c: colorsys.rgb_to_hsv(*[x / 255 for x in c])
    for want, c in zip(FIELDS[:6], fields):
        (h, s, _), (h2, s2, _) = hue(want), hue(c); assert abs((h2 - h + .5) % 1 - .5) < 15 / 360 and s2 > .5 * s, "%s has become %s" % (want, c.round())
    for c in fields[6], wall: assert max(c) - min(c) <= grey and 60 < c[1] < 220, "grey has become %s" % c.round()
    x = 200 + int(800 * abs(2 * (ms / 2000 % 1) - 1)) + 60; assert square and abs(square - x) <= 4, "white square at %s instead of %s" % (square, x)


# ------------------------------------------------------------------ live picture

@test((960,), (1280,))
def live(width):
    """from the start on 25 pictures per second, all of them, the newest first"""
    c = Camera(); c.go(("look", 60), box=1); c.start(width); start = c.us[0] / 1000; begin = c.m.ms - start; c.wait(1); first = c.got[0].ms - begin; numbers = [s.n for s in c.got]
    assert numbers == list(range(numbers[0], numbers[0] + 60)), numbers
    late = max(s.ms - c.time_of(s.n) for s in c.got); assert late < 41, late
    seconds = (c.got[-1].ms - c.got[0].ms) / 1000; assert abs(59 / seconds - 25) < .1, seconds
    for s in c.got[:3] + c.got[3::8]:
        a = rgb(s.data); right(a, c.time_of(s.n), *view(width), grey=8.5 if s.n > numbers[0] + 36 else 25)
        if width == 1280: assert not a[:30].any() and not a[210:].any() and a[30:210].any((1, 2)).all()
    store("live %d first" % width, rgb(c.got[0].data)); store("live %d" % width, rgb(c.got[-1].data)); i = c.info(); c.fine(); assert i.pictures >= 60 and i.lost <= 2 and not i.large, i
    return "camera_start %.0f ms, first picture after %.0f ms, %.2f per second, each %.1f ms after its first line; %s" % (start, first, 59 / seconds, late, " ".join("%s=%d" % x for x in i._asdict().items()))


@test(("slow",), ("draw", 960), ("draw", 1280), ("deaf",))
def caller(kind, width=960):
    """a picture stays as it is as long as it belongs to the caller. If he is slow, he gets the newest one"""
    c = Camera(); c.start(width)
    if kind == "deaf": c.call("others_block", 4000)                                       # interrupts are off for up to 4 ms, longer than between two pictures
    c.go(("look", 16 if kind == "slow" else 40, 125 if kind == "slow" else 7, 0xF81F if kind == "draw" else 0), box=1)
    if kind == "deaf": [(c.run(150 + k), c.call("no_interrupts", us)) for k, us in enumerate((50000, 95000, 95000, 95000))]           # and sometimes for more than a whole picture
    c.wait(1); numbers = [s.n for s in c.got]; steps = np.diff(numbers); old = sum(s.last != s.n for s in c.got); i = c.info(); c.fine()
    if kind == "slow": assert set(steps) <= {3, 4} and old <= 1, (numbers, old)
    elif kind == "draw": assert set(steps) == {1}, numbers
    else: assert min(steps) > 0 and np.mean(steps == 1) > .7, numbers
    assert c.scaler.late > 2 if kind == "deaf" else not c.scaler.late, c.scaler.late
    for s in c.got[2::5]:
        a = rgb(s.data); right(a, c.time_of(s.n), *view(width), grey=25)
        if width == 1280: assert not a[:30].any() and not a[210:].any()
    return "%d pictures of %d, none has changed; %d were not the newest; lost=%d; %d addresses came too late for the unit" % (len(numbers), numbers[-1] - numbers[0] + 1, old, i.lost, c.scaler.late)


# ------------------------------------------------------------------ exposure, white balance

class Flaky(TwoWire):
    """now and then the sensor does not listen to a pair, sometimes not at all for a while"""
    count = 0
    def pair(self, refused=False):
        s = self.sensor.since is not None; self.count += s
        if s and self.count % 40 > 25 or self.count % 7 == 3: super().pair(True)
        else: super().pair(refused)


def levels(c):
    """what really happens: for every picture its time, average brightness of the raw dots in the middle (0 ... 255), lines and gain"""
    out = []; p = c.m.part(Processor); end = p.at_end
    def look(n): b = p.raw(n, np.arange(100, 630, 30), np.arange(170, 1120, 30)).mean((0, 1)) @ np.array([.30, .59, .11]) * 255; out.append((c.time_of(n), b, *c.sensor.values[0][1:])); end(n)
    p.at_end = look; return out


class Late(Processor):
    """a new window works only on the picture after the next one"""
    at_once = ()                                            # results that belong to the new window nevertheless
    window = None
    def at_white(self, n):
        now = self.r.get(0x19C), self.r.get(0x1A0); super().at_white(n); new = {o: self.r[o] for o in self.at_once if o in self.r}
        self.r[0x19C], self.r[0x1A0] = self.window or now; super().at_white(n); self.r[0x19C], self.r[0x1A0] = self.window = now; self.r.update(new)


class LateSums(Late): at_once = 0x354,                      # the number of dots


@test((1, 20, 1), (1, 1 / 30, 1), (1 / 30, 20, 1 / 30), (20, 60, 3), (1 / 2, 1 / 3, 1 / 8), (Flaky, 1, 6, 1 / 2), (Late, 1, 6, 1 / 2), (LateSums, 1, 6, 1 / 2))
def exposure(*lights):
    """sudden changes of the light: settles within 1.5 seconds without swinging, and stays there. On a flaky bus only a part of a new exposure may arrive, then one step is wrong"""
    flaky = lights[0] is Flaky; blocks = [x for x in lights if type(x) is type]; lights = lights[len(blocks):]; c = Camera(Blind, *blocks, light=lights[0], scene=lambda ms: chart(0)); seen = levels(c); c.go(("look", 1), box=1); c.start(); begin = c.m.ms; report = []
    for step, light in enumerate(lights):
        if step: c.m.brightness = light; begin = c.m.ms
        k = len(seen); c.run(2200 + 1500 * flaky); part = [x for x in seen[k:] if x[0] >= begin]; total = [n * g for _, _, n, g in part]; last = part[-1]
        limit = last[2:] in ((746, 10), (7, 1)); assert limit or abs(last[1] - 70) < 11, last
        done = next(i for i in range(len(part)) if all(x[2:] == last[2:] for x in part[i:])); ms = part[done][0] - begin if done else 0; assert ms < 1500 + 1500 * flaky, ("too slow", ms)
        way = np.array(total[:done + 1]); up = way[-1] > way[0]; assert flaky or (np.diff(way) * (1 if up else -1) >= -.02 * way[:-1]).all(), ("swings", way)
        for _, _, n, g in part: assert flaky or n in (188, 375, 563, 746) or 7 <= n < 188 and g == 1, (n, g)
        report.append("%.3g: %s%d x %.3g after %d ms" % (light, "limit " if limit else "", last[2], last[3], ms))
    c.wait(1); first = c.got[0].ms; i = c.info(); c.fine(); assert i.lines == last[2] and abs(i.gain / 64 - last[3]) < .01 and abs(i.brightness - last[1]) < 12, (i, last)
    return "; ".join(report)


class Lamp(Processor):
    """the light of a lamp goes down to 0 and comes back twice in every period of the mains. Each line is exposed a little later than the one above it, so the picture gets stripes.
    seen: lines of the exposure and strength of the stripes in % for every picture"""
    hz = 50
    def __init__(self, m): super().__init__(m); self.seen = []

    def raw(self, n, rows, columns):
        a = super().raw(n, rows, columns); s = self.m.part(TwoWire).sensor; time = s.values[0][1] * s.line() / CLOCK; end = (s.since + n * s.period() + np.asarray(rows) * s.line()) / CLOCK
        return a * (1 + np.sinc(2 * self.hz * time) * np.cos(4 * np.pi * self.hz * (end - time / 2)))[:, None, None]

    def at_cells(self, n):
        super().at_cells(n); a = self.raw(n, np.arange(720), [640])[:, 0, 1]; self.seen.append((self.m.part(TwoWire).sensor.values[0][1], 100 * (a.max() - a.min()) / (a.max() + a.min())))

    def stripes(self): r = [x[1] for x in self.seen]; self.seen = []; return r


@test((50, 188, 375, 563, 746), (60, 156, 313, 469, 625))
def mains(hz, *steps):
    """no stripes under a lamp, from the first picture on and with every length of the exposure. Other mains while the camera runs: right after half a second, although the brightness was right before.
    The choice stays in force for the next start, and a new one before a start counts from the first picture on"""
    grey = np.full((720, 1280, 3), 128, np.uint8); other = 110 - hz; c = Camera(Blind, Lamp, scene=lambda ms: grey); p = c.m.part(Lamp); p.hz = hz
    c.call("camera_mains", hz if hz == 60 else 0); c.m.brightness = 10; c.start()                # whatever is not 60 means 50
    for light in 10, 5, 1.3, .3, 1: c.m.brightness = light; c.run(1300)
    used = {x[0] for x in p.seen}; worst = max(p.stripes()); assert used == set(steps) and worst < .6, (used, worst)
    p.hz = other; c.run(400); wrong = min(p.stripes()[1:]); c.call("camera_mains", other); c.run(1000); r = p.stripes(); late = sum(x > .6 for x in r); assert wrong > 5 and late <= 12 and max(r[late:]) < .6, (wrong, r)
    c.stop(); c.start(); c.run(400); c.stop(); p.hz = hz; c.call("camera_mains", hz); c.start(); c.run(400); r = p.stripes(); c.fine(); assert len(r) > 18 and max(r) < .6, r
    return "stripes at most %.2f %%; with the wrong mains %.1f %%, after the change %d pictures with stripes; next starts %.2f %%" % (worst, wrong, late, max(r))


@test(("lamp", 1, 1.21, 1, .95), ("sky", 1, .75, 1, 1.3), ("green", 1, .92, 1, .92), ("outside", 12, .75, 1, 1.3), ("inside", 1 / 5, 1.21, 1, .95))
def light(name, much, *colour):
    """light of another colour: after some seconds the gains are what grey needs there, sooner if the brightness has changed, too; and again after the next start in the old light"""
    table = (np.arange(256) * np.array(colour)[:, None] ** (1 / 2.2) * .85).clip(0, 255).astype(np.uint8); report = []; c = Camera(Blind, light=min(1 / much, 1)); c.start(); c.run(1500)
    other = functools.lru_cache(2)(lambda ms: np.stack([table[k][chart(ms)[..., k]] for k in range(3)], -1))
    def off(title, k=(1, 1, 1)):
        p = c.m.part(Processor); store("light %s %s" % (name, title), p.picture(p.done, 320, 240)); i = c.info(); return 100 * max(abs(i.red / 64 * k[0] * TINT[0] - 1), abs(i.blue / 64 * k[2] * TINT[2] - 1))
    before = off("before"); c.m.scene = other; c.m.brightness *= much; c.run(120); report.append(off("changed", colour))
    for ms in 1700, 1200, 3000: c.run(ms); report.append(off("after", colour))
    i = c.info(); c.stop(); c.m.scene = lambda ms: chart(ms); c.start(); c.run(1500); again = off("again"); c.fine()
    assert before < 4 and report[0] > 7 and report[1] < (100 if much == 1 else 9) and report[2] < 12 and report[3] < 9 and again < 4, (before, report, again)
    return "gains wrong by %.0f %%, new light %s %% after 0.1 1.8 3 6 s, red %d blue %d; new start %.0f %%" % (before, " ".join("%.0f" % x for x in report), i.red, i.blue, again)


# A real desk under a lamp, measured twice on the camera: raw red, green, blue x 10 of 12 x 9 windows of 80 x 80 dots. In the first scene half of the picture is an orange dish, lines 6 and 7 begin with
# white paper. In the second one there are a white cup (left, lines 4 to 6), a white table cloth (lines 7 and 8, below it is cut off) and a red wall (lines 4 and 5)
DESKS = [np.array(x.split(), float).reshape(9, 12, 3) for x in ("""
47 43 27   69 61 36   70 64 36   61 52 30   62 54 31   75 69 38   94 91 50   113 113 63   127 135 76   141 157 89   143 165 97   132 158 96
54 52 32   100 101 56   148 151 77   99 97 50   71 59 32   83 74 40   143 141 73   200 205 103   197 208 108   209 232 124   198 229 126   171 202 117
51 48 29   85 85 47   114 107 56   142 148 73   71 53 29   96 79 40   177 171 83   268 272 130   323 342 164   312 343 170   255 292 151   203 237 130
47 41 25   87 87 47   119 108 55   154 160 78   80 56 29   112 86 42   289 278 127   426 432 195   438 457 209   358 383 183   272 300 149   222 250 130
58 51 30   120 126 66   142 138 69   186 178 82   440 364 135   721 589 218   1020 857 335   1076 899 363   995 822 322   909 751 301   769 646 266   685 599 255
516 563 282   428 491 235   812 814 351   1450 1163 434   1344 930 317   1181 758 253   1142 733 242   1167 745 246   1077 699 237   901 600 213   760 528 197   644 468 183
975 982 472   1499 1256 526   2318 1787 687   2511 2131 770   2346 2074 718   2119 1860 634   1955 1614 548   2092 1654 690   2048 1775 994   1014 752 274   825 614 232   684 516 202
1869 1530 635   1856 1441 589   2072 1528 593   2399 1802 670   2465 1920 691   2503 1973 700   2549 2045 713   2550 1998 698   2499 1816 643   2127 1527 555   1780 1324 500   1483 1146 447
1694 1508 634   2369 2008 825   2269 1795 723   2324 1741 682   2432 1756 663   2477 1755 649   2470 1757 644   2369 1670 614   2217 1572 588   2002 1455 556   1779 1350 528   1539 1225 486""", """
139 129 74   154 142 78   159 138 75   157 144 74   152 135 70   240 208 101   301 254 123   231 212 109   171 154 83   138 127 72   131 116 69   85 64 42
150 132 76   145 126 69   207 176 90   340 300 142   248 218 103   214 196 97   332 298 141   318 309 157   385 369 210   193 187 100   125 104 60   93 68 43
684 820 438   392 430 223   163 110 59   371 322 148   322 272 125   214 172 81   282 254 118   367 354 167   436 410 191   214 224 113   167 143 75   101 74 44
1064 1328 710   610 724 370   172 119 62   197 139 68   202 144 70   206 140 68   223 183 86   320 304 142   383 351 160   216 222 107   124 88 47   105 77 43
1091 1361 704   668 793 402   177 128 65   196 135 67   206 144 70   214 150 72   247 200 93   399 404 180   466 469 208   414 446 205   138 104 53   128 101 54
843 1053 542   593 684 342   491 491 228   577 578 258   679 675 296   789 781 336   819 828 353   849 988 414   1145 1307 597   680 782 340   680 719 324   595 639 298
520 612 316   713 794 385   993 1077 501   1339 1425 631   1683 1756 771   1987 2038 957   1807 1871 813   1124 1379 591   1104 1380 622   1063 1247 528   1369 1461 640   1217 1316 588
1102 1245 624   1542 1710 866   1885 2056 964   2265 2385 1151   2496 2526 1347   2546 2548 1552   2549 2549 1638   2547 2548 1679   2543 2546 1557   2505 2527 1401   2314 2413 1172   2032 2154 988
1431 1650 842   1765 1998 1001   2225 2409 1225   2466 2537 1409   2548 2550 1617   2550 2550 1787   2550 2550 1879   2550 2550 1874   2549 2550 1781   2549 2550 1609   2500 2529 1462   2362 2435 1253""")]


@functools.cache
def desk(k, first=0):
    a = DESKS[k][first:] / np.array(TINT); a = np.repeat(a, 720 // len(a), 0)[:720]; return np.repeat(np.pad(255 * (a / a.max()) ** (1 / 2.2), ((0, 0), (2, 2), (0, 0)), "edge"), 80, 1).astype(np.uint8)


@test((0, (67, 72), (125, 135), (6, 0)), (1, (70, 78), (128, 142), (5, 0)), (1, (70, 78), (128, 142), (5, 0), Late), (1, (70, 78), (128, 142), (5, 0), LateSums))
def lamp(k, red, blue, white, *blocks):
    """a real scene: the gains become what its white things need (measured on the camera), whatever else is in the picture"""
    c = Camera(Blind, *blocks, scene=lambda ms: desk(k)); p = c.m.part(Processor); c.start(); c.run(900); early = c.info(); c.run(3000); i = c.info(); picture = p.picture(p.done, 320, 240); store("desk %d" % k, picture); y, x = white
    paper = picture[y * 80 // 3 + 3:(y + 1) * 80 // 3 - 2, x * 80 // 3 + 3:(x + 1) * 80 // 3 - 2].reshape(-1, 3).mean(0); c.run(2000); later = c.info(); c.fine()
    assert red[0] <= i.red <= red[1] and blue[0] <= i.blue <= blue[1], i; assert abs(early.red / i.red - 1) < .1 and abs(early.blue / i.blue - 1) < .1, (early, i); assert max(abs(later.red - i.red), abs(later.blue - i.blue)) <= 1, (i, later)
    return "red %d blue %d, after one second %d and %d; what is white becomes %s" % (i.red, i.blue, early.red, early.blue, paper.round().astype(int))


class Paper(Processor):
    """every second small window shows paper so bright that its green is cut off: 255 instead of 275"""
    def at_white(self, n):
        super().at_white(n)
        if n & 1 and self.r.get(0x354, 1 << 20) <= 3600: self.r.update({o: self.r[0x354] * v for o, v in ((0x348, 217), (0x34C, 255), (0x350, 141))})


@test(("dish", 74, 130), ("green wall", 74, 130), ("bright paper", 81, 125))
def misleading(what, red, blue):
    """only an orange dish or only a green wall: nobody believes that it is grey, the gains stay near those of a normal room. Bright paper that has lost its colour does not count, the grey around it does"""
    a = desk(0, 8) if what == "dish" else np.full((720, 1280, 3), (100, 136, 101) if what == "green wall" else 128, np.uint8); c = Camera(Blind, *[Paper] * (what == "bright paper"), scene=lambda ms: a)
    p = c.m.part(Processor); c.start(); c.run(4500); i = c.info(); store(what, p.picture(p.done, 320, 240)); c.fine(); assert abs(i.red - red) <= 2 and abs(i.blue - blue) <= 3, i; return "red %d blue %d" % (i.red, i.blue)


@test()
def curves():
    """gamma is sRGB as exactly as the table allows; the brightness curve changes nothing as long as nobody has tuned it"""
    c = Camera(); c.start(); p = c.m.part(Processor); x = np.arange(1024) / 1023; want = np.where(x <= .0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - .055) * 255; off = abs(p.curve() - want); c.fine()
    assert off[64:].max() <= 1.01 and off.max() < 12 and np.mean(off > 1.01) < .03, (off.max(), off[64:].max()); y = np.frombuffer(struct.pack("<64I", *[p.tables[14][i] for i in range(64)]), np.uint8); assert (y == np.arange(256)).all()
    return "largest difference to sRGB %.2f of 255, below 6 %% light %.1f" % (off[64:].max(), off[:64].max())


class Breaks(Processor):
    """every 12th picture is broken off: nobody hears of it, and its half is also in the sums of the next one. A guess, on the camera nobody has looked"""
    def at_white(self, n):
        if n % 12 == 0 and self.since_run > 2: return
        super().at_white(n)
        if n % 12 == 1 and self.since_run > 3: self.r.update({o: self.r[o] * 3 // 2 for o in (0x348, 0x34C, 0x350)})

    def at_end(self, n): n % 12 == 0 and self.since_run > 2 or super().at_end(n)


@test()
def broken():
    """the sums of one and a half pictures do not change the exposure"""
    c = Camera(Blind, Breaks); c.start(); c.run(1500); begin = c.info(); seen = levels(c); c.run(5000); i = c.info(); c.fine(); assert {x[2:] for x in seen} == {seen[0][2:]} and i[3:5] == begin[3:5], ({x[2:] for x in seen}, begin, i)
    return "10 broken pictures, always %d lines and gain %.3g" % seen[0][2:]


# ------------------------------------------------------------------ large pictures

@test((960,), (1280,))
def photo(width):
    """a single large picture while the live picture runs; nothing else is written"""
    c = Camera(); c.width = width; n = width * 1080; assert c.call("camera_large", 0) == E_NOT_THERE; c.start(width); c.go(("look", 25), box=1); c.run(300); a, b = c.memory(n), c.memory(n); assert not (a | b) & 31
    assert c.call("camera_large", a + 16) == E_BAD_DATA; begin = c.m.ms; r = c.calls(("camera_large", a), ("camera_large", b), ("camera_large", a), ("camera_large_ready", 1000)); ms = c.m.ms - begin; assert r == [0, 0, E_BUSY, a], r
    c.go(("filmed", a)); c.wait(); assert c.calls(("camera_large_ready", 1000), ("camera_large_ready", 0), ("camera_large_ready", 100)) == [b, 0, 0]; assert c.scaler.where[b] == c.large[0].n + 1
    c.films = {}; k = len(c.writes); c.m.write(a, b"\x5A" * n); c.m.write(b, b"\xA5" * n); c.run(250); assert c.m.read(a, n) == b"\x5A" * n and c.m.read(b, n) == b"\xA5" * n; assert all(x[2] <= BYTES for x in c.writes[k:])
    s = c.large[0]; picture = rgb_large(s.data, width); store("photo %d" % width, picture); right(picture, c.time_of(s.n), view(width)[0], grey=25); c.wait(1); assert set(np.diff([x.n for x in c.got])) == {1}; i = c.info(); assert i.large == 2, i; c.fine()
    return "ready after %.0f ms, %d bytes" % (ms, n)


@test((960, 15), (1280, 25))
def film(width, work):
    """two seconds with two buffers and all 25 pictures per second, while somebody looks at the live picture"""
    c = Camera(); c.start(width); a, b = c.memory(width * 1080), c.memory(width * 1080); c.go(("look", 60), box=1); c.run(320); k = len(c.got); c.call("film", a, b, 50, work); numbers = [s.n for s in c.large]
    assert numbers == list(range(numbers[0], numbers[0] + 50)), numbers
    for s in c.large[::3] + c.large[-1:]: right(rgb_large(s.data, width), c.time_of(s.n), view(width)[0], grey=25)
    late = max(s.ms - c.time_of(s.n) for s in c.large); store("film %d" % width, rgb_large(c.large[-1].data, width)); c.wait(1); assert set(np.diff([s.n for s in c.got])) == {1}; i = c.info(); assert i.large in (50, 51, 52), i; c.fine()
    seconds = (c.large[-1].ms - c.large[0].ms) / 1000; assert abs(49 / seconds - 25) < .1 and not c.scaler.late, (seconds, c.scaler.late); return "50 pictures without a gap, %.2f per second, each %.1f ms after its first line; %d ms of work for each" % (49 / seconds, late, work)


# ------------------------------------------------------------------ zoom

def stripes(ms):
    """above vertical, below horizontal stripes, 32 dots wide"""
    if not hasattr(stripes, "a"): a = np.full((720, 1280, 3), 40, np.uint8); a[:360, np.arange(1280) // 32 % 2 == 1] = 200; a[360:][np.arange(360, 720) // 32 % 2 == 1] = 200; stripes.a = a
    return stripes.a


def edges(line): b = line > (line.min() + line.max()) / 2; return np.nonzero(b[1:] != b[:-1])[0] + 1.0


def magnified(data, width):
    """zoom in percent, and how far the lines are away from where they have to be, in dots of the scene"""
    left, ratio, top = view(width); a = rgb(data)[..., 1]; h = 720 / ratio; top = int(top); a = a[top:top + int(h)]; far = 0
    x, y = edges(a[int(h) // 4]), h / 2 + edges(a[int(h) // 2 + 1:, 160]) + 1; z = 100 * ratio * (x[-1] - x[0]) / (32 * (len(x) - 1))
    for e, middle, center in (x, 160, 640), (y, h / 2, 360): at = center + (e - middle) * ratio * 100 / z; far = max(far, abs(at - np.round(at / 32) * 32).max())
    return z, far


@test((960,), (1280,))
def zoom(width):
    """every size is right and lies in the middle; from picture to picture there are no jumps"""
    c = Camera(scene=stripes); c.start(width); c.call("look", 6); worst = 0
    for z in 100, 101, 110, 137, 150, 200, 266, 300, 333, 400, 1000, 0:
        c.call("camera_zoom", z); c.call("look", 3); found, far = magnified(c.got[-1].data, width); want = min(max(z, 100), 400); store("zoom %d %d" % (width, z), rgb(c.got[-1].data)); worst = max(worst, far)
        assert abs(found - want) < .015 * want + 1 and far < 3.2, (z, found, far)
    k = len(c.got); c.call("look_closer", 100, 400, 6); way = [magnified(s.data, width)[0] for s in c.got[k + 2:]]; steps = np.diff(way); assert steps.min() > -4 and steps.max() < 14 and way[-1] > 385, np.round(way); assert set(np.diff([s.n for s in c.got[k:]])) == {1}; c.fine()
    c.call("camera_zoom", 400); c.m.scene = None; c.call("look", 8); store("zoom %d chart" % width, rgb(c.got[-1].data)); c.fine(); return "12 sizes, lines at most %.1f dots of the scene away; 100 to 400 %% in %d pictures" % (worst, len(way))


# ------------------------------------------------------------------ start and stop

class Bus(TwoWire):
    """remembers whether the sensor was sent to sleep before it lost its clock"""
    sleeps = ()
    def tick(self):
        if self.on is not None and not self.sensor.clock(): self.sleeps += self.sensor.r.get(0x12) == 0x44,
        super().tick()


GATES = {0x08: 1 << 4, 0x0C: 1 << 8, 0x10: 1 << 14, 0xE0: 1 << 11}                      # what may be switched off again in 0xD0000000


def quiet(c, before):
    """after the end: all memory is free, nobody writes any more, only the own clocks are off"""
    assert c.call("mem_available") == before, "memory is lost"; k = len(c.writes); free = c.m.read(symbols()["heap_start"] + 0x10000, 0x600000); c.run(130); assert len(c.writes) == k and c.m.read(symbols()["heap_start"] + 0x10000, 0x600000) == free, "somebody still writes"
    r = c.m.part(System).r; assert all(not r.get(o, 0) & bit for o, bit in GATES.items()) and not c.m.parts[0xD0500000].r.get(0x244, 0) & 0x4000, "a clock is still on"; assert r.get(0x1C, 0) & 8


@test((1,), (2,))
def again(seed):
    """twenty starts and stops at any moment, with and without orders and somebody who looks"""
    c = Camera(Bus); r = random.Random(seed); before = c.call("mem_available"); c.call("camera_stop"); longest = [0, 0]
    for k in range(10):
        width = r.choice((960, 1280)); c.start(width); longest[0] = max(longest[0], c.us[0]); orders = r.randrange(3); large = [c.memory(width * 1080) for _ in range(orders)]
        for at in large: assert c.call("camera_large", at) == 0
        c.call("look", r.randrange(4)); c.run(r.random() * 90)
        if r.random() < .3: c.call("camera_zoom", 230)
        if k % 5 == 4: c.start(width); assert c.us[0] < 400000                            # a start without a stop
        c.stop(); longest[1] = max(longest[1], c.us[0]); c.calls(*[("mem_free", at) for at in large], ("camera_stop",)); assert c.calls(("camera_picture", 0), ("camera_large_ready", 0)) == [0, 0]; quiet(c, before)
    c.start(); c.call("look", 5); right(rgb(c.got[-1].data), c.time_of(c.got[-1].n), *view(960), grey=25); c.stop(); quiet(c, before); assert all(c.m.part(Bus).sleeps) and len(c.m.part(Bus).sleeps) == 13, c.m.part(Bus).sleeps; c.fine()
    return "10 times, all %d bytes free; start up to %.0f ms, stop up to %.0f ms" % (before, *[x / 1000 for x in longest])


class Stalls(Processor):
    """stands still in the middle of a picture, only a reset helps"""
    still = False
    def running(self): return not self.still and super().running()
    def write(self, o, v): self.still &= not (o == 0x17C and v & 1); super().write(o, v)


class Holds(Watched):
    """a reset does not end a picture that has begun: for some time the unit keeps its buffers and still writes there"""
    until = None
    def write(self, o, v):
        if o == 0 and not v & 1 and any(self.filling) and self.until is None: self.until = self.m.cycles + 5 * CLOCK // 1000; self.held = self.filling, dict(self.old)
        super().write(o, v)
        if o == 0 and self.until: self.filling, self.old = self.held

    def next(self): return self.m.cycles + 20000 if self.until else super().next()
    def tick(self):
        if not self.until: return super().tick()
        if self.m.cycles >= self.until: self.until = None; self.stop(); return
        for o in filter(None, self.filling): at = self.old[o]; at == NOWHERE or (self.m.write(at + 0x800 & 0x7FFFFF, bytes(640)), self.m.part(Cache).unit_wrote(at + 0x800, 640))


@test()
def unfinished():
    """a stop although the last picture never comes to its end: the memory is given back only when nobody writes there any more"""
    c = Camera(Bus, Stalls, Holds); before = c.call("mem_available"); freed = []; c.m.u.hook_add(UC_HOOK_CODE, lambda *_: freed.append(c.m.ms), None, c.s["mem_free"], c.s["mem_free"]); longest = 0
    for k in range(4):
        c.start((960, 1280)[k & 1]); large = c.memory(c.width * 1080); c.call("look", 4); assert c.call("camera_large", large) == 0; c.run(60 + 10 * k); c.m.part(Stalls).still = True; c.run(100 * (k & 2)); assert c.m.part(Holds).filling[0]
        n = len(freed); k = len(c.writes); c.stop(); longest = max(longest, c.us[0]); last = c.writes[-1][0]; assert len(c.writes) > k and last < freed[n], (last, freed[n:]); assert not c.m.part(Holds).until; c.call("mem_free", large); quiet(c, before)
    c.start(); c.call("look", 5); right(rgb(c.got[-1].data), c.time_of(c.got[-1].n), *view(960), grey=25); c.stop(); quiet(c, before); c.fine(); return "4 times, all memory free, stop up to %.0f ms" % (longest / 1000)


class Missing(TwoWire):
    """there is no sensor, or the bus does not move at all, or the sensor needs to be shaken, or it does not even acknowledge its reset and is deaf for some time then"""
    kind = "nobody"
    def ready(self): return super().ready() and (self.kind == "well" or self.kind == "deaf" and self.m.cycles > self.sensor.busy - CLOCK // 200)
    def later(self, bits, job):
        if self.kind != "stuck": super().later(bits, job)

    def tick(self):
        if self.kind == "shaken" and self.m.part(Pins).r.get(0x28, 0) >> 4 & 3 == 3: self.kind = "well"           # both lines are outputs
        super().tick()


@test(("nobody",), ("stuck",), ("shaken",), ("deaf",))
def sensor(kind):
    """without an answer everything is off again; it works as soon as there is one"""
    c = Camera(Missing); c.m.part(Missing).kind = kind; before = c.call("mem_available")
    if kind in ("shaken", "deaf"): c.start(); ms = c.us[0] / 1000; c.call("look", 5); assert set(np.diff([s.n for s in c.got])) == {1}; c.stop(); quiet(c, before); c.fine(); return "camera_start %.0f ms" % ms
    r = c.calls(("camera_start", 960), ("camera_picture", 50), ("camera_large", 0)); assert r == [E_HARDWARE, 0, E_NOT_THERE], r; ms = c.us[0] / 1000; assert ms < 250; quiet(c, before); assert c.call("camera_start", 1280) == E_HARDWARE; quiet(c, before)
    c.m.part(Missing).kind = "well"; c.start(); c.call("look", 5); right(rgb(c.got[-1].data), c.time_of(c.got[-1].n), *view(960), grey=25); c.stop(); quiet(c, before); c.fine(*["the sensor does not answer"] * 2); return "E_HARDWARE after %.0f ms" % ms


@test()
def values():
    """the sensor gets every value of the list in camera.md, the others are as after a reset. And the model notices if one of them is missing: without the pulse, 0x22, 0x6E or 0x74 no pictures come"""
    c = Camera(Blind); c.start(); c.run(500); want = {**dict(enumerate(Sensor.RESET)), **Sensor.VALUES}; wrong = ["%02X" % n for n in want if n not in (0, 1, 2, 0x12, 0x1F, 0x48, *range(0xC0, 0xC6)) and c.sensor.r[n] != want[n]]; assert not wrong, wrong; c.fine()
    class Clock: cycles = 0; problem = lambda self, what: self.problems.append(what)
    for missing in None, "pulse", *Sensor.VALUES:
        m = Clock(); m.problems = []; s = Sensor(m); [s.write(n, 0x5A) for n in range(256) if n != 0x12]; s.write(0x12, 0x80); m.cycles += CLOCK // 50; s.write(0x12, 0x40)
        for n, v in ((0x48, 0x85), (0x48, 0x05), *Sensor.VALUES.items(), (0x12, 0x04)): n == missing or missing == "pulse" and n == 0x48 or s.write(n, v)
        assert bool(m.problems) == (missing is not None) and s.regular == (missing not in ("pulse", 0x22, 0x6E, 0x74)), (missing, m.problems)
    return "%d values" % len(Sensor.VALUES)


@test()
def cells():
    """the model of a unit that the driver does not use because of this: it writes 1024 bytes for every picture, in turn into two buffers. Without regular pictures it goes on behind the last ones for ever.
    Only "hold", "off", a picture event or a reset help"""
    c = Camera(Blind); c.start(); p = c.m.part(Processor); a, b = c.memory(200000), c.memory(200000); c.allowed = {a: 200000, b: 200000}
    def wrote(ms): k = len(c.writes); c.run(ms); return [x[1] for x in c.writes[k:] if x[2] == 1024]
    for o, v in (0x400, 0x40040), (0x404, 0x840), (0x40C, 0xDC100000), (0x410, 0x1004C), (0x414, 0x10029), (0x418, a), (0x41C, b), (0x408, 0x1100): p.write(o, v)
    r = wrote(800); assert set(r) == {a, b} and r[0] != r[1] and r[::2] == r[:1] * 10 and r[1::2] == r[1:2] * 10, r
    c.sensor.regular = False; r = wrote(4000); last = r[-1]; count = len(r); assert r[0] in (a, b, a + 1024, b + 1024) and np.all(np.diff(r) == 1024) and 4000 / 56 - 2 < count < 4000 / 36 + 2, r
    for stop in 0x1101, 0x1000: p.write(0x408, stop); assert not wrote(500); p.write(0x408, 0x1100); p.write(0x418, a); p.write(0x41C, b); r = wrote(100); assert r[0] == last + 1024, (r, last); last = r[-1]
    p.write(0x408, 0x1101); c.sensor.regular = True; assert not wrote(200) and p.r[0x408] == 0x1101; p.write(0x408, 0x1100); assert set(wrote(200)) == {a, b}; c.fine(); return "without regular pictures %d KB in 4 seconds" % count


def heap(c): return c.m.read(symbols()["heap_start"] + 0x10000, 0x600000)               # behind the stacks of the threads


@test(("first",), ("never",), ("later", 960), ("later", 1280))
def irregular(when, width=960):
    """the sensor sends something, but no regular pictures: at the first start, always, or after some time. Nobody writes into memory that is not his, and the next start is fine"""
    c = Camera(); before = c.call("mem_available"); c.start(width); c.call("look", 5); c.stop(); lines = 0
    if when == "first":
        c.sensor.spoilt = 1; c.start(); text = "camera_start %.0f ms with one bad try" % (c.us[0] / 1000); lines = 1
    if when == "never":
        k, was = len(c.writes), heap(c); c.sensor.spoilt = 1000
        for w in 960, 1280: assert c.calls(("camera_start", w), ("camera_picture", 100), ("camera_large", 0)) == [E_HARDWARE, 0, E_NOT_THERE]; assert c.us[0] < 1800000 and len(c.writes) == k and heap(c) == was
        text = "E_HARDWARE after %.0f ms, no unit has written anything" % (c.us[0] / 1000); quiet(c, before); c.sensor.spoilt = 0; c.start(); lines = 6
    if when == "later":
        c.start(width); at = c.memory(width * 1080); c.call("look", 5); assert c.calls(("camera_large", at), ("camera_large", at)) == [0, 0]; c.run(15); c.sensor.regular = False; c.run(50); was = heap(c); k = len(c.writes); c.go(("look", 10), box=1)
        c.run(3000); c.call("no_interrupts", 300000); c.wait(1); assert c.got[-9:] == [None] * 9 and heap(c) == was and len(c.writes) == k; c.sensor.regular = True; c.call("look", 30); s = c.got[-1]; right(rgb(s.data), c.time_of(s.n), *view(width), grey=25)
        c.sensor.regular = False; c.run(1000); c.stop(); text = "10 s without pictures, camera_stop %.0f ms" % (c.us[0] / 1000); assert c.us[0] < 400000; c.call("mem_free", at); quiet(c, before); c.start(width)
    k = len(c.got); c.call("look", 40); assert set(np.diff([s.n for s in c.got[k:]])) == {1}; s = c.got[-1]; right(rgb(s.data), c.time_of(s.n), *view(c.width), grey=25); c.stop(); quiet(c, before); c.fine(*["no regular pictures"] * lines); return text


@test()
def memory():
    """not enough memory, and widths that do not exist"""
    c = Camera(); before = c.call("mem_available"); assert c.calls(("camera_start", 640), ("camera_start", 0)) == [E_BAD_DATA] * 2; at = c.memory(c.call("mem_largest") - 500000); assert c.call("camera_start", 960) == E_NO_MEMORY; assert c.call("camera_picture", 0) == 0
    c.call("mem_free", at); assert c.call("mem_available") == before; assert not c.writes; c.start(); used = before - c.call("mem_available"); c.stop(); quiet(c, before); c.fine(); return "the running camera needs %d bytes" % used


@test((1,), (2,), (3,))
def another_program(seed):
    """has used the same parts before and left them in any state"""
    r = random.Random(seed); c = Camera()
    for part, size in (Processor, 0x700), (Receiver, 0x100), (Watched, 0x100), (TwoWire, 0x30):
        for o in range(0, size, 4):
            if r.random() < .8: c.m.part(part).r[o] = r.getrandbits(32) & ~(0x3F if part is TwoWire and o == 4 else 0)
    for o, bits in (0x08, 0x1F), (0x0C, 0x6900), (0x58, 2), (0x10, 1 << 14), (0xE0, 1 << 11), (0x18, 0x60): s = c.m.part(System).r; s[o] = s.get(o, 0) & ~bits | r.getrandbits(32) & bits
    for o in 0x108, 0x10C, 0x30, 0x70: c.m.part(Pins).r[o] = r.getrandbits(32)
    for n in set(range(256)) - {0x0A, 0x0B}: c.sensor.r[n] = r.getrandbits(8)
    if seed == 3: c.sensor.since = 0; c.sensor.r[0x12] = 4                              # and the sensor is still sending
    c.start(); c.call("look", 20); right(rgb(c.got[-1].data), c.time_of(c.got[-1].n), *view(960), grey=25); assert set(np.diff([s.n for s in c.got])) == {1}; c.stop(); c.fine()


# ------------------------------------------------------------------ costs

@test()
def costs():
    """instructions of the interrupts, two cycles each: exposure, white balance, live pictures, a film and a zoom at the same time"""
    c = Camera(Blind); s = symbols(); handlers = s["scaler_interrupt"], s["processor_interrupt"]; back = [None] * 3; n = [[], []]
    def block(u, at, size, _):
        if at == back[2]: back[2] = None
        if back[2]: return                                  # delay_us waits for the clock of the model, and that moves in large steps: what counts is the time that was asked for
        wait = u.reg_read(UC_ARM_REG_R0) * CLOCK // 2000000 if at == s["delay_us"] else 0
        for k in 0, 1:
            if at == handlers[k]: back[k] = u.reg_read(UC_ARM_REG_LR); n[k].append(0)
            elif at == back[k]: back[k] = None
            if back[k] and n[k]: n[k][-1] += wait or size // 4
        if wait: back[2] = u.reg_read(UC_ARM_REG_LR)
    c.m.u.hook_add(UC_HOOK_BLOCK, block); c.m.u.ctl_flush_tb()                         # what has been translated already would not get the hook
    c.start(1280); a, b = c.memory(1280 * 1080), c.memory(1280 * 1080); c.call("look", 10); n[:] = [], []; begin = c.m.ms; c.go(("look_closer", 100, 400, 10), box=1); c.go(("film", a, b, 60, 10)); c.run(400); c.m.brightness = 3; c.wait(1); c.wait(0); taken = (c.m.ms - begin) / 40
    us = lambda x: x * 2e6 / CLOCK; stack = c.m.read(s["interrupt_stack"] + 4, 4092); used = len(stack.lstrip(b"\0")); c.stop(); c.fine()
    with open(os.path.join(ROOT, "build", NAME + ".map")) as f: parts = re.findall(r"^ *[0-9a-f]+ +[0-9a-f]+ +([0-9a-f]+) +\d+ +\S*src_drivers_camera\.c\.o:\((\.\w+)", f.read(), re.M)
    size = lambda *kinds: sum(int(x, 16) for x, kind in parts if kind in kinds); mean = [us(sum(x)) / taken for x in n]; assert max(mean) < 60 and us(max(map(max, n))) < 100, (mean, us(max(map(max, n))))
    return "per picture: scaler %.1f us (longest %.1f), exposure and white balance %.1f us (longest %.1f) = %.2f %% of the time; %d bytes of code and tables, %d of variables; %d of 4096 bytes of the interrupt stack" % (
        mean[0], us(max(n[0])), mean[1], us(max(n[1])), sum(mean) / 400, size(".text", ".rodata", ".data"), size(".bss"), used)


# ------------------------------------------------------------------ start

def one(name, case):
    start = time.time()
    try: return True, globals()[name](*case) or "", time.time() - start
    except Exception as e: return False, "line %s: %s: %s" % ([x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename == __file__][-1:], type(e).__name__, str(e)[:1500]), time.time() - start


if __name__ == "__main__":
    start = time.time(); there = lambda s: os.path.exists(os.path.join(ROOT, s)); make.build(NAME, SOURCES + SUPPLY * all(map(there, SUPPLY))); failed = 0
    jobs = [t for t in TESTS if not sys.argv[1:] or any(w in t[0] for w in sys.argv[1:])]
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for (name, case), r in zip(jobs, pool.map(one, *zip(*jobs))):
            ok, text, s = r; failed += not ok; print("%-28s %s %5.1f s  %s" % (" ".join([name, *[getattr(x, "__name__", str(x)) for x in case]]), "ok    " if ok else "FAILED", s, text), flush=True)
    print("%d of %d checks failed, %.0f s" % (failed, len(jobs), time.time() - start)); sys.exit(failed > 0)
