"""The JPEG units and the scaler from RAM to RAM (src/drivers/picture.c) in the model of the camera. The calls are carried out by picture_test.c. What is right
comes from Pillow and numpy; the heads of our files are read by a parser of its own, and where a picture has to be on the screen is calculated here once more.

    python tests/test_picture.py [word ...]         only the tests with one of these words in their name. VP_JOBS = number of processes, default 4. VP_KEEP = folder for some of the pictures"""
import concurrent.futures, functools, io, math, os, random, re, struct, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
os.environ["OPENBLAS_NUM_THREADS"] = "1"                    # VP_JOBS says how many processors are used
import numpy as np
from PIL import Image
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
import make
from machine import Machine, UC_ARM_REG_CPSR
from parts import Block, Cache, Interrupts, CLOCK
from parts_picture import FLAG, Jpeg0, Jpeg1, Scaler, ZIGZAG, pack420, pack422, unpack420, unpack422

E_TIMEOUT, E_NO_MEMORY, E_HARDWARE, E_NOT_THERE, E_BAD_DATA, E_FULL, E_BUSY = range(-1, -8, -1)
NAME, SOURCES = "picture_test", ["src/drivers/reg.c", "src/drivers/picture.c", "tests/picture_test.c"]
CALLS, CALL, OWN = 200, 28, 5 << 20                         # like in picture_test.c; bytes of the RAM that belong to this script
P422, RGB, P420 = 0, 4, 6
KEEP = os.environ.get("VP_KEEP")
TESTS = []


def test(f): TESTS.append(f); return f


# ------------------------------------------------------------------ the camera

class Prompt(Block):
    """no part of the camera: lets the model look soon whether interrupts are allowed again, if one is waiting. Otherwise it may come up to 1 ms late"""
    base, since = 0xFFFE0000, None
    def next(self):
        if not self.m.u.reg_read(UC_ARM_REG_CPSR) & 0x80 or not self.m.part(Interrupts).first(): self.since = None; return None
        if self.since is None: self.since = self.m.cycles
        return self.m.cycles + 100 + (self.m.cycles - self.since) // 8


class Strict(Cache):
    """what has been forgotten before the unit was ready does not count"""
    early = False


class Camera:
    """a camera that runs the test program. The script puts its data into 5 MB that belong to it alone, so that it can see whether the driver gives everything back"""
    limit = 20000                                           # ms of the camera's time for one list of calls
    def __init__(self, *blocks):
        self.m = m = Machine(IMAGE, blocks=(Prompt, Strict, *blocks)); jump = m.nothing_to_do; self.us = []
        m.nothing_to_do = lambda: None if m.u.reg_read(UC_ARM_REG_CPSR) & 0x80 else jump()          # with interrupts off it is not the idle thread that feeds the watchdog
        found = {}; m.part = lambda kind: found.get(kind) or found.setdefault(kind, Machine.part(m, kind))
        # only the parts that ever do something by themselves, the other 380 only cost time
        ticks, nexts = ([getattr(p, n) for p in m.parts.values() if getattr(type(p), n) is not getattr(Block, n)] for n in ("tick", "next"))
        m._hardware = lambda: [f() for f in ticks]; m._soon = lambda end: min([x for x in (f() for f in nexts) if x is not None] + [end])
        m.run(5); self.own = self.call("mem_alloc", OWN); assert self.own > 0; self.used = 0; self.free = self.call("mem_available")

    def go(self, *calls, box=0):
        """lets one of the two threads work: calls = (function, up to 4 numbers); 1 = the more urgent one"""
        at = S["boxes"] + box * (4 + CALLS * CALL); assert len(calls) <= CALLS
        for i, (name, *v) in enumerate(calls): self.m.write(at + 4 + i * CALL, struct.pack("<7I", S[name], *[int(x) & 0xFFFFFFFF for x in v + [0] * (4 - len(v))], 0, 0))
        self.count = getattr(self, "count", {}) | {box: len(calls)}; self.m.w32(at, len(calls))

    def wait(self, box=0, ms=None):
        """until this thread is ready; returns its results. self.us = how long the calls have taken"""
        at = S["boxes"] + box * (4 + CALLS * CALL)
        ready = self.m.run(ms or self.limit, until=lambda: not self.m.r32(at) or self.m.r32(0x7FF008)); assert not self.m.r32(0x7FF008), "crashed: %s" % self.log()[-1:]
        assert ready, "hangs or is over: %s, log: %s" % (self.m.over, self.log())
        r = [struct.unpack("<iI", self.m.read(at + 4 + i * CALL + 20, 8)) for i in range(self.count[box])]; self.us = [x[1] for x in r]; r = [x[0] for x in r]
        others = any(self.m.r32(S["boxes"] + b * (4 + CALLS * CALL)) for b in (0, 1)); left = [k for k in self.m.part(Cache).stale if not others and not {E_FULL, E_TIMEOUT} & set(r)]
        assert not left, "the cache was not told that a unit has written to %s" % ["%X ... %X" % k for k in left[:3]]; return r

    def calls(self, *calls, box=0, ms=None): self.go(*calls, box=box); return self.wait(box, ms)
    def call(self, name, *v, box=0, ms=None): return self.calls((name, *v), box=box, ms=ms)[0]

    def clear(self): self.used = 0
    def put(self, data, align=32, shift=0):
        """into the RAM of this script; data may also be a number of bytes. Returns the address"""
        n = data if isinstance(data, int) else len(data); at = self.used + align - 1 & -align; at += shift; self.used = at + n; assert self.used <= OWN, "no room"
        if not isinstance(data, int): self.m.write(self.own + at, bytes(data))
        return self.own + at

    def log(self):
        at, text = self.m.r32(0x7FF000 + 268), self.m.read(0x7FF000 + 272, 3072); return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    def fine(self, *lines, problems=()):
        """nothing has happened that the real parts would not accept, no memory is lost, and the log contains exactly these lines (parts of them)"""
        found = [x for x in self.m.problems if not any(p in x for p in problems)]; assert not found, found[:5]
        assert not self.m.over, self.m.over
        assert self.call("mem_available") == self.free, "memory is lost: %d bytes" % (self.free - self.call("mem_available"))
        log = [re.sub(r"^\W*[\d.]+\W+", "", x) for x in self.log()]; assert len(log) == len(lines) and all(l in x for l, x in zip(lines, log)), "log: %s" % log


def price(op):
    """cycles of an instruction, roughly, if it comes from the cache: 3 for loading, 2 for storing, 3 for a branch, 4 for a multiplication, 1 for everything else"""
    if op >> 25 & 7 == 5: return 3
    if op >> 26 & 3 == 1 or op >> 25 & 7 == 4 or op & 0x0E000090 == 0x90 and op >> 5 & 3:
        many = bin(op & 0xFFFF).count("1") - 1 if op >> 25 & 7 == 4 else 0; return (3 if op >> 20 & 1 else 2) + many
    return 4 if op & 0x0F0000F0 == 0x90 else 1


def counted(c, work, *names):
    """(instructions, cycles) that the program spends in these functions during work()"""
    count = {}; places = [(S[n], min(a for a in S.values() if a > S[n])) for n in names]
    def seen(u, pc, size, _): count[pc] = count.get(pc, 0) + 1
    hooks = [c.m.u.hook_add(UC_HOOK_CODE, seen, None, a, b - 1) for a, b in places]; clear = lambda: [c.m.u.ctl_remove_cache(a, b) for a, b in places]; clear()
    work(); [c.m.u.hook_del(h) for h in hooks]; clear()
    return sum(count.values()), sum(n * price(struct.unpack("<I", IMAGE[pc:pc + 4])[0]) for pc, n in count.items())


# ------------------------------------------------------------------ pictures and how to compare them

@functools.lru_cache(8)
def photo(w, h, seed=1, waves=9):
    """a soft picture with all colours that looks different everywhere, RGB. About `waves` hills in each direction"""
    r = random.Random(seed); x, y = np.arange(w) / max(w, h), np.arange(h) / max(w, h); a = np.zeros((h, w, 3), np.float32)
    for c in range(3):
        u, v, p, k = np.array([[r.uniform(*of) for of in ((-6.28 * waves, 6.28 * waves), (-6.28 * waves, 6.28 * waves), (0, 6.28), (12, 30))] for _ in range(5)]).T[..., None]
        a[..., c] = (k * np.cos(v * y + p)).T @ np.cos(u * x) - (k * np.sin(v * y + p)).T @ np.sin(u * x) + 128 + 50 * np.cos((c + 1) * 2.1 + 4 * x)                 # = k * cos(u x + v y + p)
    a = np.clip(a, 0, 255).astype(np.uint8); a.flags.writeable = False; return a


def ycc(rgb):
    """-> Y, Cb, Cr as in JPEG files, floating point"""
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    return .299 * r + .587 * g + .114 * b, 128 - .168736 * r - .331264 * g + .5 * b, 128 + .5 * r - .418688 * g - .081312 * b


