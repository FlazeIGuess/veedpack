"""Makes mp3_streams.zip, the data of tests/test_mp3.py. Only needed when the streams are to change; runs on Windows, whose MP3 decoder is the judge of how they have to sound.

    python tests/data/mp3_make.py

A part of the streams comes from the encoder of Windows, the rest from the writer below: valid frames with random contents, so that everything occurs that this encoder never does
(mixed blocks, all codes of all tables, every kind of stereo at every rate). In the zip file: NAME.mp3 and NAME.pcm, that is every 71st sample of the Windows decoder (16 bits, left and
right alternate), for the loud stream every 17th, for the sine all of them. 71 and 17 have nothing in common with 576 and 2, so all places of a block get their turn.

Left out, because this judge cannot help there:
- free format, Windows does not play it.
- intensity stereo in the highest band, for which no place is sent. Windows always takes place 0 there. The decoder of this project takes the place of the band below, which comes closer to
  the original with streams of the Windows encoder. The two streams called "place" are for that, without samples.
- intensity stereo in the lowest band of short blocks if the right channel has nothing in that window: Windows sometimes leaves it out.
- places above 7 with MPEG-1. They must not occur, and every decoder does something else with them.
Of the two decoders in Windows only the usual one (l3codeca.acm) is right about the places of MPEG-2; the one that belongs to the encoder (l3codecp.acm) is not."""
import ctypes as C, math, os, re, struct, zipfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))


def step(name): return 1 if "sine" in name else 17 if "loud" in name else 71               # test_mp3.py has the same line


# ---------------------------------------------------------------- the codecs of Windows (Audio Compression Manager)

acm = C.WinDLL("msacm32.dll")
P, D = C.c_void_p, C.c_uint32
for _name, _args in (("DriverAddW", (P, P, P, D, D)), ("DriverOpen", (P, P, D)), ("StreamOpen", (P,) * 7 + (D,)), ("StreamPrepareHeader", (P, P, D)), ("StreamConvert", (P, P, D)),
                     ("StreamUnprepareHeader", (P, P, D)), ("StreamClose", (P, D))): getattr(acm, "acm" + _name).argtypes = _args


class Header(C.Structure):
    _pack_ = 1
    _fields_ = [("size", D), ("status", D), ("user", P), ("src", P), ("src_len", D), ("src_used", D), ("src_user", P),
                ("dst", P), ("dst_len", D), ("dst_used", D), ("dst_user", P), ("reserved", D * 15)]


