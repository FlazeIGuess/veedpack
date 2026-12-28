"""The MP3 decoder alone on the model of the processor: all kinds of streams against the samples of another decoder, small pieces, jumps, tags, rubbish, damaged data, the length,
memory and time.

    python tests/test_mp3.py [part of a name]            VP_JOBS = number of processes, default 4

The streams are in data/mp3_streams.zip; data/mp3_make.py tells what they contain and where the samples come from."""
import concurrent.futures, math, os, random, re, shutil, struct, subprocess, sys, tempfile, time, traceback, zipfile
import numpy as np
from unicorn.arm_const import UC_ARM_REG_PC
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.dirname(HERE)]
import make
from machine import Machine
SOURCES = ["tests/mp3_test.c", "src/services/mp3.c", "src/services/mp3_synth.c", "src/services/mp3_tables.c", "src/kernel/lib.c", "src/kernel/fast.S"]
LINK = "ENTRY(start) SECTIONS { . = 0; .text : { *(.text.start) *(.text*) *(.rodata*) } .data : { *(.data*) *(.bss*) } /DISCARD/ : { *(.ARM.*) *(.comment) } }"
ORDER, LINE, HEAP, IN, OUT, END = 0xF0000, 0x180000, 0x140000, 0x200000, 0x480000, 0x800000        # as in mp3_test.c
DECODE, FRESH, RESET, CAREFUL, LENGTH, NO_MEMORY = 1, 2, 4, 8, 16, 32
OFFER, CALLS, FENCE = 2 * 1441, 20000, 4096                 # the usual number of bytes for one call, see mp3.h
CHECKS = ["-fsanitize=undefined,local-bounds", "-fsanitize-trap=undefined,local-bounds", "-fno-sanitize=function,signed-integer-overflow"]           # sums may overflow: noise


def check(ok, text=""):
    if not ok: raise AssertionError(text)


def build(more=()):
    """with the same options as in the firmware"""
    d = tempfile.mkdtemp(); at = lambda s: os.path.join(d, os.path.basename(s)); run = lambda tool, *a: subprocess.run([os.path.join(make.TOOLS, tool), *a], cwd=make.ROOT, check=True)
    with open(at("t.ld"), "w") as f: f.write(LINK)
    for s in SOURCES: run("clang", *make.TARGET, *make.FLAGS, "-Werror", "-O2" if s in make.FAST else "-Os", *more, "-c", s, "-o", at(s + ".o"))
    run("ld.lld", "-T", at("t.ld"), "--gc-sections", *(at(s + ".o") for s in SOURCES), "-o", at("t.elf")); run("llvm-objcopy", "-O", "binary", at("t.elf"), at("t.bin"))
    with open(at("t.bin"), "rb") as f: image = f.read()
    shutil.rmtree(d); return image