def bytes_of(p): return np.clip(np.floor(p + .5), 0, 255).astype(np.uint8)
def halves(p, x, y): h, w = p.shape; return p.reshape(h // y, y, w // x, x).mean((1, 3))
def wider(p, x, y): return np.repeat(np.repeat(p, y, 0), x, 1)


def lines420(rgb, more=0):
    """RGB -> 4:2:0 in lines, the last line `more` times again"""
    y, cb, cr = ycc(np.concatenate([rgb, np.repeat(rgb[-1:], more, 0)]) if more else rgb); return pack420(bytes_of(y), *(bytes_of(wider(halves(p, 2, 2), 2, 2)) for p in (cb, cr)))


def packed422(rgb): y, cb, cr = ycc(rgb); return pack422(bytes_of(y), *(bytes_of(wider(halves(p, 2, 1), 2, 1)) for p in (cb, cr)))


def to_rgb(y, cb, cr):
    y, b, r = (np.asarray(p, np.float32) for p in (y, cb, cr)); b, r = b - 128, r - 128; return np.clip(np.stack([y + 1.402 * r, y - .344136 * b - .714136 * r, y + 1.772 * b], -1), 0, 255)


def colours(v): return np.stack([(v >> 11) * (255 / 31), (v >> 5 & 63) * (255 / 63), (v & 31) * (255 / 31)], -1)
def screen(rgb): v = np.clip(rgb + 1 / 64, 0, 255).astype(np.uint16); return colours(v[..., 0] >> 3 << 11 | v[..., 1] >> 2 << 5 | v[..., 2] >> 3)                      # the scaler cuts the lower bits off
def psnr(a, b): e = np.mean((np.asarray(a, np.float32) - b) ** 2); return 99. if not e else 10 * math.log10(65025 / e)


def same(found, right, limit, what=""):
    """the two pictures show the same, at the same place to a fraction of a dot. Returns the similarity in dB"""
    p = psnr(found, right); assert found.shape == right.shape and p >= limit, "%s: only %.1f dB instead of %d" % (what, p, limit)
    pure = ((right > 12) & (right < 243) & (found > 12) & (found < 243)).all(2)[1:-1, 1:-1]; found, right = ycc(found)[0], ycc(right)[0]        # where a colour is cut off it changes the brightness
    if min(found.shape) > 40 and right.std() > 8 and pure.mean() > .1:
        slopes = np.stack([a[pure] for a in ((right[1:-1, 2:] - right[1:-1, :-2]) / 2, (right[2:, 1:-1] - right[:-2, 1:-1]) / 2, np.ones_like(right[1:-1, 1:-1]))]).astype(float)
        x, y, _ = np.linalg.solve(slopes @ slopes.T, slopes @ (right - found)[1:-1, 1:-1][pure]); assert max(abs(x), abs(y)) < .15, "%s: moved by %.2f, %.2f dots" % (what, x, y)
    return p


def keep(name, a):
    if KEEP: Image.fromarray(np.clip(np.asarray(a, np.float32) + .5, 0, 255).astype(np.uint8)).save(os.path.join(KEEP, name + ".png"))


def place(W, H, w, h, zoom=100, x=500, y=500, grid=8):
    """where a picture of W x H has to be in a view of w x h: for both directions (first dot of the source, how many of them, first dot on the screen, how many of them)"""
    s = min(w / W, h / H) * zoom / 100; out = []
    for size, room, middle, g in (W, w, x, grid), (H, h, y, 1):
        whole = size * s < room + .5; n = max(1, min(room, int(size * s + .5))); n = min(n + (n // 128 if g > 1 else 0), room) // g * g if n > g else n
        if whole: s = min(s, n / size)
        used = size if whole else n / s; out.append((0 if whole else min(max(middle / 1000 * size - used / 2, 0), size - used), used, (room - n) // 2 & (~1 if g > 1 else ~0), n))
    return out


def course(size, first, used, n, corners):
    """how the scaler has to go over `used` dots of the source to make n out of them: (place of the first one, step). corners: enlarged from the middle of the first dot to the
    middle of the last one, because there is nothing around the source. Otherwise every dot is the middle of what it stands for, as far as that is possible"""
    if corners and n >= used: return first, (used - 1) / max(n - 1, 1)
    step = min(used / n, (size - 1) / (n - 1)) if n > 1 else used; return min(max(first + (step - 1) / 2, 0), size - 1 - (n - 1) * step), step


def scaled(a, k, start, step, n, mean):
    """one direction of the scaler (scaler.md). Dot i: the average of everything from i x step to (i + 1) x step, or what is at start + i x step, between two dots in a straight line"""
    take = lambda i: np.take(a, np.minimum(i, a.shape[k] - 1), k).astype(np.float32); along = lambda x: x.astype(np.float32).reshape([-1 if i == k else 1 for i in range(a.ndim)])
    at = start + np.arange(n) * step + 1e-6; low = at.astype(int)
    if mean: return sum(take(low + i) * along(np.clip(np.minimum(at + step, low + i + 1) - np.maximum(at, low + i), 0, 1)) for i in range(math.ceil(step) + 1)) / step
    return take(low) * along(1 - at + low) + take(low + 1) * along(at - low)


def line_of(im):
    """the lines that the decoder writes for this file have a multiple of so many dots. im.layer: (number, factor across, factor down, ...) for every part"""
    return 16 if len(im.layer) == 3 and im.layer[0][1] == 2 else 32


def best(found, im, limit, what="", zoom=100, x=500, y=500):
    """compares a view with what has to be in it. im: what Pillow makes of the file"""
    a = np.asarray(im.convert("RGB")); (H, W), (h, w) = a.shape[:2], found.shape[:2]; across, down = place(W, H, w, h, zoom, x, y); (left, n), (top, m) = across[2:], down[2:]
    around = found.copy(); around[top:top + m, left:left + n] = 0
    assert not around.any(), "%s: not black around the picture, which has to be at %d, %d and %d x %d" % (what, left, top, n, m)
    a = np.stack(ycc(a), -1); a[:, 1::2, 1:] = a[:, :W // 2 * 2:2, 1:]                      # the decoder writes the colours only once for two dots
    for k, size, (first, used, _, dots) in (0, H, down), (1, W, across):
        mean = used == size and dots < size and (k == 0 or W % line_of(im) == 0); a = scaled(a, k, *((0, size / dots) if mean else course(size, first, used, dots, used == size)), dots, mean)
    part = found[top:top + m, left:left + n]; a = screen(to_rgb(*np.moveaxis(a, -1, 0)))
    for name, edge in ("first line", np.s_[:1]), ("last line", np.s_[-1:]), ("first column", np.s_[:, :1]), ("last column", np.s_[:, -1:]):
        p = psnr(part[edge], a[edge]); assert p > limit - 5, "%s: the %s is wrong, %.1f dB" % (what, name, p)
    return same(part, a, limit, what)


# ------------------------------------------------------------------ files

def split(file):
    """[(kind, content), ...] up to SOS, and the data behind it. Nothing is allowed between the segments"""
    assert file[:2] == b"\xFF\xD8"; i, out = 2, []
    while True:
        assert file[i] == 0xFF, "no marker at %d" % i
        kind, n = file[i + 1], struct.unpack_from(">H", file, i + 2)[0]; out.append((kind, file[i + 4:i + 2 + n])); i += 2 + n
        if kind == 0xDA: return out, file[i:]


def join(segments, data): return b"\xFF\xD8" + b"".join(struct.pack(">BBH", 0xFF, k, len(d) + 2) + bytes(d) for k, d in segments) + data


def saved(a, **more): b = io.BytesIO(); (a if isinstance(a, Image.Image) else Image.fromarray(a)).save(b, "JPEG", **more); return b.getvalue()
def opened(file): im = Image.open(io.BytesIO(file)); im.load(); return im


LUMA = """16 11 10 16 24 40 51 61 12 12 14 19 26 58 60 55 14 13 16 24 40 57 69 56 14 17 22 29 51 87 80 62 18 22 37 56 68 109 103 77 24 35 55 64 81 104 113 92 49 64 78 87 103 121 120 101 72 92 95 98 112 100 103 99"""
CHROMA = """17 18 24 47 99 99 99 99 18 21 26 66 99 99 99 99 24 26 56 99 99 99 99 99 47 66 99 99 99 99 99 99""" + " 99" * 32
def divisors(table, quality):
    """table K.1 or K.2 of the standard (row by row), scaled in the usual way, in the order of a file"""
    s = 5000 // quality if quality < 50 else 200 - 2 * quality; t = [int(x) for x in table.split()]; return bytes(min(max((t[i] * s + 50) // 100, 1), 255) for i in ZIGZAG)


def standard():
    """the four Huffman tables of the standard as Pillow writes them: {kind: numbers and values}"""
    out = {}
    for d in (d for k, d in split(saved(np.zeros((16, 16, 3), np.uint8)))[0] if k == 0xC4):
        while d: n = 17 + sum(d[1:17]); out[d[0]] = d[1:n]; d = d[n:]
    return out


def written(rgb, h_factor, v_factor, quality=80, interval=0):
    """a file with sampling factors that Pillow cannot write, made in the slow way of the standard"""
    t = standard(); codes = {}; H, W = rgb.shape[:2]; rgb = np.pad(rgb, ((0, -H % (8 * v_factor)), (0, -W % (8 * h_factor)), (0, 0)), "edge")
    for kind, d in t.items():
        code = i = 0
        for length in range(1, 17):
            for _ in range(d[length - 1]): codes[kind, d[16 + i]] = format(code, "0%db" % length); code += 1; i += 1
            code *= 2
    c = np.array([[math.sqrt((1 if u else .5) / 4) * math.cos((2 * x + 1) * u * math.pi / 16) for x in range(8)] for u in range(8)])
    q = divisors(LUMA, quality), divisors(CHROMA, quality); planes = []
    for i, p in enumerate(ycc(rgb)):
        p = halves(p, h_factor, v_factor) if i else p; h, w = p.shape[0] // 8, p.shape[1] // 8; f = c @ (p - 128).reshape(h, 8, w, 8).swapaxes(1, 2) @ c.T
        planes.append(np.rint(f.reshape(h, w, 64)[..., ZIGZAG] / np.array(list(q[i > 0]))).astype(int))
    before, out, bits, count = [0] * 3, b"", [], 0
    def number(v): n = abs(v).bit_length(); return n, format(v if v > 0 else v + (1 << n) - 1, "0%db" % n) if n else ""
    def finish(): s = "".join(bits); s += "1" * (-len(s) % 8); bits.clear(); return int("1" + s, 2).to_bytes(len(s) // 8 + 1, "big")[1:].replace(b"\xFF", b"\xFF\0")
    for my in range(planes[1].shape[0]):
        for mx in range(planes[1].shape[1]):
            if interval and count and count % interval == 0: out += finish() + bytes([0xFF, 0xD0 + (count // interval - 1) % 8]); before = [0] * 3
            for i in range(3):
                for k in range(h_factor * v_factor if not i else 1):
                    z = planes[i][(my * v_factor + k // h_factor, mx * h_factor + k % h_factor) if not i else (my, mx)].tolist(); n, s = number(z[0] - before[i])
                    before[i] = z[0]; bits.append(codes[(i > 0), n] + s); run = 0
                    for v in z[1:max([j for j in range(64) if z[j]] or [0]) + 1]:
                        if not v: run += 1; continue
                        while run > 15: bits.append(codes[0x10 + (i > 0), 0xF0]); run -= 16
                        n, s = number(v); bits.append(codes[0x10 + (i > 0), run << 4 | n] + s); run = 0
                    if not z[63]: bits.append(codes[0x10 + (i > 0), 0])
            count += 1
    head = [(0xDB, b"\0" + q[0] + b"\1" + q[1]), (0xC0, struct.pack(">BHHB", 8, H, W, 3) + bytes([1, h_factor << 4 | v_factor, 0, 2, 0x11, 1, 3, 0x11, 1]))]
    return join(head + [(0xC4, b"".join(bytes([k]) + d for k, d in t.items()))] + [(0xDD, struct.pack(">H", interval))] * bool(interval)
                + [(0xDA, bytes([3, 1, 0, 2, 0x11, 3, 0x11, 0, 63, 0]))], out + finish() + b"\xFF\xD9")


# ------------------------------------------------------------------ encoding

def encode(c, data, w, h, quality, twice=0, extra=b"", room=None, shift=0):
    """lets the driver make a file. Returns (result, the bytes in the RAM up to `room`); behind them and before them nothing may have changed"""
    room = (w * h << 2 * twice) + 4096 + len(extra) + 15 & ~15 if room is None else room; around = random.Random(room).randbytes(64); c.clear()
    p, e = c.put(data, 32, shift), c.put(extra) if extra else 0; c.put(around[:32]); to = c.put(around * (room // 64 + 2))
    order = c.put(struct.pack("<9I", p, w, h, twice, quality, e, len(extra), to, room))
    r = c.call("jpeg_encode", order)
    assert c.m.read(to - 32, 32) == around[:32] and c.m.read(to + room, 64) == (around * 2)[room % 64:room % 64 + 64], "written outside of the buffer, room %d" % room
    return r, c.m.read(to, room)


def check(file, w, h, quality, extra=b""):
    """the head of one of our files, byte by byte; and the data end with the only end marker"""
    assert file[2:2 + len(extra)] == extra; parts, data = split(file[:2] + file[2 + len(extra):]); assert (len(file) - len(data)) % 32 == 0
    while parts[0][0] == 0xFE or parts[0] == (0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0"): parts.pop(0)
    assert len(file) - len(data) - len(extra) < 672 and [k for k, _ in parts] == [0xDB, 0xC0, 0xC4, 0xDA], [hex(k) for k, _ in parts]
    right = [b"\0" + divisors(LUMA, quality) + b"\1" + divisors(CHROMA, quality), struct.pack(">BHHB", 8, h, w, 3) + bytes([1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1]),
             b"".join(bytes([k]) + d for k, d in sorted(standard().items(), key=lambda x: (x[0] & 15, x[0]))), bytes([3, 1, 0, 2, 0x11, 3, 0x11, 0, 63, 0])]
    for (k, d), r in zip(parts, right): assert d == r, "segment %02X: %s instead of %s" % (k, d.hex(), r.hex())
    assert data.index(b"\xFF\xD9") == len(data) - 2


def by_pillow(rgb, quality): return psnr(np.asarray(opened(saved(rgb, quality=quality, subsampling=2))), rgb)


@test
def encoding():
    """all sizes and qualities, also twice as large, against the source and against what Pillow makes of it"""
    c = Camera(); n = 0; worst = 99
    for w, h, twice in (16, 16, 0), (16, 16, 1), (32, 2, 0), (64, 50, 0), (320, 240, 0), (320, 240, 1), (640, 360, 1), (640, 480, 0), (960, 720, 0), (1280, 720, 0), (1280, 698, 0), (480, 640, 0):
        a = photo(w, h, w + h, min(9, max(w, h) / 24)); data = lines420(a, -h % 16); source = np.asarray(Image.fromarray(a).resize((2 * w, 2 * h), Image.BILINEAR)) if twice else a
        for q in (1, 40, 75, 100) if w * h < 400000 else (40, 75):
            r, file = encode(c, data, w, h, q, twice, room=w * h * (5 if twice else 2) + 8192 & ~15); assert r > 0, (w, h, twice, q, r); file = file[:r]
            check(file, w << twice, h << twice, q); im = opened(file); assert im.size == source.shape[1::-1]
            p = psnr(np.asarray(im), source); right = by_pillow(source, q)
            assert p > min(right - (.8 if w > 48 else 1.6), 38) and p > (17 if q == 1 else 28), (w, h, twice, q, p, right); worst = min(worst, p - min(right, 38))
            n += 1
            if q == 40 and w in (640, 960): keep("encoded_%dx%d_%d" % (w << twice, h << twice, q), np.asarray(im))
    c.fine(); return "%d files, at most %.1f dB worse than files of Pillow" % (n, max(0, -worst))


@test
def encoding_head():
    """segments of all lengths behind the start marker, filling in between, wrong quality values, wrong orders"""
    c = Camera(); a = photo(48, 32, 3, 2); data = lines420(a); r = random.Random(1); plain = None
    for n in [0, *range(4, 40), 300, 5000, 65537]:
        extra = struct.pack(">BBH", 0xFF, r.choice((0xE1, 0xEC, 0xFE)), n - 2) + r.randbytes(n - 4) if n else b""; e, file = encode(c, data, 48, 32, 60, 0, extra)
        assert e > 0, (n, e); check(file[:e], 48, 32, 60, extra); _, d = split(file[:e]); plain = plain or d; assert d == plain
    two = saved(a, exif=b"Exif\0\0" + bytes(200))[2:]; two = two[:18 + 210]; e, file = encode(c, data, 48, 32, 60, 0, two); check(file[:e], 48, 32, 60, two)
    for q, as_if in (0, 1), (101, 100), (1 << 31, 100): e, file = encode(c, data, 48, 32, q); check(file[:e], 48, 32, as_if)
    for extra in b"\xFF\xE1\xFF\xFF1234", b"\xFF\xD9\0\2", b"12345678", b"\xFF\xC2\0\x04ab":
        e, file = encode(c, data, 48, 32, 60, 0, extra); assert e == E_BAD_DATA or e > 0 and extra == b"12345678", (extra, e)
    good = [c.put(data), 48, 32, 0, 60, 0, 0, c.put(8192), 8192]
    for i, v in (0, good[0] + 4), (1, 0), (1, 40), (2, 0), (2, 33), (1, 8192), (2, 8192), (7, good[7] + 16), (8, 8184):
        o = list(good); o[i] = v; assert c.call("jpeg_encode", c.put(struct.pack("<9I", *o))) == E_BAD_DATA, (i, v)
    assert c.call("jpeg_encode", c.put(struct.pack("<9I", good[0], 656, 16, 1, *good[4:]))) == E_BAD_DATA          # nobody knows how much is possible, 1920 twice is too much
    c.fine(); return "44 heads"


@test
def encoding_room():
    """rooms of all sizes that are too small, and those that are just large enough"""
    c = Camera(); n = [0, 0]
    for w, h, twice, extra in (64, 48, 0, b""), (320, 240, 0, b""), (160, 128, 1, b"\xFF\xE1\0\x64" + bytes(98)):
        data = lines420(photo(w, h, 5, w / 24)); size, file = encode(c, data, w, h, 75, twice, extra); right = file[:size]; assert size > 0; start = size - len(split(right)[1])
        for room in sorted({*range(0, 96, 16), *range(start - 48, start + 64, 16), *range(start, size, (size // 9) + 15 & ~15), *range((size & ~15) - 64, size + 80, 16)}):
            r, file = encode(c, data, w, h, 75, twice, extra, room); n[r > 0] += 1; assert (r, file[:r]) == (size, right) if room >= size else r == E_FULL, (w, room, size, r)
        assert encode(c, data, w, h, 75, twice, extra)[1][:size] == right
    c.fine(); return "%d times too small, %d times enough" % tuple(n)


class LateRoom(Jpeg0):
    """a file that fits exactly: first "the room is used up", then "done" (docs/hardware/jpeg.md)"""
    def raise_flag(self, f):
        if f == 1 and self.out and self.out == self.r.get(0x23C4) & 0x3FFFFFF and not self.flags & 64: super().raise_flag(64); self.late = self.m.cycles + 3000000; return
        super().raise_flag(f)
    late = None
    def next(self): return self.late or super().next()
    def tick(self):
        if self.late and self.m.cycles >= self.late: self.late = None; super().raise_flag(1)
        super().tick()


@test
def encoding_exact():
    """the file ends exactly where the room ends"""
    c = Camera(LateRoom); n = 0
    for seed in range(400):
        w = 16 + 16 * (seed % 5); data = lines420(photo(w, 32, seed, 2)); r, file = encode(c, data, w, 32, 75)
        if r % 16: continue
        again, same_file = encode(c, data, w, 32, 75, room=r); assert again == r and same_file == file[:r]; n += 1
        if n == 8: break
    assert n == 8; c.fine(); return "%d files" % n


@test
def encoding_lines():
    """heights that are no multiple of 16: what is behind the picture is not to be seen, and best the last line again"""
    c = Camera(); text = []
    for h in 34, 40, 46, 62:
        a = photo(160, h, h, 5); good, bad = lines420(a, -h % 16), lines420(a) + np.random.default_rng(h).integers(0, 256, 240 * (-h % 16), np.uint8).tobytes(); p = []
        for d in good, bad: r, file = encode(c, d, 160, h, 85); im = opened(file[:r]); assert im.size == (160, h); p.append(psnr(np.asarray(im), a))
        assert p[0] > by_pillow(a, 85) - .5 and p[1] > 24, p; text.append("%d: %.0f, %.0f" % (h, *p))
    c.fine(); return "dB with the last line again, with noise: " + "; ".join(text)


class Broken:
    """a unit that hangs at the step number `fail` of a job, or always if it is 0. A JPEG unit does not even answer to the first step of the reset then"""
    fail = None; seen = 0
    def step(self):
        self.seen += 1
        if self.fail is not None and self.seen > self.fail: self.at = None; self.hung = True; return
        super().step()


class Broken0(Broken, Jpeg0): pass
class Broken2(Broken, Scaler): pass


class Stuck(Jpeg0):
    """the reset does not come to an end"""
    stuck = False
    def read(self, o): return super().read(o) | (0x10 if o == 0x23DC and self.stuck else 0)


@test
def encoding_broken():
    """the encoder hangs, or its reset never comes to an end; afterwards it works again"""
    c = Camera(Broken0); data = lines420(photo(320, 240)); u = c.m.part(Jpeg0); text = []; u.hung = True           # before the first job already
    right = encode(c, data, 320, 240, 75); check(right[1][:right[0]], 320, 240, 75)
    u.fail, u.seen = 1, 0; assert encode(c, data, 320, 240, 75)[0] == E_TIMEOUT; assert 1e6 <= c.us[0] < 1.1e6; text.append("%.0f ms" % (c.us[0] / 1000))
    u.fail = None; r = encode(c, data, 320, 240, 75); assert r[0] == right[0] and r[1][:r[0]] == right[1][:r[0]]; c.fine("unit d0700000 is silent")
    c = Camera(Stuck); u = c.m.part(Jpeg0); u.stuck = True; assert encode(c, data, 320, 240, 75)[0] == E_HARDWARE and c.us[0] < 100000
    text.append("%.0f ms" % (c.us[0] / 1000)); u.stuck = False; r = encode(c, data, 320, 240, 75); assert r[1][:r[0]] == right[1][:r[0]]
    c.fine(); return "gives up after " + ", ".join(text)


# ------------------------------------------------------------------ showing files

KINDS = "444", "422", "420", "411", "440", "grey"
def file_of(kind, a, quality=80, interval=0, **more):
    if kind in ("411", "440"): return written(a, *((4, 1) if kind == "411" else (1, 2)), quality, interval)
    if interval: more["restart_marker_blocks"] = interval
    return saved(Image.fromarray(a).convert("L") if kind == "grey" else a, quality=quality, **({} if kind == "grey" else {"subsampling": ("444", "422", "420").index(kind)}), **more)


def make_file(kind, w, h, seed=1, quality=80, interval=0, waves=None, **more): return file_of(kind, photo(w, h, seed, waves or min(9, max(w, h) / 24)), quality, interval, **more)


class Canvas:
    """a larger picture in the RAM with noise in it, and a view somewhere inside"""
    def __init__(self, c, w, h, line=None, lines=None, left=0, top=0, shift=0, seed=0):
        self.c, self.w, self.h, self.line, self.lines, self.left, self.top = c, w, h, line or w + 15 & ~15, lines or h, left, top
        self.noise = np.random.default_rng(seed).integers(0, 65536, (self.lines, self.line)).astype("<u2")
        self.at = c.put(self.noise.tobytes(), 32, shift); self.to = self.at + (top * self.line + left) * 2

    def view(self, zoom=100, x=500, y=500): return self.c.put(struct.pack("<7I", self.to, self.line, self.w, self.h, zoom, x, y))

    def result(self):
        """what is in the view now, RGB; nothing around it may have changed"""
        a = np.frombuffer(self.c.m.read(self.at, self.line * self.lines * 2), "<u2").reshape(self.lines, self.line).copy()
        part = a[self.top:self.top + self.h, self.left:self.left + self.w].copy()
        a[self.top:self.top + self.h, self.left:self.left + self.w] = 0; b = self.noise.copy(); b[self.top:self.top + self.h, self.left:self.left + self.w] = 0
        assert (a == b).all(), "changed around the view"; return colours(part)


def ordered(c, file, view, pieces=0, shift=0, fail_at=0, error=0):
    """the call that shows this file, in one go or in pieces of so many bytes"""
    at = c.put(file, 32, shift)
    if not pieces: return "jpeg_draw", c.put(struct.pack("<4I", at, len(file), 0, 0)), view
    return "draw_pieces", c.put(struct.pack("<4IiI", at, len(file), 0, fail_at, error, 0)), c.put(pieces), pieces, view


def shown(c, file, w=320, h=240, zoom=100, x=500, y=500, pieces=0, shift=0, fail_at=0, error=0, **place):
    """(result, what is in the view now)"""
    c.clear(); k = Canvas(c, w, h, **place); r = c.call(*ordered(c, file, k.view(zoom, x, y), pieces, shift, fail_at, error)); return r, k.result()


def in_both_ways(c, file, w=320, h=240, pieces=2048, **more):
    """in one go from an odd address and in pieces: the same"""
    r, a = shown(c, file, w, h, shift=len(file) % 32 | 1, **more); assert r == 0, r; r, b = shown(c, file, w, h, pieces=pieces, **more)
    assert r == 0 and (a == b).all(), "in pieces: %s" % r; return a


def samplings(kinds, views=((320, 240), (96, 72), (317, 201), (64, 100))):
    c = Camera(); n = 0; p = []
    for i, (w, h) in enumerate(((16, 16), (17, 23), (40, 40), (100, 75), (160, 120), (321, 239), (656, 496), (650, 490), (479, 641), (1100, 700))):
        for k, kind in enumerate(kinds):
            file = make_file(kind, w, h, w + k, (90, 75, 60, 95, 40)[(i + k) % 5], (0, 1, 7, w // 16 + 1)[(i + k) % 4]); im = opened(file); assert im.size == (w, h)
            c.clear(); at = c.put(file, 32, 3); size = c.put(8)
            assert c.call("jpeg_size", at, len(file), size, size + 4) == 0 and struct.unpack("<2I", c.m.read(size, 8)) == (w, h)
            for v in views[:2] if w > 600 else views: a = in_both_ways(c, file, *v); p.append(best(a, im, 37, "%s %dx%d in %dx%d" % (kind, w, h, *v)))
            if w == 650: keep("shown_%s_650x490" % kind, in_both_ways(c, file))
            n += 1
    c.fine(); return "%d files, %d views, at least %.0f dB" % (n, len(p), min(p))


@test
def showing_colour(): return samplings(("444", "422", "420"))
@test
def showing_others(): return samplings(("411", "440", "grey"))


@test
def showing_variants():
    """qualities, optimised tables, long Exif, restart markers of all kinds, very wide and very high pictures"""
    c = Camera(); p = []; exif = b"Exif\0\0II*\0\x08\0\0\0\0\0" + bytes(range(256)) * 234
    for i, q in enumerate((1, 3, 10, 25, 50, 85, 100)):
        file = make_file(KINDS[i % 3], 400, 300, i, q, optimize=bool(i & 1))
        p.append(best(in_both_ways(c, file), opened(file), 42, "quality %d" % q))
    for kind in "444", "420", "grey":
        file = make_file(kind, 500, 400, 5, 80, optimize=True, exif=exif); assert len(file) > 60000
        p.append(best(in_both_ways(c, file, pieces=0x10000), opened(file), 42, "Exif, " + kind))
    for kind in KINDS:
        for interval in 1, 3, 100, 65535:
            file = make_file(kind, 200, 160, interval, 70, interval)
            p.append(best(in_both_ways(c, file), opened(file), 42, "%s with an interval of %d" % (kind, interval)))
    for w, h in (8176, 16), (8160, 16), (8000, 33), (3000, 20), (20, 3000), (33, 8000), (16, 8176), (1, 1), (2, 1), (1, 50), (50, 1), (7, 9), (1, 2000):
        for kind in ("420", "444", "grey") if w <= 8160 else ("420", "422"):
            file = make_file(kind, w, h, 3, 90, waves=3); a = in_both_ways(c, file)
            p.append(best(a, opened(file), 42, "%s %dx%d" % (kind, w, h))) if min(w, h) > 2 else None
    c.fine(); return "%d files, at least %.0f dB" % (len(p), min(p))


@test
def showing_large():
    """a photo of 48 million dots from the card in pieces, as a whole and enlarged"""
    c = Camera(); a = np.asarray(Image.fromarray(photo(1000, 750, 7, 9)).resize((8000, 6000), Image.BICUBIC)); file = saved(a, quality=50, subsampling=2); im = opened(file); text = []
    for zoom, x, y in (100, 500, 500), (800, 1000, 1000):
        r, v = shown(c, file, zoom=zoom, x=x, y=y, pieces=0x8000); assert r == 0; best(v, im, 39, "zoom %d" % zoom, zoom, x, y); keep("large_%d" % zoom, v)
        text.append("%.0f" % (c.us[0] / 1000))
    c.fine(); return "%d KB, %s ms with the speeds of the model" % (len(file) // 1024, " and ".join(text))


@test
def showing_zoom():
    """100 to 800 percent, the middle, all corners, and points outside of the picture"""
    c = Camera(); p = []
    for i, (w, h) in enumerate(((160, 120), (1024, 768), (480, 640), (650, 490), (1200, 300))):
        file = make_file(KINDS[i], w, h, i, 85, waves=max(w, h) / 24); im = opened(file)              # fine enough that one dot more or less is seen at 800 percent
        for zoom in 100, 130, 200, 333, 400, 800:
            for x, y in ((500, 500), (0, 0), (1000, 0), (0, 1000), (1000, 1000), (270, 640)) if zoom > 100 else ((500, 500), (0, 1000)):
                r, a = shown(c, file, zoom=zoom, x=x, y=y, shift=x % 7); assert r == 0; p.append(best(a, im, 42, "%dx%d, %d percent, %d, %d" % (w, h, zoom, x, y), zoom, x, y))
        for x, y, like in (5000, 1 << 31, (1000, 1000)), (1001, 0, (1000, 0)): assert (shown(c, file, zoom=400, x=x, y=y)[1] == shown(c, file, zoom=400, x=like[0], y=like[1])[1]).all()
        for zoom in 50, 25: r, a = shown(c, file, zoom=zoom); assert r == 0; best(a, im, 40, "%d percent" % zoom, zoom)
        for zoom in 0, 1, 1 << 20, 0xFFFFFFFF: assert shown(c, file, zoom=zoom, x=300, y=900)[0] == 0
    c.fine(); return "%d views, at least %.0f dB" % (len(p), min(p))


@test
def showing_targets():
    """a view at any place of a larger picture: nothing around it changes, and the content does not depend on the place"""
    c = Camera(); n = 0; file = make_file("420", 320, 240, 4); im = opened(file)
    for w, h in (100, 75), (96, 72), (317, 40), (64, 64), (15, 11), (1, 1), (3, 200):
        first = None
        for line, left, top, shift in (320, 0, 0, 0), (320, 1, 2, 0), (333, 7, 1, 0), (336, 16, 3, 0), (400, 80, 0, 2), (328, 8, 5, 16), (1000, 640, 9, 30), (w, 0, 0, 0), (w + 1, 1, 1, 6):
            r, a = shown(c, file, w, h, line=line, lines=h + top + 3, left=left if left + w <= line else 0, top=top, shift=shift); assert r == 0, (w, h, line, r)
            n += 1; first = a if first is None else first; assert (a == first).all(), (w, h, line, left, top, shift)
        if min(w, h) > 10: best(first, im, 44, "%dx%d" % (w, h))
    good = [0, 320, 320, 240, 100, 500, 500]; source = ordered(c, file, 0)[1]
    for i, v in (1, 319), (2, 0), (3, 0), (1, 8177), (2, 0xFFFFFFFF), (3, 8177):
        o = list(good); o[i] = v; c.clear(); k = Canvas(c, 320, 240); o[0] = k.to; source = ordered(c, file, 0)[1]
        assert c.call("jpeg_draw", source, c.put(struct.pack("<7I", *o))) == E_BAD_DATA and (k.result() == colours(k.noise)).all(), (i, v)
    c.fine(); return "%d views" % n


def variants(file):
    """the same file in other words. The picture has to stay exactly the same"""
    parts, data = split(file); get = lambda k: [d for j, d in parts if j == k]; others = [p for p in parts if p[0] not in (0xDB, 0xC4, 0xC0, 0xDA)]
    q, t, (f,), (s,) = get(0xDB), get(0xC4), get(0xC0), get(0xDA)
    q = b"".join(q); q = [q[i:i + 65] for i in range(0, len(q), 65)]; t = [bytes([k]) + d for k, d in tables(t).items()]; app = lambda n, k=0xE1: (k, random.Random(n).randbytes(n))
    yield "all tables in one segment", join(others + [(0xDB, b"".join(q)), (0xC4, b"".join(t)), (0xC0, f), (0xDA, s)], data)
    yield "every table in a segment, behind the size", join([(0xC0, f)] + others + [(0xC4, x) for x in t] + [(0xDB, x) for x in q] + [(0xDA, s)], data)
    moved = bytearray(f); moved[8::3] = bytes(3 - x for x in f[8::3]); scan = bytearray(s); scan[2:-3:2] = bytes(x + 0x22 for x in s[2:-3:2])
    yield "tables with the numbers 2 and 3", join(others + [(0xDB, bytes([3 - x[0]]) + x[1:]) for x in q] + [(0xC4, bytes([x[0] + 2]) + x[1:]) for x in t] + [(0xC0, moved), (0xDA, scan)], data)
    yield "wrong tables first, the right ones later", join([(0xDB, x[:1] + b"\x7F" * 64) for x in q] + parts, data)
    yield "SOF1", join([(0xC1 if k == 0xC0 else k, d) for k, d in parts], data)
    yield "long segments", join([app(65533), app(100, 0xFE), (0xED, b"")] + parts + [], data)
    yield "a file inside of a segment", join([(0xE1, b"Exif\0\0" + file[:60000])] + parts, data)
    yield "fill bytes and rubbish between the segments", b"\xFF\xD8\xFF\xFF" + b"".join(b"\0\1\x02" * (i % 2) + b"\xFF" * i + join([p], b"")[2:] for i, p in enumerate(parts)) + data
    yield "markers without a length", b"\xFF\xD8\xFF\xD8\xFF\1\xFF\xD3\xFF\0" + join(parts, data)[2:]
    yield "rubbish behind the end", file + bytes(range(256)) * 9
    yield "an interval of 0", join([(0xDD, b"\0\0")] + parts, data)


def tables(segments):
    out = {}
    for d in segments:
        while d: n = 17 + sum(d[1:17]); out[d[0]] = d[1:n]; d = d[n:]
    return out


@test
def showing_tables():
    """the same file in many variants; and what belongs to it may be missing: the Huffman tables, like in films of other cameras"""
    c = Camera(); n = 0
    for kind in "420", "444", "grey":
        file = make_file(kind, 200, 120, 2, 85); right = in_both_ways(c, file); best(right, opened(file), 42, kind)
        for what, f in variants(file): a = in_both_ways(c, f, pieces=0x20000); assert (a == right).all(), (kind, what); n += 1
        parts, data = split(file); a = in_both_ways(c, join([p for p in parts if p[0] != 0xC4], data)); assert (a == right).all(), "without Huffman tables"
        f = make_file(kind, 200, 120, 2, 85, optimize=True); assert not (tables(d for k, d in split(f)[0] if k == 0xC4) == standard())
        assert (in_both_ways(c, f) == right).all(), "optimised"; n += 2
    parts, data = split(saved(Image.fromarray(photo(200, 120)).convert("L"), quality=85)); f = [(k, d[:7] + b"\x22" + d[8:] if k == 0xC0 else d) for k, d in parts]
    assert (in_both_ways(c, join(f, data)) == in_both_ways(c, join(parts, data))).all(), "grey with factors"
    c.fine(); return "%d variants" % n


@test
def showing_grey():
    """grey files: exactly like the same picture as a file with colours, also full of noise and in tiny pieces"""
    c = Camera(); n = 0; r = np.random.default_rng(5); quick = {"zoom": 300, "x": 800, "y": 900}
    for i, (w, h, quality, noise) in enumerate(((160, 128, 85, 0), (200, 151, 100, 90), (97, 64, 100, 128), (320, 240, 30, 10), (8, 8, 90, 0), (17, 130, 97, 60), (640, 480, 75, 5))):
        a = Image.fromarray(np.clip(photo(w, h, i, max(1, w / 30)) + r.normal(0, noise, (h, w, 1)), 0, 255).astype(np.uint8)).convert("L")
        for more in {}, {"optimize": True}, {"restart_marker_blocks": 1}, {"restart_marker_blocks": 13, "optimize": True}:
            grey, colour = saved(a, quality=quality, **more), saved(a.convert("RGB"), quality=quality, subsampling=0); right = shown(c, colour)[1]
            for pieces in (0, 1024, 1056, 0x8000) if w < 200 else (0, 0x1000):
                e, v = shown(c, grey, pieces=pieces, shift=n % 32); assert e == 0 and (v == right).all(), (w, h, more, pieces, e); n += 1
        assert (shown(c, grey, **quick)[1] == shown(c, colour, **quick)[1]).all(), (w, h, "a part of it")
    c.fine(); return "%d views" % n


def ycc_of(file):
    """Y, Cb, Cr of every dot as they are in the file. Read with whole MCUs like the decoder does it: at the edge of a picture Pillow mixes the colours of the last lines in another way"""
    parts, data = split(file); f = next(d for k, d in parts if k == 0xC0); H = f[1] << 8 | f[2]; n = 8 * (f[7] & 15) if f[5] == 3 else 8; f = f[:1] + struct.pack(">H", -(-H // n) * n) + f[3:]
    im = Image.open(io.BytesIO(join([(k, f if k == 0xC0 else d) for k, d in parts], data))); im.draft("YCbCr" if len(im.layer) == 3 else "L", im.size); a = np.asarray(im)[:H]
    return a if a.ndim == 3 else np.stack([a, a * 0 + 128, a * 0 + 128], -1)


def picture_of(u, W, H):
    """what the decoder has made of the last file. If there is something behind the last MCU of a line, it has only one colour"""
    a = u.picture; n = -(-W // 8) * 8; rest = a[:, n:]; assert a.shape[1] % 32 == 0 and a.shape[1] - n < 32 and 0 <= len(a) - H < 16, a.shape
    assert (rest == rest[:, :1]).all(), "the empty MCUs are not empty"; return a[:H, :W]


def strict(file, everything=True):
    """reads the data of a file without restart markers as the standard says and accepts no mistake: only codes that exist, 64 numbers in a block, all MCUs, and if everything: the brightness is possible, then ones up to the end of the byte and the end marker"""
    parts, data = split(file); f = next(d for k, d in parts if k == 0xC0); end = data.index(b"\xFF\xD9"); assert not any(data[end + 2:]); codes = {}; at = 0; dc = [0] * 3
    bits = "".join(format(b, "08b") for b in data[:end].replace(b"\xFF\0", b"\xFF")); across, down = (-(-(f[i] << 8 | f[i + 1]) // 8 // (n or 1)) for i, n in ((3, f[7] >> 4), (1, f[7] & 15)))
    for kind, t in tables(d for k, d in parts if k == 0xC4).items():
        code = i = 0
        for n in range(16):
            for _ in range(t[n]): codes[kind, format(code, "0%db" % (n + 1))] = t[16 + i]; code += 1; i += 1
            code *= 2
    def number(table):
        nonlocal at; n = next((n for n in range(1, 17) if (table, bits[at:at + n]) in codes), 0); assert n, "no code"; v = codes[table, bits[at:at + n]]; at += n + (v & 15); x = bits[at - (v & 15):at]
        assert len(x) == v & 15, "the data end too early"; return v >> 4, v & 15, 0 if not x else int(x, 2) - (0 if x[0] == "1" else (1 << len(x)) - 1)
    for part in ([0] * ((f[7] >> 4) * (f[7] & 15)) + [1, 2] * (f[5] == 3)) * across * down:
        zeros, size, v = number(part > 0); assert not zeros and size < 12; dc[part] += v; assert not everything or -1024 <= dc[part] < 1024, "the brightness of a block is %d" % dc[part]; k = 1
        while k < 64:
            zeros, size, v = number(0x10 + (part > 0))
            if not size and zeros < 15: assert not zeros; break
            k += zeros + 1; assert k <= 64, "%d numbers in a block" % k
    assert not everything or len(bits) - at < 8 and "0" not in bits[at:], "%d bits are left: %s" % (len(bits) - at, bits[at:at + 20])


NARROW = "444", "440", "grey"
@test
def showing_narrow():
    """MCUs of 8 dots: with every width the decoder gets lines with a multiple of 32, and in them exactly the picture of the file, with all kinds of markers and tables"""
    c = Camera(); u = c.m.part(Jpeg1); n = 0; p = []
    for w in 8, 40, 104, 112, 1080:
        across = (w + 7) // 8
        for kind in NARROW:
            for h, interval in ((80, 0), (77, 0), (100, 1), (100, 7), (100, across), (100, 3 * across), (100, 2 * across + 1), (90, 65535)) if w < 1000 else ((200, 0), (200, 100)):
                more = {"optimize": True} if n % 3 == 0 and kind != "440" else {}; file = make_file(kind, w, h, w + h, (95, 75, 40)[n % 3], interval, waves=max(2, w / 60), **more)
                a = in_both_ways(c, file, pieces=(1024, 4096, 0x8000)[n % 3]); n += 1; p.append(best(a, opened(file), 37, "%s, %d wide, an interval of %d" % (kind, w, interval)))
                assert (picture_of(u, w, h) == ycc_of(file)).all(), "%s, %d wide, an interval of %d: the decoder has got another picture" % (kind, w, interval)
                if h in (80, 200): keep("narrow_%s_%d" % (kind, w), a)
                if interval == 7: strict(u.file); f = re.sub(b"\xFF([\xD0-\xD7])", b"\xFF\xFF\xFF\\1", file); assert (f != file or across * h < 900) and (in_both_ways(c, f, pieces=1024 + 32 * w) == a).all(), "fill bytes in front of the markers"
    for w in range(1, 100):
        kind = NARROW[w % 3]; file = make_file(kind, w, 24, w, 85, (0, 5, 1, 0, 2)[w % 5], waves=3); r, a = shown(c, file, zoom=(100, 300)[w % 2])
        assert r == 0 and (picture_of(u, w, 24) == ycc_of(file)).all(), (kind, w, r)
    c.fine(); return "%d files, at least %.0f dB, and 99 widths" % (n, min(p))


@test
def showing_narrow_damaged():
    """files that have to be written again and are damaged. Between two markers something may be wrong or grey, everything else is exactly right; without markers everything in front of the damage"""
    c = Camera(); u = c.m.part(Jpeg1); r = random.Random(4); count = {0: 0, E_BAD_DATA: 0}; markers = lambda f: re.findall(b"\xFF+[\xD0-\xD7]", f)
    for kind, w, h in ("444", 72, 64), ("440", 104, 96), ("grey", 200, 80), ("444", 8, 200), ("grey", 256, 64):
        high = 16 if kind == "440" else 8; across, down = (w + 7) // 8, -(-h // high); mcu = lambda i: np.s_[i // across * high:i // across * high + high, i % across * 8:i % across * 8 + 8]
        n = 1 if kind == "440" else 3                       # Pillow mixes the colours of two MCUs that are above each other
        for interval in 0, 5, across, across * 2 - 1:
            file = make_file(kind, w, h, w, 85, interval, waves=5); right = ycc_of(file)[..., :n]; start = len(file) - len(split(file)[1]); each = interval or across * down; assert shown(c, file)[0] == 0
            marks = [start] + [start + m.end() for m in re.finditer(b"\xFF[\xD0-\xD7]", file[start:])]; assert len(marks) == -(-across * down // each)
            for how in "cut", "noise", "FF", "marker", "gone":
                k = r.randrange(len(marks)); end = marks[k + 1] - 2 if k + 1 < len(marks) else len(file) - 2; at = r.randrange(marks[k], end - 1); f = bytearray(file); m = min(12, end - at)
                if how == "cut": del f[at:]
                elif how == "gone": del f[at:end]
                else: f[at:at + m] = {"noise": bytes(r.randrange(255) for _ in range(m)), "FF": b"\xFF" * m, "marker": b"\xFF\x9D" + bytes(m - 2)}[how]
                if how != "cut" and len(markers(f[start:])) != len(marks) - 1: continue      # by chance it looks like one more marker: then everything behind it is in a wrong place
                e, _ = shown(c, bytes(f), pieces=1024 if start < 1024 < at and r.random() < .5 else 0); strict(u.file); a = picture_of(u, w, h)[..., :n]; what = "%s %dx%d, interval %d, %s in part %d" % (kind, w, h, interval, how, k)
                assert e in count, (what, e); count[e] += 1; same = [(a[mcu(i)] == right[mcu(i)]).all() for i in range(across * down)]
                wrong = [i for i, x in enumerate(same) if not x and (i // each < k or i // each > k and how != "cut")]; assert not wrong, "%s: %s are wrong, too" % (what, wrong[:5])
                if how == "cut":
                    good = (same + [False]).index(False); assert e == E_BAD_DATA or good >= across * down - 1, (what, e, good); assert good >= k * each, (what, good)
                    assert all((a[mcu(i)] == 128).all() for i in range(good + 1, across * down)), what + ": not grey behind the damage"
    y, x = np.mgrid[:48, :40]; wrong_bits = {0: 0, E_BAD_DATA: 0}
    for kind in NARROW:                                     # one wrong bit: if a block has nearly all of the 64 numbers there are soon too many of them, and what was white gets lighter than that
        for a in np.random.default_rng(5).integers(0, 256, (48, 40, 3), np.uint8), np.stack([(x // 8 + y // 8) % 2 * 255] * 3, -1).astype(np.uint8):
            file = file_of(kind, a, 100); start = len(file) - len(split(file)[1])
            for i in range(25):
                f = bytearray(file); at = r.randrange(start, len(file) - 2); f[at] ^= 1 << r.randrange(8); wanted = 0
                if 255 in file[at - 1:at + 1] + f[at:at + 1]: continue
                try: strict(bytes(f), False)
                except AssertionError: wanted = E_BAD_DATA
                e, _ = shown(c, bytes(f)); assert e == wanted, (kind, i, at, e, wanted); wrong_bits[e] += 1; strict(u.file)
    assert min(wrong_bits.values()) > 20, wrong_bits
    c.fine(); return "%d files, %d of them were called damaged; %d with a wrong bit, %d of them can still be read" % (sum(count.values()), count[E_BAD_DATA], sum(wrong_bits.values()), wrong_bits[0])


@test
def rewriting_extremes():
    """black and white next to each other: the largest numbers and the longest codes. And files without a code for the end of a block, which the empty MCUs need"""
    c = Camera(); u = c.m.part(Jpeg1); n = 0; r = np.random.default_rng(2); never = 0
    def right(file, w, h, what): e, _ = shown(c, file, pieces=1024 * (len(file) > 3000)); assert e == 0 and (picture_of(u, w, h) == ycc_of(file)).all(), (what, w, h, e); strict(u.file)
    for w in 40, 104, 56:
        y, x = np.mgrid[:48, :w]
        for what, a in ("blocks", x // 8 + y // 8), ("dots", r.integers(0, 2, (48, w))), ("stripes", x // 4 + y // 16), ("lines", y // 3), ("one dot in 7", (x + 3 * y) % 7 == 0):
            a = np.stack([a % 2, (a + (x > w // 2)) % 2, a % 2], -1).astype(np.uint8) * 255
            for kind in NARROW:
                for interval in 0, 3: file = file_of(kind, a, 100, interval, **({"optimize": True} if interval and kind != "440" else {})); right(file, w, 48, kind + ", " + what); n += 1
    for w, h in (8, 8), (40, 8), (16, 16):
        for kind in "444", "grey":
            for i in range(50):
                file = file_of(kind, r.integers(0, 256, (h, w, 3), np.uint8), 100, optimize=True); t = tables(d for k, d in split(file)[0] if k == 0xC4)
                if not any(0 in d[16:] for k, d in t.items() if k > 15): right(file, w, h, kind + " without an end"); never += 1; break
    assert never == 6, never; c.fine(); return "%d files, and %d without a code for the end" % (n, never)


@test
def rewriting_speed():
    """how long the processor needs for files that it has to write again"""
    c = Camera(); text = []; names = [k for k in S if k.startswith(("rewrite_", "code_"))]
    for kind, w, h, quality in ("grey", 160, 128, 90), ("444", 168, 128, 75), ("444", 168, 128, 95), ("440", 168, 128, 90):
        file = make_file(kind, w, h, 3, quality, waves=20); _, cycles = counted(c, lambda: shown(c, file), *names); text.append("%s with quality %d: %.0f" % (kind, quality, cycles / len(file))); assert cycles < 400 * len(file), text
    c.fine(); return "cycles for each byte: " + ", ".join(text)


def foreign():
    """files that the units cannot decode, and things that are no JPEG files"""
    a = photo(64, 48, 1, 3); file = saved(a, quality=80, subsampling=2); parts, data = split(file)
    change = lambda k, f: join([(j, f(bytearray(d)) if j == k else d) for j, d in parts], data)
    def put(i, *v): return lambda d: d[:i] + bytes(v) + d[i + len(v):]
    for kind in "444", "440", "411", "grey": yield "%s, lines of more than 8176 dots" % kind, make_file(kind, 8161, 8, waves=3)
    yield "progressive", saved(a, progressive=True); yield "CMYK", saved(Image.fromarray(a).convert("CMYK"))
    for kind in {*range(0xC2, 0xD0)} - {0xC4}: yield "SOF%d" % (kind - 0xC0), join([(kind if k == 0xC0 else k, d) for k, d in parts], data)
    yield "12 bits", change(0xC0, put(0, 12)); yield "no height", change(0xC0, put(1, 0, 0)); yield "no width", change(0xC0, put(3, 0, 0))
    yield "too wide", change(0xC0, put(3, 0x1F, 0xF1)); yield "too high", change(0xC0, put(1, 0x1F, 0xF1))
    for v in 0x00, 0x14, 0x24, 0x42, 0x31, 0x13, 0x44, 0x88, 0xFF: yield "factors %02X" % v, change(0xC0, put(7, v))
    yield "factors of Cb", change(0xC0, put(10, 0x21)); yield "factors of Cr", change(0xC0, put(13, 0x12)); yield "two parts", change(0xC0, put(5, 2))
    yield "255 parts", change(0xC0, put(5, 255)); yield "short SOF", change(0xC0, lambda d: d[:7])
    yield "16 bit divisors", join([(k, bytes([0x10 | d[0]]) + b"".join(bytes([0, x]) for x in d[1:]) if k == 0xDB else d) for k, d in parts], data)
    yield "no divisors", join([p for p in parts if p[0] != 0xDB], data); yield "no SOF", join([p for p in parts if p[0] != 0xC0], data); yield "no SOS", join(parts[:-1], b"\xFF\xD9")
    yield "one colour in the scan", change(0xDA, lambda d: b"\1\1\0\0\x3F\0"); yield "empty SOS", change(0xDA, lambda d: b"")
    yield "short SOS", change(0xDA, lambda d: d[:7]); yield "other tables for Cr", change(0xDA, put(6, 0x00))
    yield "Huffman table that is missing", change(0xDA, put(2, 0x22)); yield "too many codes", join([(k, b"\0" + b"\3" + bytes(15) + bytes(3) if k == 0xC4 else d) for k, d in parts], data)
    yield "too many values", join([(k, b"\0" + bytes(8) + b"\x20" + bytes(7) + bytes(32) if k == 0xC4 else d) for k, d in parts], data)
    yield "values are missing", join([(k, d[:20] if k == 0xC4 else d) for k, d in parts], data)
    yield "table 4", join([(k, b"\4" + d[1:] if k == 0xC4 else d) for k, d in parts], data)
    for n in 0, 1, 2, 3, 20, 100, len(file) - len(data) - 1, len(file) - len(data): yield "only %d bytes" % n, file[:n]
    yield "segment with length 0", file[:2] + b"\xFF\xE0\0\0" + file[2:]; yield "segment that is longer than the file", file[:2] + b"\xFF\xE0\xFF\xFF" + file[2:]
    yield "end at once", b"\xFF\xD8\xFF\xD9" + bytes(100)
    b = io.BytesIO(); Image.fromarray(a).save(b, "PNG"); yield "PNG", b.getvalue(); yield "zeros", bytes(5000); yield "FF", b"\xFF" * 5000
    yield "FF D8 and FF", b"\xFF\xD8" + b"\xFF" * 5000; yield "FF D8 and zeros", b"\xFF\xD8" + bytes(5000); yield "text", b"hello " * 900


@test
def refusing():
    """foreign files: refused at once, the view gets black, nothing around it changes. jpeg_size says the same, and needs exactly the bytes up to the data"""
    c = Camera(); n = 0; size = c.put(8)
    for what, file in foreign():
        for pieces in 0, 0x20000:
            r, a = shown(c, file, 100, 75, line=128, lines=80, left=5, top=2, pieces=pieces, shift=1); assert r == E_BAD_DATA or pieces and r == E_FULL, (what, r)
            assert not a.any() and c.us[-1] < 20000, (what, c.us)
        c.clear(); at = c.put(file or b"\0"); size = c.put(8); r = c.call("jpeg_size", at, len(file), size, size + 4); assert r in (E_BAD_DATA, E_FULL), (what, r); n += 1
    for file in make_file("420", 300, 200), make_file("grey", 33, 44), make_file("444", 8160, 16, optimize=True, waves=3):
        c.clear(); at = c.put(file); size = c.put(8); start = len(file) - len(split(file)[1])
        r = c.calls(*[("jpeg_size", at, i, size, size + 4) for i in range(0, start + 1, 7)]); assert set(r) == {E_FULL}
        assert c.calls(("jpeg_size", at, start, size, size + 4), ("jpeg_size", at, start + 1, size, size + 4)) == [E_FULL, 0]
        assert struct.unpack("<2I", c.m.read(size, 8)) == opened(file).size
    c.fine(); return "%d files" % n


@test
def reading():
    """whatever the lengths in a file say, or wherever it is cut: the processor reads nothing outside of the data"""
    c = Camera(); r = random.Random(3); at = c.put(100000); size = c.put(8); inside = [0, 0]; wrong = []; n = 0
    def seen(u, kind, a, k, v, _):
        if a < inside[0] or a + k > inside[1]: wrong.append("%d bytes at %d of %d" % (k, a - inside[0], inside[1] - inside[0]))
    c.m.u.hook_add(UC_HOOK_MEM_READ, seen, None, at, at + 99999)
    good = [make_file(k, 40, 30, 1, 70, i, **m) for k, i, m in (("420", 0, {}), ("grey", 0, {}), ("grey", 4, {"optimize": True}), ("444", 3, {"optimize": True}), ("411", 0, {}))]
    view = Canvas(c, 48, 40).view()
    for i in range(1500):
        f = bytearray(good[i % 5]); start = len(f) - len(split(bytes(f))[1]); places = [k for k in range(2, start - 4) if f[k] == 0xFF and f[k + 1] > 0xBF]                     # where segments begin
        for _ in range(r.choice((0, 1, 1, 2))): k = r.choice(places); f[k + r.choice((2, 3, 3, 4, 5, 21))] = r.choice((0, 1, 2, 255, r.randrange(256)))
        if r.random() < .6: del f[r.choice((r.randrange(len(f)), r.randrange(start), start + r.randrange(-3, 4))):]
        if len(f) < 2: continue
        shift = 32 + i % 9; inside[:] = [at + shift, at + shift + len(f)]; c.m.write(at + shift, bytes(f)); call = ("jpeg_size", at + shift, len(f), size, size + 4)
        if c.call(*call) == 0 and i % 5 in (1, 2, 3) or i % 25 == 0: assert c.call("jpeg_draw", c.put(struct.pack("<4I", at + shift, len(f), 0, 0)), view) in (0, E_BAD_DATA); n += 1
        assert not wrong, (i, wrong[:3])
        if i % 100 == 99: c.fine()
    return "1500 heads, %d of them drawn" % n


def damaged(part):
    """500 files that are changed, cut or full of noise, among them always a good one"""
    r = random.Random(part); c = Camera()
    good = [make_file(k, w, h, w, 80, i) for k, w, h, i in (("420", 100, 75, 0), ("422", 64, 64, 5), ("444", 90, 40, 0), ("grey", 120, 90, 8),
                                                            ("411", 128, 40, 3), ("440", 50, 90, 0), ("grey", 77, 60, 0))]
    right = [shown(c, f, 64, 48)[1] for f in good]; count = {}
    for _ in range(10):
        c.clear(); todo = []; calls = []
        for i in range(50):
            f = bytearray(r.choice(good)); start = len(f) - len(split(bytes(f))[1]); kind = r.randrange(7)
            if kind < 3:
                for _ in range(r.choice((1, 1, 2, 5, 20))): f[r.randrange(*((0, len(f)), (start, len(f)), (2, start))[kind])] = r.choice((0, 0xFF, 0xD9, r.randrange(256), r.randrange(256)))
            elif kind == 3: del f[r.randrange(len(f)):]
            elif kind == 4: f[start:] = r.randbytes(len(f) - start)
            elif kind == 5: k = r.randrange(start, len(f)); del f[k:k + r.randrange(1, 300)]
            else: k = r.randrange(len(f)); f[k:k + 40] = r.randbytes(40)
            for file, j in ((bytes(f), None), (good[i % 7], i % 7)):
                k = Canvas(c, 64, 48, line=70 + i % 11, lines=52, left=3, top=2, seed=i)
                calls.append(ordered(c, file, k.view(r.choice((100, 100, 300)) if j is None else 100, r.randrange(1001), r.randrange(1001)), r.choice((0, 0, 1024, 0x10000)), r.randrange(32)))
                todo.append((k, j))
        for x, (k, j) in zip(c.calls(*calls), todo):
            v = k.result(); assert (x == 0 and (v == right[j]).all()) if j is not None else x in (0, E_BAD_DATA, E_FULL), (x, j)
            count[x] = count.get(x, 0) + (j is None)
        assert max(c.us) < 300000, max(c.us)
    c.fine(); return "%d were shown completely, %d in part or not at all, %d heads were incomplete" % (count.get(0, 0), count.get(E_BAD_DATA, 0), count.get(E_FULL, 0))


@test
def damaged_1(): return damaged(1)
@test
def damaged_2(): return damaged(2)
@test
def damaged_3(): return damaged(3)
@test
def damaged_4(): return damaged(4)


# ------------------------------------------------------------------ units that do not do what they should

class Eager(Jpeg1):
    """fetches the file while it is working, so it may need the next piece and the next place at the same moment, and it shows the first part of a file that ends too early.
    `file`: the complete one (the model itself decodes only when it has got everything)"""
    file = None
    def step(self):
        try: x = next(self.steps)
        except StopIteration: self.steps = self.at = None; return
        if isinstance(x, str): x = (FLAG[x],)
        if isinstance(x, tuple): self.waits = sum(x); self.at = None; [self.raise_flag(f) for f in x]
        else: self.at = self.m.cycles + int(x) + 100

    def go_on(self):
        if self.steps and self.waits and not self.flags & self.waits and self.r[0x23E0] & self.waits == self.waits: self.waits = 0; self.step()

    def decode(self, v): return self.pieces() if self.file and self.r[0x238C] else super().decode(v)
    def pieces(self):
        w, h = self.rounded(); a = np.asarray(opened(self.file).convert("RGB")); a = np.pad(a, ((0, h - a.shape[0]), (0, w - a.shape[1]), (0, 0)), "edge")
        out = packed422(a); size = w * 64; to = self.r[0x2380]; blocks = len(out) // size + (len(out) % size > 0)
        self.blocks = 0; right = split(self.file)[1]; got = b""; fetch = lambda: self.m.read(self.r[0x23CC] & 0x7FFFFF, self.r[0x238C] & 0xFFFFFF); got += fetch(); self.both = 0
        for k in range(blocks):
            while len(got) < len(right) * (k + 1) // blocks: yield 500; yield (8,); got += fetch()
            yield 3000; d = out[k * size:(k + 1) * size]; at = to + (k & 1) * size; self.m.write(at & 0x7FFFFF, d); self.m.part(Cache).unit_wrote(at, len(d)); self.blocks = k + 1
            if k + 1 == blocks: break
            if len(got) < len(right) * (k + 2) // blocks: self.both += 1; yield 4, 8; got += fetch()
            else: yield (4,)
        self.wrong = got[:len(right)] != right; self.raise_flag(2)


@test
def broken_pieces():
    """a decoder that wants a new piece and a new place at the same time: gets every byte of the file in the right order"""
    c = Camera(Eager); u = c.m.part(Jpeg1); n = 0
    for w, h, piece in (320, 240, 1024), (640, 480, 2048), (650, 490, 4096), (320, 200, 32768), (1000, 700, 0x10000), (640, 480, 1056):
        file = u.file = make_file("422", w, h, w, 92); u.both = u.wrong = 0; r, a = shown(c, file, pieces=piece); assert r == 0 and not u.wrong, (r, w, piece)
        best(a, opened(file), 36, "%dx%d" % (w, h)); n += u.both
    assert n > 10; c.fine(); return "%d times both at once" % n


class Noisy(Jpeg1):
    """sets the error flag after every block of good files, and it cannot be switched off as an interrupt. Nobody knows when the real one sets it, it was only seen at the end"""
    def irq_active(self, n): return self.flags & (self.r.get(0x23E0, 0) | 16)
    def decode(self, v):
        for x in super().decode(v):
            yield x
            if self.file_is_there: self.raise_flag(16)
    file_is_there = property(lambda self: not self.waits)


@test
def broken_flag():
    """the error flag says nothing: good files are shown completely"""
    c = Camera(Noisy); n = 0; c.limit = 300
    for kind in KINDS:
        for interval in 0, 5: file = make_file(kind, 330, 250, 3, 80, interval); a = in_both_ways(c, file); best(a, opened(file), 42, kind); assert c.us[0] < 100000, c.us; n += 1
    c.fine(); return "%d files" % n


class Faulty(Jpeg1):
    """after so many good blocks: "silent" hangs, "early" says that it is done, "hungry" wants more data for ever"""
    after, how = None, ""
    def decode(self, v):
        n = 0
        for x in super().decode(v):
            if self.after == n and x != "piece" and not isinstance(x, str): break
            yield x; n += x == "block"
        else: return
        yield 1000
        if self.how == "early": self.raise_flag(2)
        while self.how == "hungry": yield "piece"
        self.hung = self.how == "silent"; yield 10 ** 12


def upper(found, right, H, lines, what):
    """of a source with H lines only the first `lines` were good: they are shown like in `right`, everything behind them is grey"""
    m = right.shape[0]; rows = [int((i + 1) * H / m) <= lines for i in range(m)]; k = sum(rows); assert (found[:k] == right[:k]).all(), "%s: the good part is different" % what
    grey = found[-(-lines * m // H) + 1:]; assert not grey.size or np.abs(grey - 128).max() < 8, "%s: the rest is not grey" % what


@test
def broken_decoder():
    """faults in the middle of a picture: what was good is shown, the rest is grey, the next file is right"""
    c = Camera(Faulty); u = c.m.part(Jpeg1); n = silent = slow = 0; u.hung = True                          # the first file: somebody else has left it like this
    for kind, w, h in ("420", 320, 240), ("444", 640, 480), ("grey", 320, 160):
        file = make_file(kind, w, h, 6); right = shown(c, file)[1]; (_, _, left, _), (_, _, top, m) = place(w, h, 320, 240)
        for how in "silent", "early", "hungry":
            for after in 0, 1, 2, (h + 31) // 32 - 1:
                for pieces in (0, 4096):
                    if how == "silent" and (pieces or after == 2 or kind == "444"): continue
                    u.after, u.how = after, how; r, a = shown(c, file, pieces=pieces); u.after = None; slow = max(slow, c.us[0]); n += 1; silent += how == "silent"
                    if how == "early" and after == (h + 31) // 32 - 1: assert r == 0; continue                  # it says so itself
                    assert r == E_BAD_DATA, (how, after, r); upper(a[top:top + m], right[top:top + m], h, after * 32, "%s, %s after %d" % (kind, how, after))
                    assert c.us[0] < (1100000 if how == "silent" else 150000), (how, c.us)
        assert (shown(c, file)[1] == right).all()
        if kind == "444": u.after, u.how = 7, "early"; keep("broken_after_7_blocks", shown(c, file)[1]); u.after = None
    c.fine(*["unit d0400000 is silent"] * silent, problems=("flag 8 without its enable bit",)); return "%d faults, at most %.0f ms" % (n, slow / 1000)


class Stuck1(Jpeg1):
    stuck = False
    def read(self, o): return super().read(o) | (0x10 if o == 0x23DC and self.stuck else 0)


@test
def broken_scaler():
    """the scaler stops at any step; the reset of the decoder does not come to an end: the view is black, and everything works again"""
    c = Camera(Broken2, Stuck1); u, d = c.m.part(Scaler), c.m.part(Jpeg1); file = make_file("420", 320, 240, 6); right = shown(c, file)[1]; n = 0
    for fail in 0, 1, 2, 3, 9:
        u.fail, u.seen = fail, 0; r, a = shown(c, file, 100, 75, line=128, lines=80, left=7, top=2); assert r == E_TIMEOUT and not a.any(), (fail, r); u.fail = None
        assert c.us[0] < 1.1e6 and (shown(c, file)[1] == right).all(); n += 1
    d.stuck = True; r, a = shown(c, file); assert r == E_HARDWARE and not a.any() and c.us[0] < 100000; d.stuck = False; assert (shown(c, file)[1] == right).all()
    data = lines420(photo(320, 240)); u.fail, u.seen = 0, 0; c.clear(); k = Canvas(c, 160, 120)
    assert c.call("picture_scale", job(c, c.put(data), P420, 320, 240, (0, 0, 320, 240), k.to, RGB, 160, 120, k.line)) == E_TIMEOUT; u.fail = None; k.result()
    c.fine(*["unit d1300000 is silent"] * (n + 1)); return "%d times" % (n + 2)


@test
def broken_source():
    """the card fails or the file ends in the middle: the error comes back, what has been read is shown"""
    c = Camera(Eager); u = c.m.part(Jpeg1); file = make_file("422", 640, 480, 6, 97, waves=30); start = len(file) - len(split(file)[1]); u.file = file
    r, right = shown(c, file, pieces=8192); assert r == 0; best(right, opened(file), 33); seen = []
    assert len(file) > 100000
    for fail_at, error in (1, E_NOT_THERE), (20000, E_HARDWARE), (len(file) // 2, E_BUSY), (len(file), E_HARDWARE):
        u.file = file; r, a = shown(c, file, pieces=8192, fail_at=fail_at, error=error); lines = u.blocks * 32; seen.append(lines)
        assert r == error and lines <= 480 * fail_at // len(file) + 32, (r, error, lines); upper(a, right, 480, lines, "error at %d" % fail_at)
    for n in start + 1, start + 500, 8192, 8191, 8193, 16384, 65536, len(file) - 1, len(file) - 2:
        u.file = file; r, a = shown(c, file[:n], pieces=8192)
        if n >= 8192: assert r == E_BAD_DATA and c.us[0] < 300000, (n, r, c.us); upper(a, right, 480, u.blocks * 32, "only %d bytes" % n); seen.append(u.blocks * 32)
        else: assert r == 0                                 # no second piece, so it is like a whole file
        if n == 65536: keep("half_a_file", a)
        u.file = None; r, a = shown(c, file[:n]); assert r == 0                              # everything at once: the decoder makes something of the rest
        best(a, opened(file[:n].rstrip(b"\xFF") + b"\xFF\xD9"), 33, "only %d bytes" % n)
    for n in 8192 * 20, 8192 * 20 - 1, 8192 * 19 + 32, 8192 * 19 + 1:
        u.file = file; f = file + b"\0" * (n - len(file)); r, a = shown(c, f, pieces=8192); assert r == 0 and (a == right).all(), (n, r)
    c.fine(); return "21 cases, of 480 lines were good: " + ", ".join(map(str, seen))


@test
def memory():
    """without enough of it every function gives up properly, and nothing gets lost"""
    c = Camera(); file = make_file("420", 640, 480, 6); grey = make_file("grey", 640, 480, 6); right = shown(c, file)[1]; n = 0
    for left in 100, 2000, 30000, 82000, 120000, 160000, 200000:
        largest = c.call("mem_largest"); block = c.call("mem_alloc", largest - left); more = []; assert block > 0
        while True:                                         # the small gaps are filled, too
            size = c.call("mem_largest")
            if size <= left: break
            more.append(c.call("mem_alloc", size - 64))
        for f, w, shift in (file, 320, 0), (grey, 320, 0), (file, 317, 2):
            r, a = shown(c, f, w, 240, line=320, shift=shift); assert r == 0 or r == E_NO_MEMORY and not a.any(), (left, r); n += r != 0
            if left < 82000: assert r, "only %d bytes were enough" % left
            if left == 200000 and w == 320: assert r == 0, "%d bytes were not enough" % left
        for b in [block] + more: c.call("mem_free", b)
    data = lines420(photo(320, 240)); block = c.call("mem_alloc", c.call("mem_largest") - 1000); c.clear(); k = Canvas(c, 301, 200, line=320)
    r = c.call("picture_scale", job(c, c.put(data), P420, 320, 240, (0, 0, 320, 240), k.to, RGB, 301, 200, k.line)); k.result(); c.call("mem_free", block)
    assert r == E_NO_MEMORY, r
    assert (shown(c, file)[1] == right).all(); c.fine(); return "%d times too little" % (n + 1)


# ------------------------------------------------------------------ scaler and colours

def job(c, at, layout, W, H, part, to, to_layout, w, h, line=0): return c.put(struct.pack("<13I", at, layout, W, H, *(x & 0xFFFFFFFF for x in part), to, to_layout, w, h, line))


@test
def scaling():
    """all layouts, smaller, larger and equal, the whole source and parts of it"""
    c = Camera(); p = []
    sizes = ((640, 480), (320, 240)), ((960, 720), (320, 240)), ((640, 480), (640, 480)), ((640, 480), (160, 120)), ((320, 240), (640, 480)), ((160, 120), (400, 300)), \
            ((640, 360), (320, 176)), ((48, 34), (320, 240)), ((1280, 720), (96, 54)), ((320, 240), (16, 240)), ((320, 240), (320, 12))
    parts = None, (0, 0, 160, 120), (160, 120, 160, 120), (33, 17, 95, 61), (200, 100, 120, 140), (0, 7, 320, 30), (311, 0, 9, 240)
    for (W, H), size, part in [(*s, None) for s in sizes] + [((320, 240), s, q) for q in parts[1:] for s in ((320, 240), (96, 72))]:
        for source in P420, P422:
            data = (lines420 if source == P420 else packed422)(photo(W, H, W + size[0], max(1, min(*size, W, H) / 16)))
            a = np.stack((unpack420 if source == P420 else unpack422)(data, W, H), -1); x, y, pw, ph = part or (0, 0, W, H)
            for target in P420, P422, RGB:
                w, h = size; c.clear(); at = c.put(data)
                if target == RGB:
                    w -= len(p) // 3 % 3; k = Canvas(c, w, h, line=w + 16 + len(p) % 5, lines=h + 3, left=len(p) % 7, top=1)
                    assert c.call("picture_scale", job(c, at, source, W, H, (x, y, pw, ph), k.to, RGB, w, h, k.line)) == 0; found = k.result()
                else:
                    n = w * h * (3 if target == P420 else 4) // 2; c.put(b"\x5A" * 32); to = c.put(b"\x5A" * (n + 32))
                    assert c.call("picture_scale", job(c, at, source, W, H, (x, y, pw, ph), to, target, w, h)) == 0
                    assert c.m.read(to - 32, 32) == c.m.read(to + n, 32) == b"\x5A" * 32
                    found = to_rgb(*(unpack420 if target == P420 else unpack422)(c.m.read(to, n), w, h))
                right = a
                for k, there, first, used, dots in (0, H, y, ph, h), (1, W, x, pw, w):
                    mean = used == there and dots < there; right = scaled(right, k, *((0, there / dots) if mean else course(there, first, used, dots, True)), dots, mean)
                right = np.moveaxis(right, -1, 0)
                if target == RGB: right = screen(to_rgb(*right))
                else: q, u = (pack420, unpack420) if target == P420 else (pack422, unpack422); right = to_rgb(*u(q(*map(bytes_of, right)), w, h))
                p.append(same(found, right, 48, "%d -> %d, %s of %dx%d to %dx%d" % (source, target, part or "all", W, H, w, h)))
    c.clear(); at = c.put(153600); to = c.put(153600); good = [at, P422, 320, 240, 0, 0, 320, 240, to, RGB, 160, 120, 160]
    for i, v in (0, at + 16), (1, RGB), (1, 9), (2, 312), (2, 0), (3, 0), (2, 8192), (3, 8192), (4, 1), (4, 0xFFFFFFFF), (5, 1), (6, 0), \
                (6, 321), (7, 0), (7, 0xFFFFFFFF), (9, 5), (10, 0), (11, 0), (12, 159), (10, 8192), (11, 8192):
        o = list(good); o[i] = v; r = c.call("picture_scale", c.put(struct.pack("<13I", *o))); assert r == E_BAD_DATA, (i, v, r)
    for i, v in (8, to + 2), (10, 152), (11, 119), (11, 0):
        o = list(good); o[9] = P420; o[i] = v; r = c.call("picture_scale", c.put(struct.pack("<13I", *o))); assert r == E_BAD_DATA, (i, v, r)
    c.fine(); return "%d pictures, at least %.0f dB; 25 wrong orders" % (len(p), min(p))


@test
def from_rgb():
    """every colour, all sizes, nothing written behind the picture, and how long it takes"""
    c = Camera(); worst = 0
    def convert(v, shift=0):
        h, w = v.shape; c.clear(); at = c.put(v.astype("<u2").tobytes()); n = w * h * 3 // 2; to = c.put(b"\xA5" * (n + 64 + shift), 32, shift)
        c.call("picture_from_rgb", to, at, w, h); assert c.m.read(to + n, 64) == b"\xA5" * 64 and c.m.read(at, w * h * 2) == v.astype("<u2").tobytes()
        return [x.astype(int) for x in unpack420(c.m.read(to, n), w, h)]
    every = np.repeat(np.repeat(np.arange(65536).reshape(256, 256), 2, 0), 2, 1); noise = np.random.default_rng(1).integers(0, 65536, (240, 320)); text = []
    for v in [every, noise] + [noise[:h, :w] for w, h in ((2, 2), (4, 2), (2, 4), (318, 238), (6, 10), (16, 240), (320, 2))]:
        got = convert(v, len(text) % 3); right = ycc(colours(v)); right = [right[0]] + [wider(halves(p, 2, 2), 2, 2) for p in right[1:]]
        e = [g - r for g, r in zip(got, right)]; worst = max([worst] + [np.abs(x).max() for x in e]); assert worst <= 1.3, (v.shape, worst); text.append("")
        if v.size > 70000: assert max(abs(x.mean()) for x in e) < .3, [x.mean() for x in e]
    for v, right in (0, (0, 128, 128)), (0xFFFF, (255, 128, 128)): assert [set(np.unique(p)) for p in convert(np.full((4, 4), v))] == [{x} for x in right], hex(v)
    n, cycles = counted(c, lambda: convert(noise), "picture_from_rgb"); assert 1e6 < cycles <= 1.4e6, cycles
    c.fine(); return "wrong by %.2f at most; 320 x 240: %d instructions, about %.2f million cycles = %.1f ms" % (worst, n, cycles / 1e6, cycles / CLOCK * 1000)


class Buffer(Strict):
    """what the processor has written and may still be in the write buffer (system.md): everything since it was emptied the last time"""
    def __init__(self, m):
        super().__init__(m); self.waiting = set(); m.u.hook_add(UC_HOOK_MEM_WRITE, lambda u, kind, a, n, v, _: self.waiting.add(a >> 4), None, 0, 0x7FFFFF); self.count = 0; read = m.read
        def look(a, n):
            if self.waiting and n > 63 and self.busy:
                self.count += 1; late = self.waiting.intersection(range((a & 0x7FFFFF) >> 4, ((a & 0x7FFFFF) + n + 15) >> 4))
                if late: m.problem("a unit reads %X, which may still be in the write buffer" % (min(late) << 4))
            return read(a, n)
        m.read = look
    busy = property(lambda self: any(self.m.part(x).steps for x in (Jpeg0, Jpeg1, Scaler)))
    def write(self, o, v):
        super().write(o, v)
        if o == 0x10 and v & 1: self.waiting.clear()


@test
def write_buffer():
    """before a unit begins to read, everything that the processor has written is in the RAM"""
    c = Camera(Buffer, Faulty); u = c.m.part(Jpeg1); at = c.put(64 * 48 * 2); to = c.put(8192); order = c.put(struct.pack("<9I", at, 64, 48, 0, 60, 0, 0, to, 8192))
    out = c.put(64 * 48 * 2); scale = [job(c, at, k, 64, 48, (0, 0, 64, 48), out, RGB, 64, 48, 64) for k in (P420, P422)]
    r = c.calls(("memset", at, 0x55, 6144), ("jpeg_encode", order), ("memset", at, 0x66, 6144), ("picture_scale", scale[0]), ("memset", at, 0x77, 6144), ("picture_scale", scale[1]))
    assert min(r) >= 0, r
    for kind in KINDS:
        for w in 72, 128: file = make_file(kind, w, 100, 2, 95, waves=20); assert shown(c, file, 64, 48, pieces=1024)[0] == 0
        u.after, u.how = 2, "early"; assert shown(c, file, 64, 48, pieces=1024)[0] == E_BAD_DATA; u.after = None
    n = c.m.part(Cache).count; assert n > 60, n; c.fine(); return "%d times" % n


# ------------------------------------------------------------------ at the same time

@test
def film():
    """one thread makes a film of 50 pictures, the other one shows files meanwhile; afterwards both show and scale at the same time"""
    c = Camera(); w, h = 960, 720; pictures = [photo(w, h, i, 20) for i in (1, 2)]; at = [c.put(lines420(a)) for a in pictures]; room = 60 * 1024
    to = c.put(50 * room); order = struct.pack("<9I", 0, w, h, 0, 40, 0, 0, to, room); c.m.write(S["film"], order + struct.pack("<4I", *at, 50, 0))
    files = [make_file(k, 640, 480, i, 80) for i, k in enumerate(KINDS)]; alone = []
    keep_used = c.used
    for f in files: c.used = keep_used; k = Canvas(c, 160, 120); assert c.call(*ordered(c, f, k.view())) == 0; alone.append(k.result())
    c.used = keep_used; c.go(("make_film",), box=1); shows = 0; start = c.m.ms; done = lambda: not c.m.r32(S["boxes"] + 4 + CALLS * CALL)
    while not done():
        i = shows % 6; c.used = keep_used; k = Canvas(c, 160, 120); assert c.calls(ordered(c, files[i], k.view(), 0 if shows & 1 else 0x4000)) == [0]
        assert (k.result() == alone[i]).all(), "file %d is different" % i; shows += 1
    assert c.wait(1) == [0]; ms, *n = struct.unpack("<51I", c.m.read(S["film"] + 36 + 12, 204))
    right = [psnr(np.asarray(opened(saved(a, quality=40, subsampling=2))), a) for a in pictures]; assert shows > 5 and ms < 50 * 40, (shows, ms)
    for i in range(50):
        f = c.m.read(to + i * room, n[i]); check(f, w, h, 40); p = psnr(np.asarray(opened(f)), pictures[i & 1]) if i % 7 < 2 else right[i & 1]
        assert p > right[i & 1] - .5 and n[i] == n[i & 1], (i, p, right)
    c.clear(); big = lines420(photo(320, 240, 3)); at = c.put(big); jobs = [], []; views = [], []
    for i in range(40):
        for box in 0, 1:
            k = Canvas(c, 96, 72, seed=i); views[box].append((k, i % 6 if (i + box) % 3 else None))
            if c.used >= OWN - 400000: views[box].pop()
            elif (i + box) % 3: jobs[box].append(ordered(c, files[i % 6], k.view(), 0x4000 * (i % 2)))
            else: jobs[box].append(("picture_scale", job(c, at, P420, 320, 240, (0, 0, 320, 240), k.to, RGB, 96, 72, k.line)))
    small = {}; c.go(*jobs[0]); c.go(*jobs[1], box=1); assert set(c.wait(0)) | set(c.wait(1)) == {0}
    for k, i in views[0] + views[1]: a = k.result(); b = small.setdefault(i, a); assert (a == b).all(), "%s is different" % i
    for i, a in small.items(): best(a, opened(files[i]), 44, "file %d" % i) if i is not None else None
    c.fine(); return "50 pictures of 960 x 720 in %d ms, meanwhile %d files were shown; then %d jobs of two threads at once" % (ms, shows, len(jobs[0]) + len(jobs[1]))


# ------------------------------------------------------------------ start

def one(f):
    """one test in a process of its own. Returns whether it has passed, and a line about it"""
    global IMAGE, S
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as b: IMAGE = b.read()
    S = make.symbols(NAME); start = time.time(); Image.MAX_IMAGE_PIXELS = None
    try: text = f(); return True, "%-22s ok %6.1f s  %s" % (f.__name__, time.time() - start, text or "")
    except Exception as e:
        lines = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_picture.py")]
        return False, "%-22s FAILED, line %s: %s: %s" % (f.__name__, ", ".join(map(str, lines[1:])), type(e).__name__, str(e)[:1500])


if __name__ == "__main__":
    start = time.time(); make.build(NAME, SOURCES); jobs = [f for f in TESTS if not sys.argv[1:] or any(w in f.__name__ for w in sys.argv[1:])]; failed = 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, f) for f in jobs]): ok, text = r.result(); failed += not ok; print(text, flush=True)
    print("%d of %d tests failed, %.0f s" % (failed, len(jobs), time.time() - start)); sys.exit(failed > 0)
