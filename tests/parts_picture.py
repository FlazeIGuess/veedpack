"""The two JPEG units and scaler 0 for machine.py, modelled from docs/hardware/jpeg.md and scaler.md. Pillow does the real work, so the results are independent of our program.

The model is strict: a job starts only after a reset and with every register that the pages ask for, flags appear only if their enable bit is set, a source that changes
during the work or a wrong total ends up in m.problems. Damaged data never stop the decoder, it always finishes the picture, as measured on the camera. Without bit 26 of the control register
it hangs. With MCUs of 8 dots and lines without a multiple of 32 it destroys the picture and what is behind it. Not modelled: planes (except grey), windows, output in blocks of the scaler, everything that is marked "not used"."""
import io, math, re, struct
import numpy as np
from PIL import Image, ImageFile
from parts import Block, Cache, CLOCK

NOWHERE = 0xF8500000
ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46,
          53, 60, 61, 54, 47, 55, 62, 63]
HUFFMAN = (0x3000, 0x3040, 0x3080, 16), (0x3200, 0x3240, 0x4000, 256), (0x3100, 0x3140, 0x3180, 16), (0x3280, 0x32C0, 0x4400, 256)       # DC Y, AC Y, DC C, AC C
SAMPLING = {0x00: ((1, 1), 8, 8), 0x10: ((2, 1), 16, 8), 0x20: ((2, 2), 16, 16), 0x30: ((4, 1), 32, 8), 0x40: ((1, 1), 8, 8), 0x50: ((1, 2), 8, 16)}
# cycles, from the measured times: for a block of 8 x 8 values and a byte of the file; for a dot of the source or the result of the scaler
ENCODE, DECODE, BYTE, SCALE = 49, 72, 2.2, {0: 1.1, 6: 1.55}
FLAG = {"encoded": 1, "decoded": 2, "block": 4, "piece": 8, "error": 16, "room": 64}


def segment(kind, data): return struct.pack(">BBH", 0xFF, kind, len(data) + 2) + bytes(data)


def scan(file):
    """(DQT tables, data behind the SOS header) of a file"""
    i, tables = 2, {}
    while True:
        kind, n = file[i + 1], struct.unpack_from(">H", file, i + 2)[0]; d = file[i + 4:i + 2 + n]
        if kind == 0xDB:
            for k in range(0, len(d), 65): tables[d[k] & 15] = list(d[k + 1:k + 65])
        i += 2 + n
        if kind == 0xDA: return tables, file[i:]