class Decoder:
    """the test program with one decoder. After every order it is checked that nothing around the state has been written"""
    def __init__(self, image):
        self.m = Machine(image); self.fence = random.Random(1).randbytes(FENCE + 65536); self.m.write(HEAP - FENCE, self.fence)

    def order(self, what, data=b"", offer=OFFER, piece=0, count=False, at=IN):
        """count: with the clock of the model, that takes five times as long"""
        m = self.m; check(len(data) <= OUT - IN); m.write(at, data); m.write(ORDER, struct.pack("<8I", 1, what, at, len(data), OUT, offer, piece, CALLS) + bytes(24)); start = m.cycles, time.time()
        busy = lambda: m.r32(ORDER)
        if count: check(m.run(60000, until=lambda: not busy()), "does not end")
        while busy():
            check(time.time() - start[1] < 100, "does not end"); m.u.emu_start(m.pc, 0xFFFFFFFC, timeout=100_000_000); m.pc = m.u.reg_read(UC_ARM_REG_PC)
            if m.idle: m.idle = False; m.pc += 4            # it stops at the store, which has been executed
            why, m.stop_reason = m.stop_reason, None; check(not why, why)
        self.at, self.calls, self.length, self.skip, self.state, self.stack = struct.unpack("<6I", m.read(ORDER + 32, 24)); self.ms = (m.cycles - start[0]) / 144000
        end = HEAP + self.state; check(m.read(HEAP - FENCE, FENCE) == self.fence[:FENCE] and m.read(end, FENCE) == self.fence[end - HEAP + FENCE:][:FENCE], "wrote outside of its state")
        check(m.read(at, len(data)) == data, "wrote into the input"); return self

    def decode(self, data, what=DECODE | FRESH | CAREFUL, **k):
        """-> all samples one after the other. self.lines: for each call the bytes used, bytes given, rate, channels, samples, kbit"""
        self.order(what, data, **k); self.lines = l = np.frombuffer(self.m.read(LINE, self.calls * 24), "<u4").reshape(-1, 6).astype(int); n = int((l[:, 3] * l[:, 4]).sum())
        check((l[:, 0] <= l[:, 1]).all(), "used more than there was, or wrote behind the samples"); check(l[:, 0].sum() == self.at and self.calls < CALLS and OUT + n * 2 < END - OFFER, "endless")
        check((l[:-1][l[:-1, 1] >= OFFER][:, 0] > 0).all(), "wants more than %d bytes" % OFFER); self.sound = l[l[:, 4] > 0]; return np.frombuffer(self.m.read(OUT, n * 2), "<i2")


# ---------------------------------------------------------------- streams

KBIT = [[0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320], [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]]
RATE = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def stored(end=".mp3", _={}):
    """{name: contents}"""
    if end not in _:
        with zipfile.ZipFile(os.path.join(HERE, "data", "mp3_streams.zip")) as z: _[end] = {n[:-4]: z.read(n) for n in z.namelist() if n.endswith(end)}
    return _[end]


class Head:
    def __init__(self, d):
        v = d[1] >> 3 & 3; self.low = v != 3; self.rate = RATE[v][d[2] >> 2 & 3]; self.ch = 1 if d[3] >> 6 == 3 else 2; self.kbit = KBIT[self.low][d[2] >> 4]; self.samples = 576 if self.low else 1152
        self.bytes = (72000 if self.low else 144000) * self.kbit // self.rate + (d[2] >> 1 & 1); self.side = (4 if d[1] & 1 else 6) + ((9 if self.ch == 1 else 17) if self.low else (17 if self.ch == 1 else 32))


def step(name): return 1 if "sine" in name else 17 if "loud" in name else 71               # so many samples of the decoder for one stored value; as in mp3_make.py


def frames(d):
    """cuts a whole stream into its frames"""
    out = []
    while d: n = Head(d).bytes; out.append(d[:n]); d = d[n:]
    return out