def sound_format(rate, ch, kbit):
    """kbit = 0: samples"""
    if not kbit: return struct.pack("<HHIIHHH", 1, ch, rate, rate * ch * 2, ch * 2, 16, 0)
    return struct.pack("<HHIIHHHHIHHH", 0x55, ch, rate, kbit * 125, 1, 0, 12, 1, 2, (144 if rate >= 32000 else 72) * kbit * 1000 // rate, 1, 0)


def codec(name, opened={}):
    if name not in opened:
        lib, known, h = C.WinDLL(name), P(), P()
        assert not acm.acmDriverAddW(C.byref(known), lib._handle, C.cast(lib.DriverProc, P), 0, 3) and not acm.acmDriverOpen(C.byref(h), known, 0), name
        opened[name] = h, lib
    return opened[name][0]


def convert(name, src, dst, data):
    s = P(); r = acm.acmStreamOpen(C.byref(s), codec(name), src, dst, None, None, None, 4); assert not r, "no such format (%d)" % r
    a, b = C.create_string_buffer(4096), C.create_string_buffer(65536); out = []; have = b""; at = 0; first = 4
    h = Header(size=C.sizeof(Header), src=C.addressof(a), src_len=4096, dst=C.addressof(b), dst_len=65536); assert not acm.acmStreamPrepareHeader(s, C.byref(h), 0)
    while True:
        more = data[at:at + 4096 - len(have)]; at += len(more); have += more; C.memmove(a, have, len(have)); h.src_len, h.src_used, h.dst_used = len(have), 0, 0
        assert not acm.acmStreamConvert(s, C.byref(h), first); first = 0; out.append(b.raw[:h.dst_used]); have = have[h.src_used:]
        if at >= len(data) and not (h.src_used and h.dst_used): break
    h.src_len, h.dst_used = len(have), 0
    if not acm.acmStreamConvert(s, C.byref(h), 8): out.append(b.raw[:h.dst_used])          # the rest
    h.src_len = 4096; acm.acmStreamUnprepareHeader(s, C.byref(h), 0); acm.acmStreamClose(s, 0); return b"".join(out)


def encode(pcm, rate, kbit): ch = pcm.shape[1]; return convert("l3codecp.acm", sound_format(rate, ch, 0), sound_format(rate, ch, kbit), pcm.astype("<i2").tobytes())
def decode(mp3, rate, ch): return np.frombuffer(convert("l3codeca.acm", sound_format(rate, ch, 128), sound_format(rate, ch, 0), mp3), "<i2")


# ---------------------------------------------------------------- numbers of the format. The long tables come from the decoder: if one of them were wrong, the judge would hear it

RATES = [44100, 48000, 32000, 22050, 24000, 16000, 11025, 12000, 8000]
NUMBERS = [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 24]                             # the tables with codes of their own; the others have only more extra bits
EXTRA = [0] * 16 + [1, 2, 3, 4, 6, 8, 10, 13, 4, 5, 6, 7, 8, 9, 11, 13]
KBIT = [[0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320], [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]]
BITS_1 = [(0, 0), (0, 1), (0, 2), (0, 3), (3, 0), (1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3), (3, 1), (3, 2), (3, 3), (4, 2), (4, 3)]
GROUPS = [[[6, 5, 5, 5], [9, 9, 9, 9], [6, 9, 9, 9]], [[6, 5, 7, 3], [9, 9, 12, 6], [6, 9, 12, 6]], [[11, 10], [18, 18], [15, 18]],
          [[7, 7, 7], [12, 12, 12], [6, 15, 12]], [[6, 6, 6, 3], [12, 9, 9, 6], [6, 12, 9, 6]], [[8, 8, 5], [15, 12, 9], [6, 18, 9]]]


def read_table(name):
    with open(os.path.join(HERE, "../../src/services/mp3_tables.c")) as f: text = f.read().split(name)[1].split("= {")[1].split("};")[0]
    return [int(v, 0) for v in re.findall(r"\b(?:0x)?[0-9a-f]+\b", re.sub(r"/\*.*?\*/", "", text))]


def edges(name, n): t = read_table(name); return {r: [sum(t[i * n:][:k]) for k in range(n + 1)] for i, r in enumerate(RATES)}


def read_codes():
    """for each table {x * 16 + y: code as a text of 0 and 1}"""
    tables = []; at = 1 << 20
    for e in read_table("mp3_codes["):
        if at == 1 << 20: tables.append({}); at = 0
        n = e >> 8; tables[-1][e & 255] = format(at >> 20 - n, "0%db" % n); at += 1 << 20 - n
    return tables


LONG, SHORT, CODES = edges("mp3_long[", 22), edges("mp3_short[", 13), read_codes()
def codes(t): return CODES[NUMBERS.index(t if t < 16 else 16 if t < 24 else 24)]
def biggest(t): return 0 if not t else max(v & 15 for v in codes(t)) + (1 << EXTRA[t]) - 1


# ---------------------------------------------------------------- the writer

class Head:
    def __init__(self, rate, ch, kbit, joint=None, crc=0, pad=0):
        """joint: None or the two bits (1 = intensity, 2 = sum and difference)"""
        self.rate, self.ch, self.kbit, self.joint, self.crc, self.pad = rate, ch, kbit, joint, crc, pad; self.low = rate < 32000; i = RATES.index(rate)
        self.places = bool(joint and joint & 1); mode = 3 if ch == 1 else 0 if joint is None else 1
        self.word = 0x7FF << 21 | (3, 2, 0)[i // 3] << 19 | 1 << 17 | (1 - crc) << 16 | KBIT[self.low].index(kbit) << 12 | i % 3 << 10 | pad << 9 | mode << 6 | (joint or 0) << 4
        self.bytes = (72 if self.low else 144) * kbit * 1000 // rate + pad; self.side = (9 if ch == 1 else 17) if self.low else (17 if ch == 1 else 32)
        self.room = self.bytes - 4 - 2 * crc - self.side    # for main data


class Granule:
    """one channel. q: 576 whole numbers in the order of the data, pairs: so many pairs of them, factor: scale factors in the order of the data, filling: bits behind the last code"""
    def __init__(self, **k):
        self.kind = self.mixed = self.compress = self.preflag = self.scale = self.fours = self.pairs = 0; self.gain = 210; self.q = np.zeros(576, int); self.filling = ""
        self.table, self.sub, self.region, self.share, self.factor = [0] * 3, [0] * 3, [7, 7], [0] * 4, [0] * 39; self.__dict__.update(k)


def group(i): return 0 if i < 6 else 1 if i < 11 else 2 if i < 16 else 3                   # of a scale factor, for sharing with the granule before


def factor_bits(h, g, right):
    """the number of bits for each scale factor"""
    c = g.compress; shape = 0 if g.kind != 2 else 2 if g.mixed else 1
    if not h.low: a, b = BITS_1[c]; first = (11, 18, 17)[shape]; return [a] * first + [b] * (10 if not shape else 18)
    if h.places and right:
        c >>= 1
        if c < 180: k, n = 3, (c // 36, c % 36 // 6, c % 6)
        elif c < 244: c -= 180; k, n = 4, (c >> 4, c >> 2 & 3, c & 3, 0)
        else: c -= 244; k, n = 5, (c // 3, c % 3, 0)
    elif c < 400: k, n = 0, (c // 80, (c >> 4) % 5, c >> 2 & 3, c & 3)
    elif c < 500: c -= 400; k, n = 1, (c // 20, (c >> 2) % 5, c & 3, 0)
    else: c -= 500; k, n = 2, (c // 3, c % 3)
    return [b for b, many in zip(n, GROUPS[k][shape]) for _ in range(many)]


def regions(h, g):
    """where the second and the third of the three Huffman tables begin"""
    l, s = LONG[h.rate], SHORT[h.rate]
    if not g.kind: return l[g.region[0] + 1], l[g.region[0] + g.region[1] + 2]
    if g.kind != 2: return l[8], 576
    return s[3] * 3 if not g.mixed else l[8] if not h.low else s[3] * 3 + 2 * (s[4] - s[3]), 576


def main_data(h, g, right):
    """scale factors and codes as a text of 0 and 1"""
    shared = lambda i: not h.low and g.kind != 2 and g.share[group(i)]; sign = lambda v: "" if not v else "1" if v < 0 else "0"
    out = [format(v, "0%db" % b) for i, (v, b) in enumerate(zip(g.factor, factor_bits(h, g, right))) if b and not shared(i)]
    r1, r2 = regions(h, g); q = [int(v) for v in g.q]; end = max([i + 1 for i in range(576) if q[i]] + [0])
    for i in range(0, g.pairs * 2, 2):
        t = g.table[0 if i < r1 else 1 if i < r2 else 2]; pair = q[i:i + 2]; x, y = (min(abs(v), 15) for v in pair)
        if not t: assert not x and not y; continue
        out.append(codes(t)[x << 4 | y])
        for v, m in zip(pair, (x, y)): out.append((format(abs(v) - 15, "0%db" % EXTRA[t]) if m == 15 and EXTRA[t] else "") + sign(v))
    for i in range(g.pairs * 2, end, 4): four = q[i:i + 4]; out.append(CODES[15 + g.fours][sum(8 >> k for k in range(4) if four[k])] + "".join(map(sign, four)))
    return "".join(out) + g.filling


def side_info(h, gs, begin):
    b = lambda v, n: format(int(v), "0%db" % n); t = b(begin, 8 if h.low else 9) + "0" * (h.ch if h.low else 5 if h.ch == 1 else 3)
    if not h.low: t += "".join(b(v, 1) for g in gs[h.ch:] for v in g.share)
    for g in gs:
        t += b(g.length, 12) + b(g.pairs, 9) + b(g.gain, 8) + b(g.compress, 9 if h.low else 4) + b(g.kind > 0, 1)
        if g.kind: t += b(g.kind, 2) + b(g.mixed, 1) + "".join(b(v, 5) for v in g.table[:2]) + "".join(b(v, 3) for v in g.sub)
        else: t += "".join(b(v, 5) for v in g.table) + b(g.region[0], 4) + b(g.region[1], 3)
        t += ("" if h.low else b(g.preflag, 1)) + b(g.scale, 1) + b(g.fours, 1)
    return t


def as_bytes(t): t += "0" * (-len(t) % 8); return int(t or "0", 2).to_bytes(len(t) // 8, "big")


def checksum(data):
    c = 0xFFFF
    for bit in "".join(format(v, "08b") for v in data): c = c << 1 & 0xFFFF ^ (0x8005 if c >> 15 != int(bit) else 0)
    return c.to_bytes(2, "big")


def stream(frames):
    """[(head, granules)] -> bytes. Main data begin as early as possible in the frames before; if there is no room, the frame gets a higher bit rate"""
    area = used = 0; pool = bytearray(); plan = []; out = []
    for h, gs in frames:
        parts = [main_data(h, g, i % h.ch) for i, g in enumerate(gs)]; data = as_bytes("".join(parts)); at = max(used, area - (255 if h.low else 511))
        for g, p in zip(gs, parts): g.length = len(p); assert len(p) < 4096
        while area + h.room < at + len(data): k = KBIT[h.low]; h = Head(h.rate, h.ch, k[k.index(h.kbit) + 1], h.joint, h.crc, h.pad)
        pool.extend(bytes(at + len(data) - len(pool))); pool[at:] = data; plan.append((h, gs, area - at, area)); used = at + len(data); area += h.room
    pool.extend(bytes(area - len(pool)))
    for h, gs, begin, at in plan:
        w, s = h.word.to_bytes(4, "big"), as_bytes(side_info(h, gs, begin)); out.append(w + (checksum(w[2:] + s) if h.crc else b"") + s + bytes(pool[at:at + h.room]))
    return b"".join(out)


# ---------------------------------------------------------------- random contents

def set_gain(g, level=0.2):
    """all lines together get this level (without the scale factors, they make some of them quieter)"""
    p = math.sqrt(sum(abs(float(v)) ** (8 / 3) for v in g.q)); g.gain = int(np.clip(210 + round(4 * math.log2(level / p)), 0, 255)) if p else 210; return g


def random_granule(rng, h, right, kind, mixed, share, level):
    """share: how much of the spectrum may be used"""
    g = Granule(kind=kind, mixed=mixed if kind else 0, scale=int(rng.integers(2)), fours=int(rng.integers(2)), compress=int(rng.integers(512 if h.low else 16)))
    if kind: g.sub = [int(v) for v in rng.integers(0, 4, 3)]
    elif not h.low: g.preflag = int(rng.integers(2))
    bits = factor_bits(h, g, right); most = 8 if h.places and right and not h.low else 1 << 9; g.factor[:len(bits)] = [int(rng.integers(min(1 << v, most))) for v in bits]
    l, s = LONG[h.rate], SHORT[h.rate]; room = min(l[21], s[12] * 3) if h.places else 576                          # see the beginning: nothing in the highest band
    top = int(rng.choice([1, 2, 3, 5, 7, 15, 40, 300, 3000])); n = int(rng.integers(20, max(24, int(room * share)))) & ~1
    if kind == 2 and mixed: n = max(n, 100)                 # some of it in the short part
    g.q[:n] = np.round(rng.uniform(-1, 1, n) * np.maximum(1, top * np.exp(-np.arange(n) / (n / 5)))); g.pairs = n // 2
    if kind == 2 and mixed: g.q[n - 1] = 1
    if h.places and right and kind == 2: w = s[4] - s[3] if mixed else s[1]; a = 3 * s[3] if mixed else 0; g.q[[a, a + w, a + 2 * w]] = 1       # something in every window
    m = int(rng.integers(0, int((room - n) * share) + 1)) & ~3; g.q[n:n + m] = rng.integers(-1, 2, m) * (rng.random(m) < 0.5)
    g.region = [int(rng.integers(0, 14)), int(rng.integers(0, 7))]; r1, r2 = regions(h, g)
    for k, (a, e) in enumerate(((0, r1), (r1, r2), (r2, 576))):
        need = int(np.abs(g.q[min(a, n):min(e, n)]).max(initial=0)); fit = [t for t in range(32) if t not in (0, 4, 14) and biggest(t) >= need]; g.table[k] = int(rng.choice(fit[:max(8, len(fit) // 2)]))
    if kind: g.table[2] = 0
    return set_gain(g, level)


def random_frames(rng, rate, ch, n, joint=None, kinds=((0, 0), (1, 0), (2, 0), (3, 0), (1, 1), (2, 1), (3, 1)), crc=0, level=0.2):
    out = []
    for f in range(n):
        share = 1 if f & 1 else 0.4
        h = Head(rate, ch, 8 if rate < 32000 else 32, joint, crc, int(rng.integers(2))); gs = []
        for k in range(1 if h.low else 2):
            both = kinds[int(rng.integers(len(kinds)))]     # with joint stereo the channels have the same blocks
            for c in range(ch):
                kind = both if joint is not None else kinds[int(rng.integers(len(kinds)))]; g = None
                while not g or len(main_data(h, g, c)) >= 1300: g = random_granule(rng, h, c, *kind, share / 3 if h.places and c else share, level)
                gs.append(g)
        out.append((h, gs))
    return out


def with_shared_factors(rng, frames):
    """the second granule takes some groups of scale factors from the first one"""
    for h, gs in frames:
        for a, b in zip(gs[:h.ch], gs[h.ch:]): b.share = [int(v) for v in rng.integers(0, 2, 4)]; b.factor[:21] = [(a if b.share[group(i)] else b).factor[i] for i in range(21)]
    return frames


def with_filling(rng, frames):
    """some bits behind the last code. Whole codes among them count, a cut one at the end does not"""
    for h, gs in frames:
        for g in gs: g.filling = "".join(map(str, rng.integers(0, 2, int(rng.integers(1, 14)))))
    return frames


def every_code(rng):
    """all pairs with all signs of all tables; a part of them for tables that only have other numbers of extra bits"""
    h = Head(44100, 1, 32); gs = []
    for t in range(1, 32):
        if t in (4, 14): continue                           # do not exist
        pairs = [(x * a, y * b) for v in codes(t) for x, y in [(v >> 4, v & 15)] for a in ((1, -1) if x else (1,)) for b in ((1, -1) if y else (1,))]; pairs = [pairs[i] for i in rng.permutation(len(pairs))]
        more = lambda v: v + int(np.sign(v)) * int(rng.integers(1 << EXTRA[t])) if abs(v) == 15 else v
        for i in range(0, len(pairs) if t in NUMBERS else 100, 100):
            now = pairs[i:i + 100]; q = np.zeros(576, int); q[:2 * len(now)] = [more(v) for p in now for v in p]; gs.append(set_gain(Granule(q=q, pairs=len(now), table=[t] * 3)))
    if len(gs) & 1: gs.append(Granule())
    return [(h, gs[i:i + 2]) for i in range(0, len(gs), 2)]


def place(rate, position):
    """intensity stereo with one line in the highest band, for which no place is sent; all other bands have this place"""
    h = Head(rate, 2, 32, 1); edge = LONG[rate][21]; q = np.zeros(576, int); q[edge + 8] = 5; frames = []
    for f in range(8):
        left, right = set_gain(Granule(q=q, pairs=edge // 2 + 5, table=[7] * 3), 0.3), Granule(compress=(4 * 36 + 4 * 6 + 4) * 2 if h.low else 13); right.factor[:21] = [position] * 21
        frames.append((h, [left, right] * (1 if h.low else 2)))
    return stream(frames)


# ---------------------------------------------------------------- the streams

ENCODED = [(44100, 2, 320, 8), (44100, 2, 192, 8), (44100, 2, 128, 14), (44100, 2, 64, 14), (44100, 1, 64, 12), (48000, 2, 128, 12), (48000, 1, 32, 12), (32000, 2, 96, 12), (32000, 1, 320, 3),
           (22050, 2, 64, 20), (22050, 1, 32, 16), (24000, 2, 160, 10), (24000, 1, 8, 16), (16000, 2, 32, 20), (11025, 2, 32, 16), (12000, 1, 16, 16), (8000, 2, 24, 16), (8000, 1, 8, 16)]     # frames


def sound(rate, ch, frames):
    """a tone, a sweep, clicks (they make short blocks), noise; the second channel is partly the same. Below 32000 without the highest band, there the encoder likes intensity stereo"""
    rng = np.random.default_rng(0); n = frames * (1152 if rate >= 32000 else 576); t = np.arange(n) / rate; s = np.zeros((n, 2)); k = np.arange(n // 5, n, n // 3)
    s[:, 0] = 8000 * np.sin(2 * np.pi * 440 * t) + 6000 * np.sin(2 * np.pi * (200 + rate * 0.15 * t * rate / n) * t)
    s[:, 1] = 0.6 * s[:, 0] + 4000 * np.sin(2 * np.pi * rate * 0.11 * t) + rng.normal(size=n) * 600; s[k] += 20000; s[k + 1] -= 20000; s *= np.minimum(1, np.arange(n) / 1000)[:, None]
    if rate < 32000: f = np.fft.rfft(s, axis=0); f[int(len(f) * 0.85 * min(LONG[rate][21], SHORT[rate][12] * 3) / 576):] = 0; s = np.fft.irfft(f, n, axis=0)
    return s[:, :ch].clip(-32768, 32767)


def main():
    rng = np.random.default_rng(2024); out = {"%d_%d_encoder_%d" % (r, ch, kbit): encode(sound(r, ch, n), r, kbit) for r, ch, kbit, n in ENCODED}
    out["44100_1_sine_160"] = encode(np.round(32767 * np.sin(2 * np.pi * 997 / 44100 * np.arange(7 * 1152)))[:, None], 44100, 160)
    for r in RATES:
        out["%d_2_blocks" % r] = stream(random_frames(rng, r, 2, 9, crc=r == 48000))
        for joint, name in enumerate(("intensity", "sum", "both"), 1): out["%d_2_%s" % (r, name)] = stream(random_frames(rng, r, 2, 6 if r >= 32000 else 9, joint))
    out["44100_2_shared_factors"] = stream(with_shared_factors(rng, random_frames(rng, 44100, 2, 8, 0, ((0, 0), (1, 0), (3, 0))))); out["44100_1_every_code"] = stream(every_code(rng))
    out["44100_2_filling"] = stream(with_filling(rng, random_frames(rng, 44100, 2, 8))); out["48000_2_loud"] = stream(random_frames(rng, 48000, 2, 14, level=1))          # shows the smallest mistakes
    path = os.path.join(HERE, "mp3_streams.zip")
    with zipfile.ZipFile(path, "w") as z:
        def add(name, data): z.writestr(zipfile.ZipInfo(name, (2024, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED, 9)       # always the same date: same contents, same file
        for name, data in out.items(): r, ch = map(int, name.split("_")[:2]); add(name + ".mp3", data); add(name + ".pcm", decode(data, r, ch)[::step(name)].tobytes())
        for r, position in ((44100, 2), (24000, 3)): add("%d_2_place_%d.mp3" % (r, position), place(r, position))
    print("%d streams, %d bytes" % (len(out) + 2, os.path.getsize(path)))


if __name__ == "__main__": main()