def unpack422(d, w, h):
    """packed 4:2:2 (Cr, Y, Cb, Y) -> Y, Cb, Cr in full size"""
    a = np.frombuffer(d, np.uint8).reshape(h, w // 2, 4); y = np.empty((h, w), np.uint8); y[:, 0::2] = a[..., 1]; y[:, 1::2] = a[..., 3]; return y, np.repeat(a[..., 2], 2, 1), np.repeat(a[..., 0], 2, 1)


def pack422(y, cb, cr):
    h, w = y.shape; a = np.empty((h, w // 2, 4), np.uint8); a[..., 0] = cr[:, 0::2]; a[..., 1] = y[:, 0::2]; a[..., 2] = cb[:, 0::2]; a[..., 3] = y[:, 1::2]; return a.tobytes()


def unpack420(d, w, h):
    a = np.frombuffer(d, np.uint8).reshape(h // 2, 3, w); y = np.empty((h, w), np.uint8); y[0::2] = a[:, 0]; y[1::2] = a[:, 2]
    return y, np.repeat(np.repeat(a[:, 1, 0::2], 2, 0), 2, 1), np.repeat(np.repeat(a[:, 1, 1::2], 2, 0), 2, 1)


def pack420(y, cb, cr):
    h, w = y.shape; a = np.empty((h // 2, 3, w), np.uint8); a[:, 0] = y[0::2]; a[:, 2] = y[1::2]; a[:, 1, 0::2] = cb[0::2, 0::2]; a[:, 1, 1::2] = cr[0::2, 0::2]; return a.tobytes()


def rgb(y, cb, cr):
    y, b, r = y.astype(float), cb.astype(float) - 128, cr.astype(float) - 128; return np.clip(np.stack([y + 1.402 * r, y - .344 * b - .714 * r, y + 1.772 * b], -1), 0, 255).astype(np.uint16)


class Jpeg(Block):
    def __init__(self, m): super().__init__(m); self.r = {0x2360: 0x1D5FF, 0x23BC: 0x60000000, 0x23C4: 0x3FFFFF0, 0x23C8: 0x300000, 0x23E8: 0x80000000}; self.flags = 0; self.fresh = False; self.busy = 0; self.hung = False; self.steps = None; self.at = None; self.out = 0; self.said = set()

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("JPEG unit %d: %s" % (self.base == 0xD0400000, what))

    def rounded(self):
        _, mw, mh = SAMPLING.get(self.r.get(0x23C0, 0) & 0x370, (0, 16, 16)); return -(-self.r.get(0x12C4, 0) // mw) * mw, -(-self.r.get(0x12CC, 0) // mh) * mh

    def read(self, o):
        if o == 0x23E4: return self.flags
        if o == 0x23F4: return self.out
        if o in (0x12D8, 0x12E0): return self.rounded()[o == 0x12E0]
        if o == 0x23DC: return self.r.get(o, 0) & ~0x10 | (self.m.cycles < self.busy) << 4
        return self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x23E4:
            self.flags &= ~v; self.go_on(); return
        if o == 0x23DC:
            if v & 0x10: self.asked = self.m.cycles; self.busy = float("inf") if self.hung else self.asked + 1500
            if v & 3 == 3:
                if self.m.cycles < self.busy and not (self.hung and self.m.cycles - self.asked > CLOCK // 110): self.once("reset goes on before bit 4 of +0x23DC reads 0")
                if self.r.get(0x23C0, 0): self.once("reset without +0x23C0 = 0 before it"); self.r[o] = v & 3; return
                self.hung = False; self.busy = 0; self.steps = self.at = None; self.waits = 0; self.flags = 0; self.fresh = True; keep = {k: x for k, x in self.r.items() if k < 0x200 or k >= 0x3000}; self.r = keep | {0x23C4: 0x3FFFFF0}; self.out = 0
            self.r[o] = v & 3; return
        if self.steps and o not in (0x2380, 0x238C, 0x23C4, 0x23CC, 0x23E0, 0x23C0): self.once("+%04X written while it works" % o)
        self.r[o] = v
        if o == 0x23E0: self.go_on()
        if o == 0x23C0 and not v & 3: self.steps = self.at = None; self.waits = 0                 # ends every job
        if o == 0x23C0 and v & 3 and not self.steps: self.start(v)

    # A job is a generator: it yields how long it works, or the name of a flag that it waits for (block, piece, room)
    def start(self, v):
        self.waits = 0
        if not self.fresh: return self.once("started without a reset")
        if self.r.get(0x23DC, 0) or not v & 0x1000 or v & 3 == 3 or self.r.get(0x1210) != 1: return self.once("not prepared for a start (control %X)" % v)
        self.fresh = False; self.steps = self.encode(v) if v & 1 else self.decode(v); self.step()

    def step(self):
        try: x = next(self.steps)
        except StopIteration: self.steps = None; self.at = None; return
        if isinstance(x, str): self.raise_flag(FLAG[x]); self.waits = FLAG[x]; self.at = None
        else: self.at = self.m.cycles + int(x) + 100

    def raise_flag(self, f):
        if f not in (1, 16) and not self.r.get(0x23E0, 0) & f: self.once("flag %X without its enable bit" % f)
        self.flags |= f
        if self.irq_active(0): self.m.irq(self.IRQ[0])

    def go_on(self):
        if self.steps and self.waits and not self.flags & self.waits and self.r.get(0x23E0, 0) & self.waits: self.waits = 0; self.step()

    def next(self): return self.at

    def tick(self):
        if self.at and self.m.cycles >= self.at: self.step()

    def irq_active(self, n): return self.flags & self.r.get(0x23E0, 0)

    def quantisation(self): return [[self.r.get(k * 256 + ZIGZAG[i] * 4, 0) & 0xFFFF for i in range(64)] for k in (0, 1)]              # in the order of a file

    def huffman(self):
        """DHT segments of the four tables"""
        out = []
        for kind, (first, index, values, room) in zip((0x00, 0x10, 0x01, 0x11), HUFFMAN):
            f, i = ([self.r.get(a + 4 * k, -1) for k in range(16)] for a in (first, index)); l = [self.r.get(values + 4 * k, -1) for k in range(room)]
            if min(f + i + l) < 0: self.once("Huffman tables are not loaded completely"); return None
            last = max([k + 1 for k in range(room) if l[k]] + [i[15]]); count = [i[k + 1] - i[k] for k in range(15)] + [last - i[15]]; code = 0
            for k in range(16):
                if f[k] != code & 0xFFFF or count[k] < 0: self.once("Huffman table %02X: wrong first code or index for length %d" % (kind, k + 1)); return None
                code = code + count[k] << 1
            if kind > 15 and 0 not in l[:sum(count)] and code < 0x1FFFE: count[15] += 1              # there is no register for the number of codes with 16 bits: one more gets the 0 behind the last value
            out.append(segment(0xC4, bytes([kind, *count, *l[:sum(count)]])))
        return out

    def encode(self, v):
        g = self.r.get; W, H = g(0x12C4, 0), g(0x12CC, 0); lines = v & 0x3F0 == 0xA0; twice = v >> 19 & 3 == 3; w, h = (-(-(x // (1 + twice)) // 16) * 16 for x in (W, H)); at = g(0x2380, NOWHERE)
        if v & 0x3F0 not in (0x10, 0xA0) or v & ~0x1803F1 != 0x5000 or twice and not lines: return self.once("control %X is not modelled for encoding" % v)
        if twice and self.base != 0xD0700000: self.once("only unit 0 enlarges")
        if twice and w > 640: self.once("%d dots twice as large: 1920 were wrong on the camera, 320 right, more is not known" % w)
        if not lines: h = -(-H // 8) * 8
        size = w * h * 3 // 2 if lines else w * h * 2; total = size * 4 if twice else size
        if g(0x23D8) != total: return self.once("total is %X, should be %X" % (g(0x23D8, 0), total))
        if at & 7 or g(0x238C, 0) and (g(0x238C) >> 30 != 2 or g(0x238C) & 0xFFFFFF < size) or g(0x1220, 0) or g(0x23D0, 0) or g(0x23D4, 0): return self.once("address, input or restart interval is wrong")
        room, to = g(0x23C4) & 0x03FFFFFF, g(0x23CC, 0)
        if room & 15 or to & 15: return self.once("output is not aligned: %X, %X bytes" % (to, room))
        std = self.huffman()
        if std is None: return
        d = self.m.read(at & 0x7FFFFF, size); y, cb, cr = (unpack420 if lines else unpack422)(d, w, h); im = Image.merge("YCbCr", [Image.fromarray(np.ascontiguousarray(x)) for x in (y, cb, cr)])
        if twice: im = im.resize((2 * w, 2 * h), Image.BILINEAR)
        q = self.quantisation(); natural = [[t[ZIGZAG.index(i)] for i in range(64)] for t in q]
        if min(map(min, q)) < 1 or max(map(max, q)) > 255: return self.once("quantisation table with a value outside of 1 to 255")
        b = io.BytesIO(); im.save(b, "JPEG", qtables=natural, subsampling="4:2:0" if lines else "4:2:2", optimize=False); f = b.getvalue(); tables, data = scan(f); assert [tables[0], tables[1]] == q
        for s in std:
            if s[2:] not in f and s[4:] not in f: return self.once("the model only encodes with the Huffman tables of the standard")
        yield im.width * im.height / 64 * (1.5 if lines else 2) * ENCODE + len(data) * BYTE
        if self.m.read(at & 0x7FFFFF, size) != d: self.once("the picture was changed while it was being encoded")
        while len(data) > room:
            self.put(to, data[:room]); data = data[room:]; yield "room"; room, to = g(0x23C4) & 0x03FFFFFF, self.r.get(0x23CC, 0)
        self.put(to, data); self.raise_flag(1)

    def put(self, to, d):
        self.out += len(d)
        if to == NOWHERE: return
        self.m.write(to & 0x7FFFFF, d); a = to & ~15; self.m.part(Cache).unit_wrote(a, to + len(d) + 15 - a & ~15)

    def decode(self, v):
        g = self.r.get; code = v & 0x370; grey = code == 0x40
        if not v >> 26 & 1: self.hung = True; self.once("decoding without bit 26 of the control register: hangs"); yield 10 ** 12; return
        if grey and v & 0x80: return self.once("bit 7 of the control register for a grey file: the whole chip stops")
        if code not in SAMPLING or v & ~0x370 != (0x04001002 if grey else 0x04003002): return self.once("control %X is not modelled for decoding" % v)
        w, h = self.rounded(); (fh, fv), _, _ = SAMPLING[code]; to = g(0x2380, NOWHERE); each = 1 if grey else 2; interval = g(0x1220, 0)
        if to & 63 or g(0x23D8) != w * h * each or g(0x23D4, 0) not in (0, 9, 1, 3, 5, 7) or not g(0x23E0, 0) & 2: return self.once("target, total (%X, should be %X), blocks or enable bits are wrong" % (g(0x23D8, 0), w * h * each))
        wrong = code in (0x00, 0x50) and w % 32
        if wrong: self.once("lines of %d dots with MCUs of 8, no multiple of 32: blocks in wrong places, writes behind the buffer" % w)
        std = self.huffman()
        if std is None: return
        q = self.quantisation(); head = b"\xFF\xD8" + b"".join(segment(0xDB, bytes([k, *(x & 255 for x in t)])) for k, t in enumerate(q))
        parts = [(1, fh << 4 | fv, 0)] + ([] if grey else [(2, 0x11, 1), (3, 0x11, 1)]); head += segment(0xC0, struct.pack(">BHHB", 8, h, w, len(parts)) + b"".join(bytes(p) for p in parts)) + b"".join(std)
        if interval: head += segment(0xDD, struct.pack(">H", interval))
        head += segment(0xDA, bytes([len(parts)]) + b"".join(bytes([p[0], p[2] * 0x11]) for p in parts) + b"\0\x3F\0"); data = b""; at, n = g(0x23CC, 0), g(0x23C4) & 0x03FFFFFF
        if g(0x238C, 0):
            while True:
                if g(0x238C) >> 30 != 3: return self.once("piece of the file: +0x238C is %X" % g(0x238C))
                k = g(0x238C) & 0xFFFFFF; yield k * BYTE; data += self.m.read(self.r.get(0x23CC) & 0x7FFFFF, k)
                if b"\xFF\xD9" in data[-k - 1:] or len(data) >= n: break
                yield "piece"
                if self.r.get(0x23CC) & 15: return self.once("piece of the file is not aligned")
        else: data = self.m.read(at & 0x7FFFFF, min(n, 0x800000 - (at & 0x7FFFFF))); yield len(data) * BYTE
        self.file = head + data                             # for tests, and self.picture
        # Whatever is damaged or missing: Pillow makes something of the data up to the first marker that does not belong there, the rest of the picture is grey
        end = re.search(b"\xFF[\x01-\xCF\xD8-\xFE]", data); data = data[:end.start() if end else None] + b"\xFF\xD9"
        try: im = Image.open(io.BytesIO(head + data)); im.draft("L" if grey else "YCbCr", im.size); im.load(); a = np.asarray(im)
        except Exception: a = np.full((h, w) if grey else (h, w, 3), 128, np.uint8)
        self.picture = a
        if wrong: w += 32 - w % 32; a = np.resize(a, (h, w, 3))                      # measured: only the first dots are in their places, and there are more than there should be. The rest is an assumption
        out = a.tobytes() if grey else pack422(a[..., 0], a[..., 1], a[..., 2]); lines = {0: h, 9: 16, 1: 32, 3: 64, 5: 128, 7: 256}[g(0x23D4, 0)]; line = w * each; values = 1 if grey else 1 + 2 / fh / fv
        for k in range(0, h, lines):
            d = out[k * line:(k + lines) * line]; yield len(d) // each / 64 * values * DECODE
            place = to + (k // lines & (-1 if wrong else 1) if g(0x23D4, 0) else 0) * lines * line            # wrong: it does not come back to the first place
            if (place & 0x7FFFFF) + len(d) <= 0x800000: self.m.write(place & 0x7FFFFF, d); self.m.part(Cache).unit_wrote(place, len(d))
            if k + lines < h: yield "block"
        self.raise_flag(18 if interval else 2)              # good files with restart markers end like this


class Jpeg0(Jpeg): base, IRQ = 0xD0700000, (0x37,)
class Jpeg1(Jpeg): base, IRQ = 0xD0400000, (0x34,)


class Scaler(Block):
    """scaler.md: unit 0, from RAM to RAM"""
    base, IRQ = 0xD1300000, (0x20,)

    def __init__(self, m): super().__init__(m); self.flags = 0; self.said = set(); self.steps = self.at = None; self.clean = False

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("scaler 0: " + what)

    def read(self, o): return self.flags if o == 0x84 else self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x84: self.flags &= ~v; return
        was = self.r.get(o, 0); self.r[o] = v
        if o != 0:
            if self.steps and o not in (0x48, 0x80): self.once("+%02X written while it works" % o)
            return
        if v & 4: self.clean = True; self.steps = self.at = None; self.waits = False
        if not v & 1: self.steps = self.at = None; return
        self.r[0] = v & ~10
        if v & 2 and self.steps:
            if not self.waits: self.once("next block handed in before the last one was used up")
            else: self.waits = False; self.step()
        if not was & 1:
            if not self.clean: self.once("started without a reset")
            self.clean = False; self.waits = False; self.steps = self.work(v); self.step()

    def step(self):
        try: x = next(self.steps)
        except StopIteration: self.steps = self.at = None; return
        self.at = self.m.cycles + int(x) + 100 if x else None

    def next(self): return self.at

    def tick(self):
        if self.at and self.m.cycles >= self.at: self.step()

    def raise_flag(self, f):
        if f & ~self.r.get(0x80, 0): self.once("flag %X without its enable bit" % f)
        self.flags |= f
        if self.irq_active(0): self.m.irq(0x20)

    def irq_active(self, n): return self.flags & self.r.get(0x80, 0)

    def work(self, v):
        g = lambda o: self.r.get(o, 0); source, result = v >> 16 & 15, v >> 8 & 7; W, H, w, h, skip = (g(0x20) & 0x1FFF) + 1, (g(0x24) & 0x1FFF) + 1, (g(8) & 0x1FFF) + 1, (g(0xC) & 0x1FFF) + 1, g(8) >> 16; to = g(0x28) & ~3
        w = w + 7 & ~7                                      # it writes only multiples of 8 dots, the skip comes behind them
        if v >> 4 & 7 != 4 or source not in (0, 6) or result not in (0, 4, 6) or v & 0x1000: return self.once("control %X is not modelled" % v)
        blocks = g(0x30) >> 16 & 7; n = 4 << blocks if blocks else H; per = 2 if source == 0 else 1.5; width = -(-W // 16) * 16
        if width != W: self.once("the width of the source, %d, is no multiple of 16" % W)
        if g(0x30) & 0x1FFF != h or g(0x30) & 0x8000 or g(0x2C) != g(0x28) or g(0x28) & (3 if result == 4 else 15) or g(0x48) & 15 or g(0xC8) & 0x133F3 != 0x10000 or g(4) != 0x80008080 or g(0x38) not in (0x8020, 0x8060) or (g(0xC) >> 17 & 1) != (w > W): return self.once("is not set up")
        if skip and result != 4: self.once("lines that are longer: only for RGB565")
        got, lines = [], 0; average = g(0x3C) >> 16 & 3; steps = [g(0x10), g(0x14)]; first = [g(0x18) / 65536, g(0x1C) / 65536]
        for k, (out, inside) in enumerate(((w, W), (h, H))):
            if average >> k & 1: steps[k] = 65536 * 65536 / max(steps[k], 1); 0 if first[k] == 0 and out <= inside else self.once("averaging only for the whole source")
            end = first[k] + max(0, out - (1, 8)[k == 0]) * steps[k] / 65536                  # up to 7 dots at the end of a line may only be there because of the multiple of 8
            if end > inside - (0 if average >> k & 1 else .99): self.once("the walk leaves the source: %.3f of %d" % (end, inside))
        end = first[1] + (h - 1) * steps[1] / 65536; need = min(H, math.ceil(end + steps[1] / 65536) if average & 2 else math.ceil(end) + 1)                   # every line that belongs to the last one
        while True:
            k = min(n, H - lines); yield max(k * W * SCALE[source], w * h * k / H * 1.25) + (0 if lines else 30000); d = self.m.read(g(0x48) & 0x7FFFFF, int(k * W * per)); got.append((unpack422 if source == 0 else unpack420)(d, W, k)); lines += k
            if lines >= need: break
            self.waits = True; self.raise_flag(1 << 8); yield 0
        planes = []
        for p, black in zip(map(np.concatenate, zip(*got)), (0, 128, 128)):
            for k, (out, axis) in enumerate(((w, 1), (h, 0))):                          # behind the last dot everything has the colour of +0x04
                p = np.concatenate([p, np.full_like(p.take([0], axis), black)], axis); last = p.shape[axis] - 1; place = first[k] + np.arange(out) * steps[k] / 65536; at = place.astype(int)
                dots = lambda i: p.take(np.minimum(at + i, last), axis).astype(np.float32)
                if average >> k & 1:                        # every dot of the source counts, one at the border between two dots of the result for both with its share
                    each = steps[k] / 65536; share = lambda i: np.clip(np.minimum(place + each, at + i + 1) - np.maximum(place, at + i), 0, 1).astype(np.float32).reshape((-1, 1) if k else (1, -1))
                    p = sum(dots(i) * share(i) for i in range(int(each) + 2)) / each
                else: part = (place - at).astype(np.float32).reshape((-1, 1) if k else (1, -1)); p = dots(0) * (1 - part) + dots(1) * part if part.any() else dots(0)
            planes.append(p + 1 / 64)                       # nobody knows how it rounds in between; at the end it cuts the lower bits off
        cache = self.m.part(Cache)
        if result == 4:
            a = rgb(*planes); d = ((a[..., 0] >> 3) << 11 | (a[..., 1] >> 2) << 5 | a[..., 2] >> 3).astype("<u2"); at = to & 0x7FFFFF
            for i in range(h): self.m.write(at + i * (w + skip) * 2, d[i].tobytes())
            end = to + ((h - 1) * (w + skip) + w) * 2; cache.unit_wrote(to, (end + 15 & ~15) - to)
        else: d = (pack420 if result == 6 else pack422)(*((p + .5).astype(np.uint8) for p in planes)); self.m.write(to & 0x7FFFFF, d); cache.unit_wrote(to, len(d) + 15 & ~15)
        self.raise_flag(0x23)


PICTURE = [Jpeg0, Jpeg1, Scaler]