def tag(n, r=random.Random(5), foot=0):
    """an ID3v2 tag with n bytes of something that looks like frames"""
    d = b"".join(b"\xFF\xFB\x90\x00" + r.randbytes(60) for _ in range(n // 64 + 1))[:n]
    return b"ID3\4\0" + bytes([foot * 16, n >> 21, n >> 14 & 127, n >> 7 & 127, n & 127]) + d + (b"3DI\4\0" + bytes([16, n >> 21, n >> 14 & 127, n >> 7 & 127, n & 127])) * foot


def count_frame(first, kind, count, flags=1):
    """the frame in front of a stream that tells the number of frames; first: a frame of this stream"""
    h = Head(first); d = bytearray(h.bytes); d[:4] = first[:4]
    if kind == b"VBRI": d[36:54] = kind + struct.pack(">3H2I", 1, 0, 0, 0, count)
    else: d[h.side:h.side + 16] = kind + struct.pack(">3I", flags, count, 0)
    return bytes(d)


# ---------------------------------------------------------------- the parts of the test

def right_sound(d, part, parts):
    """every stream: all bytes are used, every frame gives its samples, and they are those of the other decoder. That one cuts the fractions off, this one rounds: so the same value or one
    more is right, one less would already be a mistake of more than half a step"""
    total = []
    for name in sorted(stored(".pcm"))[part::parts]:
        data = stored()[name]; all_ = frames(data); s = d.decode(data); h = Head(data); other = np.frombuffer(stored(".pcm")[name], "<i2"); l = d.sound
        check(d.at == len(data) and len(l) == len(all_), "%s: %d of %d bytes, %d of %d frames" % (name, d.at, len(data), len(l), len(all_)))
        check((l[:, 2:5] == (h.rate, h.ch, h.samples)).all() and [Head(f).kbit for f in all_] == list(l[:, 5]), name + ": wrong information")
        other = other.astype(int); e = (s[::step(name)] - other) * np.where(other < 0, -1, 1); zero = other == 0; e[zero] = np.abs(e[zero]); total.append(e.mean())
        check(len(other) >= 80 and np.abs(other).max() > 1000 and e.min() >= 0 and e.max() <= 1 and e.mean() < 0.65, "%s: differs by %d to %d, on average %.2f" % (name, e.min(), e.max(), e.mean()))
        if "sine" in name:
            db = 10 * math.log10(np.mean(other[2304:].astype(float) ** 2) / np.mean(e[2304:] ** 2)); check(db > 85, "sine: %.1f dB" % db)
            up, down = e[other > 0].mean(), e[other < 0].mean(); check(abs(up - 0.5) < 0.05 and abs(down - 0.5) < 0.05, "not rounded: %.2f and %.2f" % (up, down))
    return "%d streams, on average %.2f larger" % (len(total), np.mean(total))


def highest_band(d):
    """intensity stereo in the band that has no place of its own: like in the band below"""
    for name, want in ("44100_2_place_2", math.tan(math.pi / 6)), ("24000_2_place_3", 2 ** -0.5):
        left, right = np.sqrt((d.decode(stored()[name]).reshape(-1, 2).astype(float) ** 2).mean(0)); check(right > 1000 and abs(left / right - want) < 0.005, "%s: %.3f" % (name, left / right))
    return "as in the band below"


def free_format(d):
    """the same frames without their bit rate; the length has to be found out"""
    for name in "44100_2_encoder_128", "48000_1_encoder_32", "32000_1_encoder_320", "24000_2_encoder_160", "8000_2_encoder_24":
        all_ = frames(stored()[name]); want = d.decode(b"".join(all_)); got = d.decode(b"".join(f[:2] + bytes([f[2] & 15]) + f[3:] for f in all_)); kbit = d.sound[:, 5]
        check(np.array_equal(got, want) and np.abs(kbit - Head(all_[0]).kbit).max() <= 1, "%s: %d of %d samples, %s kbit" % (name, len(got), len(want), kbit))
    tiny = lambda n: b"\xFF\xFB\2\0" + bytes(n - 3) + (b"\xFF\xFB\0\0" + bytes(n - 4)) * 20           # nothing but side information; only the first one has a filling byte
    got = d.decode(tiny(38)); check(len(d.sound) == 21 and not got.any() and d.at == 39 + 20 * 38, "tiny frames: %d" % len(d.sound)); d.decode(tiny(35)); d.decode(tiny(36))         # these are too short
    return "5 streams"


def pieces(d, name):
    """the bytes come a few at a time: the same sound, also if the file begins in the middle of a frame"""
    for data in tag(700) + stored()[name] + b"TAG" + bytes(125), stored()[name][29:]:
        want = d.decode(data)
        for piece in 1, 3, 10, 128, 417, 1000, 2881: check(len(want) and np.array_equal(d.decode(data, piece=piece), want), "%d bytes at a time" % piece)
    return "14 ways"


def jumps(d, name, seed):
    """starts anywhere in a file, sometimes exactly where a frame begins: after the first frames everything is as without the jump"""
    data = stored()[name]; h = Head(data); all_ = frames(data); starts = [sum(map(len, all_[:i])) for i in range(len(all_))]; size = h.samples * h.ch; want = d.decode(data); r = random.Random(seed); most = 0
    for at in [r.randrange(len(data) - 8 * h.bytes) for _ in range(18)] + r.sample(starts[1:-7], 7):
        new = d.decode(data[at:]); d.decode(data[:r.randrange(len(data) // 2, len(data))], DECODE | RESET); got = d.decode(data[at:], DECODE | RESET | CAREFUL)
        check(np.array_equal(got, new), "something is left after the reset, byte %d" % at); n = len(got) // size; left = sum(s >= at for s in starts); exact = n - (2 if h.low else 1); most = max(most, left - n)
        check(exact > 0 and len(got) == n * size and np.array_equal(got[-exact * size:], want[-exact * size:]), "from byte %d" % at)
        check(left - n <= 2 + (255 if h.low else 511) // (h.bytes - h.side), "%d frames without sound after byte %d" % (left - n, at))
    return "at most %d frames without sound" % most


def tags(d):
    """tags in front and between, also longer ones than what is offered; the first frame with the number of frames is no sound"""
    data = stored()["44100_2_encoder_128"]; want = d.decode(data); first = frames(data)[0]
    for front in tag(0), tag(1), tag(127), tag(128), tag(5000), tag(300000), tag(3000, foot=1), tag(50) + tag(4000), tag(2872) + tag(10), b"RIFF" + bytes(40), count_frame(first, b"Xing", 14), \
            tag(500) + count_frame(first, b"Info", 14), count_frame(first, b"VBRI", 14):
        got = d.decode(front + data); check(np.array_equal(got, want) and d.at == len(front + data), "in front: %d bytes, %s" % (len(front), front[:20]))
    low = stored()["22050_1_encoder_32"]; got = d.decode(data + tag(3000) + low); alone = d.decode(low); check(np.array_equal(got, np.concatenate([want, alone])), "between two files of different kinds")
    for text in b"Title \xFF\xFB", bytes(53) + b"\xFF\xE3\x18\xC4":           # both contain a head, the second one even of a frame that ends exactly with the file
        check(np.array_equal(d.decode(data + b"TAG" + text.ljust(125, b"\0")), want), "at the end: %s" % text)
    d.decode(tag(5000)[:3000]); check(np.array_equal(d.decode(data, DECODE | RESET), want), "a reset inside of a tag"); return "17 kinds"


def one_after_the_other(d):
    """files of different kinds without anything between them, cut where they are loud: as if each of them were alone"""
    parts = [b"".join(frames(stored()[n])[2:9]) for n in ("44100_2_encoder_128", "44100_1_encoder_64", "48000_2_encoder_128", "8000_2_encoder_24", "16000_2_both", "44100_2_blocks", "22050_1_encoder_32")]
    for p in parts, parts[::-1]: check(np.array_equal(d.decode(b"".join(p)), np.concatenate([d.decode(x) for x in p])), "different sound")
    return "%d kinds" % len(parts)


def impossible_numbers(d):
    """side information that must not occur gives silence; and main data that begin before everything that is known are not there"""
    def patch(f, at, n, v): x = int.from_bytes(f, "big"); at = len(f) * 8 - at - n; return (x & ~((1 << n) - 1 << at) | v << at).to_bytes(len(f), "big")
    all_ = frames(stored()["44100_1_encoder_64"]); want = d.decode(b"".join(all_)); k = 5; pairs, switch, kind = 62, 83, 84          # where these numbers are in a frame, in bits; the second granule: + 59
    for text, places in ("289 pairs", [(pairs, 9, 289)]), ("511 pairs", [(pairs, 9, 511)]), ("a window that does not exist", [(switch, 1, 1), (kind, 2, 0)]):
        f = all_[k]
        for at, n, v in places: f = patch(patch(f, at, n, v), at + 59, n, v)
        got = d.decode(b"".join(all_[:k] + [f] + all_[k + 1:])); check(len(got) == len(want) and not got[k * 1152 + 1060:][:92].any() and got[k * 1152:][:1000].any(), text + ": no silence")
        check(np.array_equal(got[:k * 1152], want[:k * 1152]) and np.array_equal(got[(k + 2) * 1152:], want[(k + 2) * 1152:]), text + ": something else has changed")
    room = len(all_[3]) - Head(all_[3]).side
    for begin, samples in (room, 1152), (room + 1, 0): d.decode(patch(all_[3], 32, 9, 100) + patch(all_[4], 32, 9, begin)); check(list(d.lines[:2, 4]) == [0, samples], "main data %d bytes before the frame" % begin)
    return "5 kinds"


def rubbish(d, name):
    """something between two frames: before it nothing changes, the frames behind it give as many samples as usual, and soon they are right again. A head directly behind a frame counts as a
    frame, it replaces the next one"""
    all_ = frames(stored()[name]); h = Head(all_[0]); size = h.samples * h.ch; want = d.decode(b"".join(all_)); r = random.Random(3); k = len(all_) // 3; head = all_[0][:4]; later = k + 3 + 511 // (h.bytes - h.side)
    for what in b"\0", bytes(700), b"\xFF" * 5, b"\xFF" * 5000, r.randbytes(1), r.randbytes(3000), head, b"\0" + head * 20, head + r.randbytes(50) + head, all_[k][:-1], all_[k][1:], b"\xFF\xE0" * 100, tag(2000):
        got = d.decode(b"".join(all_[:k]) + what + b"".join(all_[k:])); check(len(got) == len(want), "%d bytes %s: %d samples instead of %d" % (len(what), what[:8], len(got), len(want)))
        check(np.array_equal(got[:k * size], want[:k * size]) and np.array_equal(got[later * size:], want[later * size:]) and later < len(all_) - 1, "%d bytes %s: other sound" % (len(what), what[:8]))
        if not h.low and what[:1] == b"\0": check(want[(k + 1) * size - 90:][:90].any() and not got[(k + 1) * size - 90:][:90].any(), "uses main data from before the rubbish")
    return "13 kinds"


def cut_off(d):
    """a file that ends in the middle of a frame: everything before is played, and it ends"""
    for name in "44100_2_encoder_128", "16000_2_encoder_32", "48000_1_encoder_32":
        data = stored()[name]; all_ = frames(data); want = d.decode(data); size = len(want) // len(all_); start = len(data) - len(all_[-1])
        for n in 1, 3, 4, 5, 9, 10, 40, len(all_[-1]) // 2, len(all_[-1]) - 1: check(np.array_equal(d.decode(data[:start + n]), want[:-size]), "%s: %d bytes of the last frame" % (name, n))
        for n in 0, 1, 9, 10, 50, len(all_[0]) - 1: check(not len(d.decode(data[:n])), "%s: only %d bytes" % (name, n))
        for front in b"", bytes(7), bytes(3000): check(np.array_equal(d.decode(front + all_[0]), want[:size]), "only one frame, and %d bytes before it" % len(front))
    return "48 places"


def damaged(d, seed, build=""):
    """flipped bits, random bytes, glued streams. It must end, not touch anything else, and afterwards play a good stream as if nothing had been. "checked" is a build that stops at every index
    out of range and every undefined shift"""
    r = random.Random(seed); good = [s for s in stored().values() if len(s) > 1000]; count = orders = 0; d.order(FRESH)
    while count < 1100:
        base = r.choice(good); base = base[:r.randrange(500, 9000)]; kind = r.randrange(6)
        if kind == 0: data = bytearray(base); [data.__setitem__(i, data[i] ^ 1 << r.randrange(8)) for i in (r.randrange(len(data)) for _ in range(1 + len(data) // r.choice((10, 100, 1000))))]
        elif kind == 1: data = b"".join(f[:4] + r.randbytes(len(f) - 4) for f in frames(good[r.randrange(len(good))])[:40])                    # good heads, everything else random
        elif kind == 2: data = b"".join(f[:Head(f).side] + r.randbytes(max(0, len(f) - Head(f).side)) for f in frames(good[r.randrange(len(good))])[:40])        # also good side information
        elif kind == 3: data = b"".join(g[a:a + r.randrange(20, 1500)] for g in r.sample(good, 6) for a in [r.randrange(len(g))])
        elif kind == 4: data = b"".join(r.choice((b"\xFF\xFB\x90\x64", b"\xFF\xF3\x44\xC4", b"\xFF\xE3\x18\x04", b"\xFF\xFB\0\0", b"ID3\3\0\0\0\0\1\x0F", b"")) + r.randbytes(r.randrange(400)) for _ in range(30))
        else: h = Head(base); data = b"".join(base[:4] + r.randbytes(h.bytes - 4) for _ in range(12)); data = data[:r.randrange(len(data))]
        d.decode(bytes(data), DECODE | CAREFUL | r.choice((0, 0, RESET, FRESH)), offer=r.choice((OFFER, OFFER, 4096, 16384)), piece=r.choice((0, 0, 11, 100, 1441))); count += len(d.sound); orders += 1
    s = good[seed % len(good)]; bad = d.decode(s, DECODE | RESET | CAREFUL); check(np.array_equal(bad, d.decode(s)), "a good stream sounds different afterwards")
    return "%d streams, %d frames with sound" % (orders, count)


def length(d):
    """time and place of the first frame; what is not known has to be 0"""
    def is_(data, ms, skip, size=None, near=0):
        d.order(LENGTH, data, len(data) if size is None else size, at=END - len(data)); check(abs(d.length - ms) <= near and d.skip == skip, "%d ms, %d bytes instead of %d, %d: %s" % (d.length, d.skip, ms, skip, data[:40]))
    n = 0
    for name in "44100_2_encoder_128", "48000_1_encoder_32", "22050_2_encoder_64", "8000_1_encoder_8", "32000_1_encoder_320":
        data = stored()[name]; f = frames(data); h = Head(data); time_ = lambda count: count * h.samples * 1000 // h.rate; size = 5_000_000; from_rate = lambda b: b * 8 // h.kbit
        for front in b"", tag(700), tag(90) + tag(2000):
            t = len(front); is_(front + data, from_rate(size - t), t, size, 1); is_(front + data, from_rate(4_000_000_000 - t), t, 4_000_000_000, 2)
            for kind in b"Xing", b"Info", b"VBRI":
                if h.bytes < 60: continue
                for count in 1, 9000, 0xFFFFFFFF // h.samples: is_(front + count_frame(f[0], kind, count) + data, time_(count), t, size)
                for count in 0, 0xFFFFFFFF // h.samples + 1, 0xFFFFFFFF: is_(front + count_frame(f[0], kind, count) + data, from_rate(size - t), t, size, 40)            # damaged numbers do not count
            if h.bytes >= 60: is_(front + count_frame(f[0], b"Xing", 9000, 14) + data, from_rate(size - t), t, size, 40)                          # a table without this number
        is_(b"\0" * 77 + data, from_rate(size - 77), 77, size, 1); is_(data[:h.bytes], from_rate(size), 0, size, 1); is_(data[:h.bytes - 1], 0, 0, size); is_(data, 0, 0, 0); n += 1
        for t in 5000, 200000: front = tag(t); is_((front + data)[:4096], 0, t + 10, size)      # the tag is longer than what is there: only its size, then the second question
    both = stored()["44100_2_blocks"]; h = [Head(f) for f in frames(both)]; is_(both, 10 ** 6 * 8 * len(h) // sum(x.kbit for x in h), 0, 10 ** 6, 1)                   # changing bit rates: on average
    for data in b"", b"\xFF", b"ID3", bytes(5000), random.Random(1).randbytes(5000): d.order(LENGTH, data, 10 ** 6, at=END - len(data)); check(d.length == 0, "%d ms of nothing" % d.length)
    r = random.Random(2)
    for _ in range(300): data = bytearray(tag(20) * r.randrange(2) + r.choice(list(stored().values()))[:3000]); [data.__setitem__(r.randrange(min(300, len(data))), r.randrange(256)) for _ in range(20)]; d.order(LENGTH, bytes(data), r.choice((0, 9, 10 ** 6, 2 ** 32 - 1)), at=END - len(data))
    return "%d kinds of streams, 300 damaged ones" % n


def limits(d):
    """memory and time. The model takes 2 clock cycles for every instruction, that is only a rough value"""
    d.order(FRESH | NO_MEMORY); check(d.state == 0, "works without memory"); d.order(FRESH, count=True); check(d.state <= 40960, "state: %d bytes" % d.state); state = d.state; new = d.ms; out = []; stack = 0
    for name, most in ("44100_2_encoder_320", 7), ("44100_2_encoder_128", 6), ("44100_2_both", 7), ("44100_1_encoder_64", 3.5):
        d.decode(stored()[name], DECODE | RESET, count=True); ms = d.ms / len(d.sound); out.append("%s %.1f" % (name, ms)); check(ms <= most, "%s: %.2f ms for a frame" % (name, ms))
    for name in "44100_2_blocks", "24000_2_both", "44100_2_encoder_320": d.decode(stored()[name]); stack = max(stack, d.stack)
    check(stack <= 2048, "stack: %d bytes" % stack); return "state %d bytes, stack %d bytes, %.0f ms to begin; ms for a frame: %s" % (state, stack, new, ", ".join(out))


JOBS = [(damaged, 1, "checked"), (damaged, 2, "checked"), (damaged, 3), (damaged, 4), (right_sound, 0, 2), (right_sound, 1, 2), (jumps, "44100_2_encoder_128", 1), (jumps, "44100_2_encoder_64", 2), (jumps, "22050_2_encoder_64", 3), (jumps, "8000_1_encoder_8", 4),
        (pieces, "44100_2_encoder_128"), (pieces, "24000_1_encoder_8"), (pieces, "48000_2_blocks"), (rubbish, "44100_2_encoder_128"), (rubbish, "22050_2_encoder_64"), (tags,), (cut_off,), (free_format,), (length,), (limits,),
        (highest_band,), (one_after_the_other,), (impossible_numbers,)]


def one(image, f, *v):
    start = time.process_time(); name = " ".join(map(str, (f.__name__, *v)))
    try: return True, name, f(Decoder(image), *v), time.process_time() - start
    except Exception as e: lines = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename.endswith("test_mp3.py")]; return False, name, "lines %s, %s: %s" % (lines[1:], type(e).__name__, str(e)[:900]), time.process_time() - start


if __name__ == "__main__":
    start = time.time(); image, checked = build(), build(CHECKS); jobs = [j for j in JOBS if not sys.argv[1:] or any(w in j[0].__name__ for w in sys.argv[1:])]; failed = 0; print("%d bytes with the test program" % len(image))
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, checked if "checked" in j else image, *j) for j in jobs]):
            ok, name, text, s = r.result(); failed += not ok; print("%s %s (%.1f s): %s" % ("ok    " if ok else "FAILED", name, s, text), flush=True)
    print("%d of %d jobs failed, %.0f s" % (failed, len(jobs), time.time() - start) if failed else "%d jobs, %.0f s" % (len(jobs), time.time() - start)); sys.exit(failed > 0)
