"""Speaker and microphone in the model of the camera. The calls are carried out by sound_test.c.

    python tests/test_sound.py [word ...]           only the checks with one of these words in their name

What was heard is compared sample by sample with what fill has delivered, and what take has got with what the microphone has sent. Every check has
a camera of its own; VP_JOBS of them run at the same time, usually 4."""
import concurrent.futures, functools, itertools, os, random, re, struct, sys, time, traceback
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path[:0] = [HERE, ROOT]
import make
from machine import Machine, REGS, STUB, UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_R0
from parts import Block, Converter, Dma, Interrupts, System, Timers, CLOCK
from parts_sound import Microphone, Speaker
from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE

NAME = "sound_test"
SOURCES = ["src/drivers/%s.c" % n for n in ("reg", "gpio", "dma", "power", "rtc", "sound")] + ["tests/sound_test.c"]
E_HARDWARE, E_BAD_DATA, E_BUSY = -3, -5, -7
PIECE, FIFO, FADE = 256, 16, 240                            # samples; FADE: the way down to 0 at the end of a sound
SPEAKER, MICROPHONE = 2, 3                                  # DMA channels
RATES = 8000, 11025, 16000, 22050, 44100, 48000
VOLUMES = 0, 4, 6, 8, 10, 14, 19, 26, 35, 47, 63              # what the steps 0 ... 10 write into the register
TESTS = []


def test(*cases):
    """the function is a check, once for every case"""
    def add(f): TESTS.extend((f.__name__, x) for x in cases or [()]); return f
    return add


symbols = functools.cache(lambda: make.symbols(NAME))


@functools.cache
def image():
    with open(os.path.join(ROOT, "build", NAME + ".bin"), "rb") as f: return f.read()


@functools.cache
def page():
    with open(os.path.join(ROOT, "docs/hardware/sound.md"), encoding="utf-8") as f: return f.read()


@functools.cache
def clocks():
    """the table of "Sample rates" in sound.md: rate -> (reload value of timer 4, register of the microphone clock)"""
    rows = re.findall(r"^\| (\d+) \| \d+ \| \W*0x(\w+)\W* \| \d+ \| \d+ \| \W*0x(\w+)\W* \| \d+ \|$", page(), re.M)
    assert len(rows) == 9
    return {int(rate): (int(a, 16), int(b, 16)) for rate, a, b in rows}


# ------------------------------------------------------------------ the camera

class Impatient(Block):
    """an interrupt that comes while interrupts are off has to be taken as soon as they are on again. The model looks for it only now and then:
    let it look more often"""
    base, since = 0xC0FF0000, None

    def next(self):
        if not self.m.interrupts.first(): self.since = None; return None
        if self.since is None: self.since = self.m.cycles
        return self.m.cycles + 100 + (self.m.cycles - self.since) // 4


class Ear(Speaker):
    """remembers what was written into the registers"""
    def __init__(self, m): super().__init__(m); self.writes = []

    def write(self, o, v):
        super().write(o, v)
        if o != 4: self.writes.append((o, v, self.m.ms))
        if o == 0 and v & 0x40 and self.heard: self.heard[-1][4] = -CLOCK                       # muted: the next sound is a new entry, even if it follows at once

    def sound(self):
        """everything that was heard, without the zeros that sound_init lets through while the speaker is still muted"""
        return list(itertools.dropwhile(lambda x: not x[2], super().sound()))

    def count(self, first):
        """samples that were heard since entry number `first` of the list"""
        self.update(); return sum(len(x) for e in self.heard[first:] for x in e[3])


class Mouth(Microphone):
    """remembers what it has sent"""
    def __init__(self, m): super().__init__(m); self.sent = []
    def samples(self, n): a = super().samples(n); self.sent.append(a); return a


class Camera(Machine):
    def __init__(self, *blocks, ready=True):
        super().__init__(image(), blocks=(Impatient, Ear, Mouth, *blocks))
        self.parts = {a: p for a, p in self.parts.items() if type(p) is not Block}              # the others only cost time
        self.ear, self.mouth, self.dma, self.interrupts = map(self.part, (Speaker, Microphone, Dma, Interrupts))
        self.run(5); self.source(tone(16000))
        if ready: self.call("sound_init"); self.run(250); self.fine()

    def nothing_to_do(self):
        if not self.u.reg_read(UC_ARM_REG_CPSR) & 0x80: super().nothing_to_do()                 # with interrupts off it is not the idle thread that feeds the watchdog

    def _take_irq(self):
        """like that of the model, only faster: without `count` the emulator would translate everything again"""
        u = self.u; cpsr = u.reg_read(UC_ARM_REG_CPSR)
        if cpsr & 0x80 or not self.interrupts.first(): return
        r0 = u.reg_read(UC_ARM_REG_R0); u.reg_write(UC_ARM_REG_R0, cpsr); u.emu_start(STUB, STUB + 8, count=2)
        u.reg_write(UC_ARM_REG_R0, r0); u.reg_write(UC_ARM_REG_LR, self.pc + 4); self.pc = 0x18

    def watch(self, kind, f, *where):
        self.u.hook_add(kind, f, None, *where); self.u.ctl_flush_tb()                           # else it would not see code that has run before

    def set_register(self, a, v): self.parts[a & 0xFFFF0000].write(a & 0xFFFF, v)

    def ahead(self, ms, *channels):
        """runs on; at 25 moments a next piece has to wait in the DMA, or the interrupt that brings it is on its way"""
        for _ in range(25):
            self.run(ms / 25)
            for n in channels: assert n in self.dma.waiting or self.dma.flags >> n & 1, "nothing waits in channel %d" % n

    # --- calls
    def go(self, *calls):
        at = symbols()["box"]
        for i, (name, *v) in enumerate(calls):
            self.write(at + 4 + i * 28, struct.pack("<7I", symbols()[name], *[int(x) & 0xFFFFFFFF for x in v + [0] * (4 - len(v))], 0, 0))
        self.w32(at, len(calls)); self.asked = len(calls)

    def wait(self, ms=5000):
        """until the calls have been carried out; returns their results. self.us = how long they have taken"""
        at = symbols()["box"]
        assert self.run(ms, until=lambda: not self.r32(at)), "hangs or is over: %s, log %s" % (self.over, self.lines())
        r = [struct.unpack("<iI", self.read(at + 24 + i * 28, 8)) for i in range(self.asked)]
        self.us = [x[1] for x in r]; return [x[0] for x in r]

    def calls(self, *calls, ms=5000): self.go(*calls); return self.wait(ms)
    def call(self, name, *v, ms=5000): return self.calls((name, *v), ms=ms)[0]
    def allowed(self): return self.u.reg_read(UC_ARM_REG_CPSR) & 0x9F == 0x13                   # a thread is running, interrupts are on

    def at_once(self, name):
        """calls a function at this very moment, wherever the program is, and puts everything back"""
        u = self.u; before = [(r, u.reg_read(r)) for r in (*REGS, UC_ARM_REG_CPSR)]; u.reg_write(UC_ARM_REG_LR, STUB + 0x200)
        u.emu_start(symbols()[name], STUB + 0x200, count=10000); r = u.reg_read(UC_ARM_REG_R0)
        for k, v in before: u.reg_write(k, v)
        return r

    def memory(self, data): at = self.call("mem_alloc", len(data)); assert at > 0; self.write(at, data); return at

    # --- speaker
    def source(self, samples):
        """what fill delivers from now on, again and again"""
        self.data = samples; self.write(symbols()["out"], struct.pack("<6I", self.memory(samples.tobytes()), len(samples) // PIECE, 0, 0, 0, 0))

    def pieces(self): return self.r32(symbols()["out"] + 8)
    def delivered(self, first=0): return np.resize(self.data, self.pieces() * PIECE)[first * PIECE:]
    def start(self, rate): return self.call("speaker_start", rate, symbols()["fill"])

    def slow(self, side, every, us, sleeps=0):
        """every n-th call of fill (side "out") or take ("in") needs so much longer"""
        self.write(symbols()[side] + 12, struct.pack("<3I", every, us, sleeps))

    # --- microphone
    def record(self, pieces): self.write(symbols()["in"], struct.pack("<6I", self.memory(bytes(pieces * PIECE * 2)), pieces, 0, 0, 0, 0))
    def listen(self, rate): self.mouth.sent = []; return self.call("microphone_start", rate, symbols()["take"])

    def taken(self):
        at, room, n = struct.unpack("<3I", self.read(symbols()["in"], 12)); assert n <= room
        return np.frombuffer(self.read(at, n * PIECE * 2), "<i2").astype(int)

    # --- state
    def lines(self):
        """the log"""
        at, text = self.r32(0x7FF000 + 268), self.read(0x7FF000 + 272, 3072)
        return (text[at:] + text[:at]).replace(b"\0", b"").decode("latin-1").splitlines()

    def fine(self, *but, log=()):
        """nothing has happened that the real parts would not accept, except what is expected here"""
        bad = [p for p in self.problems if not any(x in p for x in but)]; assert not bad, bad[:5]
        lines = self.lines(); assert len(lines) == len(log) and all(a in b for a, b in zip(log, lines)), lines
        assert not self.over, self.over

    def silent(self):
        """speaker off: clock, DMA and output, but not what others need"""
        assert self.part(Timers).r[0x80] & 0x6000 == 0 and self.ear.r[0] == 0x384F
        assert SPEAKER not in self.dma.jobs and self.dma.r[SPEAKER * 64] == 0x200
        assert self.part(System).r[0x64] >> 8 & 7 == 1


def tone(rate, hz=440, pieces=97, loud=20000):
    """whole periods, so that it goes on without a jump when it begins again, but no piece is like another one (97 is a prime number)"""
    n = pieces * PIECE; k = round(hz * n / rate); assert k % pieces
    return np.round(loud * np.sin(2 * np.pi * k * np.arange(n) / n + 1)).astype("<i2")


def exact(heard, delivered, late=0):
    """what came out of the speaker is what fill has delivered. Before it come the zeros that always are in the FIFO, behind it a straight way down to 0.
    late: samples until the last interrupt"""
    n = len(delivered); assert not heard[:FIFO].any(), heard[:FIFO]
    body, tail = heard[FIFO:FIFO + n], heard[FIFO + n:].astype(int); wrong = np.flatnonzero(body != delivered[:len(body)])
    assert len(body) == n and not len(wrong), "%d samples of %d, first wrong one: %s" % (len(body), n, wrong[:1])
    last = int(delivered[-1]) if n else 0; assert FADE <= len(tail) <= FADE + FIFO + late, len(tail)
    steps = abs(np.diff(np.concatenate([[last], tail]))); assert steps.max() <= abs(last) / FADE + 1 and not tail[FADE - 1:].any(), "jump of %d" % steps.max()


def with_silence(heard, delivered):
    """like exact, but between the pieces of the sound there may be whole pieces of silence. Returns their number and a list: how many of the first
    k samples belong to the sound"""
    at, silent, sound = FIFO, 0, np.zeros(len(heard), int)
    for i in range(0, len(delivered), PIECE):
        while not np.array_equal(heard[at:at + PIECE], delivered[i:i + PIECE]):
            assert at < len(heard) and not heard[at:at + PIECE].any(), "wrong sound at %d, piece %d" % (at, i // PIECE)
            at += PIECE; silent += 1
        sound[at:at + PIECE] = 1; at += PIECE
    exact(np.concatenate([heard[:FIFO], heard[at - PIECE:]]), delivered[-PIECE:])
    return silent, np.concatenate([[0], np.cumsum(sound)])


# ------------------------------------------------------------------ switching on

@test()
def switching_on():
    c = Camera(ready=False); c.ear.writes.clear(); free = c.call("mem_available"); c.call("sound_init"); us = c.us[0]; c.run(300)
    A, V, FA, B, FB = 0, 0x2C, 8, 0x20, 0x28
    order = [(A, 0x30), (B, 0), (A, 0x8030), (B, 0x8000), (A, 0x1030), (V, 0), (A, 0x3830), (A, 0x3820), (B, 0x3000), (V, 0x10),
             (FA, 0x100), (FB, 0x100), (FA, 0x180), (FB, 0x180), *[(A, 0x3820 + n) for n in range(1, 16, 2)], (A, 0x380F), (A, 0x384F), (B, 0x3C00), (V, VOLUMES[6])]
    assert [x[:2] for x in c.ear.writes] == order, ["%X=%X" % x[:2] for x in c.ear.writes]
    table = page().split("## Speaker: switching on")[1].split("- **Step 12")[0]                 # all values in the column "Result" of the page have to be among them
    results = {int(x, 16) for x in re.findall(r"^\| \d+ \|.*\| \W*(0x[0-9A-F]+)[^|]*\|$", table, re.M)}; assert len(results) > 5 and results <= {v for _, v in order}, results
    pauses = np.diff([t for o, v, t in c.ear.writes if o == A and v in range(0x3821, 0x3830) or v == 0x380F]); assert len(pauses) == 8 and pauses.min() >= 20, pauses
    total = c.ear.writes[-1][2] - c.ear.writes[0][2]; assert total < 200 and us < 5000
    r = c.part(Converter).r; assert r[0x40] == 0x17 and r[0x44] == 0x10F and not c.part(System).r.get(0x70, 0) >> 10 & 1
    c.fine(); c.silent()
    return "in the order of sound.md; sound_init returns after %.2f ms, the speaker is ready after %.0f ms; %d bytes of memory for the thread" % (
        us / 1000, total, free - c.call("mem_available"))


@test()
def start_while_switching_on():
    """speaker_start, speaker_stop and microphone_start before the speaker is ready"""
    waits = []
    for ms in 0, 2, 7, 50, 120, 165, 172, 180:
        c = Camera(ready=False); c.call("sound_init"); c.run(ms); assert c.start(16000) == 0; began = c.ms; early, then = c.call("speaker_played"), c.ms
        c.run(400); c.call("speaker_stop"); ready = next(t for o, v, t in c.ear.writes if (o, v) == (0x2C, VOLUMES[6]))
        (t, _, volume, heard), = c.ear.sound(); assert volume == VOLUMES[6] and 0 <= t - max(ready, began - 1) < 1.5, (t, ready, began)
        assert early <= max(then - ready, 0) * 16, (early, then, ready); exact(heard, c.delivered()); waits.append(t - ready); c.fine(); c.silent()
    for ms in 0, 50, 165:
        c = Camera(ready=False); c.call("sound_init"); c.run(ms); c.calls(("speaker_start", 16000, symbols()["fill"]), ("speaker_stop",)); assert c.us[1] < 250000
        for x in c.ear.sound(): assert len(x[3]) == FIFO + FADE and not x[3].any()              # nothing had been delivered
        assert not c.pieces() and c.call("speaker_played") == 0
        c.start(16000); c.run(50); c.call("speaker_stop"); exact(c.ear.sound()[-1][3], c.delivered()); c.fine(); c.silent()
    return "it begins %.2f ms after the speaker is ready" % max(waits[:3])


@test()
def without_init():
    """whoever comes first switches everything on, and nobody does it twice; volume and gain that were set before are not forgotten"""
    c = Camera(ready=False); c.call("speaker_volume", 3); c.call("sound_init"); c.run(80); c.call("speaker_volume", 4); c.run(200); assert c.ear.writes[-1][:2] == (0x2C, VOLUMES[4])
    for first, second in (Camera.listen, Camera.start), (Camera.start, Camera.listen):
        c = Camera(ready=False); c.record(60); c.call("speaker_volume", 10); c.call("microphone_gain", 20)
        assert first(c, 16000) == 0; free = c.call("mem_available"); assert second(c, 16000) == 0
        c.call("sound_init"); assert c.call("mem_available") == free; c.run(400); assert c.ear.r[0x2C] == 63 and c.part(Converter).r[0x44] == 0x114
        c.call("microphone_gain", 15); c.call("microphone_stop"); c.call("speaker_stop"); exact(c.ear.sound()[0][3], c.delivered()); c.fine(); c.silent()
    for k in range(10):                                     # two threads: the second one wakes up while the first one is still at it
        c = Camera(ready=False); c.record(60); c.call("start_together", 16000, 200 * k); c.run(400); c.call("microphone_stop"); c.call("speaker_stop")
        gaps(c, 16000); exact(c.ear.sound()[0][3], c.delivered()); c.fine(); c.silent()


@test()
def other_program():
    """another program was running before: this one itself, stopped at any moment, and register values like those that the original leaves behind"""
    def again(c):
        c.write(0, image()); c._start(0); c.run(5); c.problems.clear(); c.ear.said.clear(); c.source(tone(16000)); n = len(c.ear.writes)
        c.call("sound_init"); c.run(350); assert c.start(16000) == 0; c.run(100); c.call("speaker_stop"); exact(c.ear.sound()[-1][3], c.delivered())
        c.record(20); c.listen(8000); c.run(300); c.call("microphone_stop"); gaps(c, 8000); c.fine(); c.silent()
        return [v & 15 for o, v, _ in c.ear.writes[n:] if o == 0]                               # LEVEL

    for ms in 3, 30, 100, 160: c = Camera(ready=False); c.call("sound_init"); c.run(ms); again(c)
    c = Camera(); c.record(100); c.start(44100); c.listen(16000); c.run(77); assert set(again(c)) == {15}                      # both are running: LEVEL stays where it is
    c = Camera(); c.start(8000); c.run(20); c.call("speaker_stop"); assert set(again(c)) == {15}
    for a, b, timer, level, side in (0x3840, 0x3800, 0x60, 0, 0), (0x380F, 0x3800, 0x2060, 15, 1), (0x7840, 0x7C00, 0x6060, 0, 0), (0x3829, 0x3000, 0, 0, 1), (0x1030, 0, 0, 0, 0):
        c = Camera(ready=False); c.microphone_side = side; c.ear.r.update({0: a, 0x20: b, 0x2C: 37, 8: 0x180, 0x28: 0x180})
        for o, v in (0x44, c.memory(bytes(range(256)) * 8)), (0x48, 0xC00E0004), (0x4C, 1024), (0x1F4, 0x765432A8), (0x40, 0x554D): c.set_register(0xD0300000 + o, v)
        for x, v in (0xC0020088, 0xF736), (0xC0020080, timer), (0xC00D0040, 0x37), (0xC00D0044, 0x30F), (0xC0200010, 0x284821), (0xD0000070, 0x518): c.set_register(x, v)
        levels = again(c)
        assert levels[0] == level and levels[-1] == 15 and max(np.diff(levels), default=0) <= 2, levels
    return "11 cases; an output that is on stays on"


# ------------------------------------------------------------------ speaker

def sine(rate, ms, late=0):
    c = Camera(); c.source(tone(rate)); fill = symbols()["fill"]; filled = []; c.watch(UC_HOOK_CODE, lambda *_: filled.append(c.ms), fill, fill)
    if late: c.calls(("others_calculate",), ("others_block",))
    assert c.start(rate) == 0; c.ahead(40, SPEAKER); r = c.part(Timers).r; assert (r[0x88], r[0x80] & 0x7FFF) == (clocks()[rate][0], 0x2060)
    assert c.dma.r[SPEAKER * 64] == 0x554D and c.dma.request(SPEAKER) == 0x0A and c.ear.r[0] == 0x380F and c.ear.r[0x20] == 0x3C00
    c.ahead(ms, SPEAKER); c.call("speaker_stop"); (t, real, _, heard), = c.ear.sound(); assert abs(real / rate - 1) < .0005, real; exact(heard, c.delivered(), late)
    c.fine(); c.silent(); delay = max(t + (FIFO + i * PIECE) * 1000 / real - x for i, x in enumerate(filled) if i > 2)
    assert delay < 50 * 16000 / rate; return "%d samples, %.0f per second, heard %.0f ms after fill" % (len(c.delivered()), real, delay)


@test(*[(r,) for r in RATES])
def sine_exact(rate): return sine(rate, 600)


@test(*[(r,) for r in RATES])
def sine_disturbed(rate):
    """two threads calculate all the time, a third one switches interrupts off for 300 us again and again"""
    return sine(rate, 300, late=rate // 1000)


@test()
def quick_starts():
    """200 sounds with changing rates, half of them are stopped at once; every sample is heard once"""
    c = Camera(); c.source(tone(16000, 700)); rates = c.memory(struct.pack("<6I", *RATES)); q = c.memory(bytes(200 * 16)); free = c.call("mem_available"); first = 0
    c.call("quick_speaker", rates, 6, q, 200, ms=60000); sounds = c.ear.sound(); assert len(sounds) == 200, len(sounds); all_ = c.delivered()
    for i, (rate, count, played, result) in enumerate(struct.iter_unpack("<3Ii", c.read(q, 3200))):
        _, real, _, heard = sounds[i]; assert result == 0 and abs(real / rate - 1) < .0005 and played == (count - first) * PIECE, (i, rate, real, played, count - first)
        exact(heard, all_[first * PIECE:count * PIECE]); first = count
    assert c.call("mem_available") == free; c.fine(); c.silent(); return "%d samples, no memory lost" % len(all_)


@test()
def stop_in_time():
    """how long speaker_stop needs: at most what is in the ring and the way down to 0"""
    text = []
    for rate in RATES:
        c = Camera(); c.source(tone(rate)); longest = 0
        for ms in 0, 3, 11, 40: c.start(rate); c.run(ms); c.call("speaker_stop"); longest = max(longest, c.us[0] / 1000)
        assert longest < 4 * PIECE * 1000 / rate + 1.5, longest; c.fine(); text.append("%.0f" % longest)
    return "at most %s ms" % ", ".join(text)


def moment(c, r, rate):
    """goes on to a random moment, often to one close to the end of a piece, where everything changes. Returns speaker_played() and whether the
    interrupt of that end has not come yet"""
    c.run(r.uniform(0, 2))
    if r.random() < .5:
        c.run(40, until=lambda: c.dma.flags >> SPEAKER & 1)
        if r.random() < .5: c.run(r.uniform(0, 1.5 * FIFO / rate * 1000))
    while not c.allowed(): c.run(.002)
    return c.at_once("speaker_played"), c.dma.flags >> SPEAKER & 1


@test((1,), (2,))
def played(part):
    """speaker_played against the list of the model at 1000 random moments"""
    c = Camera(); r = random.Random(part); looks = []
    if part == 2: c.call("others_block")
    for rate in RATES * 2:
        c.source(tone(rate)); first, before = len(c.ear.heard), 0; c.start(rate)
        for k in range(1000):
            if k == 80: c.go(("speaker_stop",))
            if k > 80 and not c.r32(symbols()["box"]): break
            now, waiting = moment(c, r, rate); real = min(max(c.ear.count(first) - FIFO, 0), c.pieces() * PIECE)
            assert now >= before, "%d after %d" % (now, before); before = now; looks.append((abs(now - real), waiting))
        c.wait()
        for _ in range(3): c.run(r.uniform(0, 9)); assert c.at_once("speaker_played") == c.pieces() * PIECE
    wrong, waiting = np.array(looks).T; assert len(wrong) > 1000 and waiting.sum() > 100 and wrong.max() <= 2, (len(wrong), waiting.sum(), wrong.max()); c.fine()
    return "%d moments, %d of them with a waiting interrupt: at most %d samples wrong, never backwards" % (len(wrong), waiting.sum(), wrong.max())


@test((16000,), (48000,))
def fill_too_slow(rate):
    """silence instead of old samples, and speaker_played does not count it"""
    c = Camera(); c.source(tone(rate)); c.slow("out", 5, int(PIECE / rate * 2.6e6)); r = random.Random(3); looks = []; first = len(c.ear.heard); c.start(rate)
    while c.pieces() < 60: now, _ = moment(c, r, rate); looks.append((c.ear.count(first), now))
    c.slow("out", 0, 0); c.run(100); c.call("speaker_stop"); (*_, heard), = c.ear.sound(); d = c.delivered(); silent, sound = with_silence(heard, d)
    wrong = max(abs(now - sound[k]) for k, now in looks); assert silent > 10 and len(looks) > 100 and wrong <= 2, (silent, len(looks), wrong)
    assert all(a[1] <= b[1] for a, b in zip(looks, looks[1:])) and c.call("speaker_played") == len(d); c.fine()
    return "%d whole pieces of silence between %d of sound; speaker_played at %d moments: at most %d samples wrong, never backwards" % (silent, len(d) // PIECE, len(looks), wrong)


@test()
def take_blocks_fill():
    """both are called by the same thread: while take needs 150 ms there is silence, then the sound goes on where it was"""
    c = Camera(); c.record(100); c.slow("in", 3, 150000); c.start(16000); c.run(50); c.listen(16000); c.run(900); c.call("microphone_stop"); c.call("speaker_stop")
    (*_, heard), = c.ear.sound(); silent, _ = with_silence(heard, c.delivered()); assert silent > 10; c.fine(); c.silent()
    return "%d pieces of silence between %d of sound" % (silent, c.pieces())


@test()
def volume():
    c = Camera(); c.source(tone(16000)); c.start(16000); c.run(100); c.ear.writes.clear(); registers = []
    for v in (*range(11), 11, 1000, 0, 7):
        c.call("speaker_volume", v); (o, x, _), = c.ear.writes; assert o == 0x2C; registers.append(x); c.ear.writes.clear(); c.run(20)                         # one write, nothing in between
    assert registers == [*VOLUMES, 63, 63, 0, VOLUMES[7]], registers
    db = 20 * np.log10(VOLUMES[1:]); beside = abs(db - np.linspace(db[0], db[-1], 10)).max(); assert beside < 1, db        # VOLUME multiplies: even steps in dB
    c.call("speaker_volume", 0); c.run(60); n = len(c.ear.heard); c.run(200); c.ear.update()
    assert all(not x.any() for e in c.ear.heard[n - 1:] for x in e[3][-50:])                    # volume 0: the samples are 0, too
    c.call("speaker_volume", 5); c.run(100); c.call("speaker_stop"); sounds = c.ear.sound(); assert sounds[-1][2] == VOLUMES[5] and sounds[-1][3][:PIECE * 5].any()
    assert sum(len(x[3]) for x in sounds) == FIFO + c.pieces() * PIECE + FADE and c.call("speaker_played") == c.pieces() * PIECE; c.fine()
    return "VOLUME = %s: %.1f dB per step, at most %.1f dB beside an even scale" % (" ".join(map(str, VOLUMES)), (db[-1] - db[0]) / 9, beside)


# ------------------------------------------------------------------ microphone

def gaps(c, rate, lost=False):
    """compares what take has got with what the microphone has sent; the first two pieces are thrown away. Returns the difference (the offset that was
    removed) and the number of lost pieces"""
    got, sent = c.taken(), np.concatenate(c.mouth.sent).astype(int); k = 2; offset = []; assert len(got) > 5 * PIECE, len(got)
    for i in range(0, len(got), PIECE):
        while True:
            d = sent[k * PIECE:k * PIECE + PIECE] - got[i:i + PIECE]; k += 1; assert len(d) == PIECE, "piece %d was never sent" % (i // PIECE)
            if abs(np.diff(d)).max() <= abs(got).max() / 4096 + 2: break
            assert lost, "piece %d is not the one that follows" % (i // PIECE)
        offset.append(d)
    offset = np.concatenate(offset); assert abs(offset[:PIECE].mean() - 250) < 35 and abs(offset - 250).max() < 60, (offset[:PIECE].mean(), abs(offset - 250).max())
    return offset, k - 2 - len(got) // PIECE


@test(*itertools.product((8000, 11025, 16000), (0, 1)))
def microphone(rate, side):
    """a tone of 440 Hz + offset 250 + noise; the microphone is on one of two channels"""
    c = Camera(); c.microphone_side = side; c.record(300); control = clocks()[rate][1]; count = lambda: c.r32(symbols()["in"] + 8)
    assert c.listen(rate) == 0; clock = c.part(System).r; assert clock[0x70] == control, "%X" % clock[0x70]
    assert c.mouth.r[0x10] == 0x084821 and c.dma.r[MICROPHONE * 64] == 0x698D and c.dma.request(MICROPHONE) == 0x0F and c.dma.jobs[MICROPHONE].count == PIECE
    c.ahead(2500, MICROPHONE); c.call("microphone_stop"); n = count(); c.run(100); assert count() == n and not clock[0x70] >> 10 & 1
    assert MICROPHONE not in c.dma.jobs and c.dma.r[MICROPHONE * 64] == 0x200 and c.mouth.r[0x10] == 0x084821; offset, _ = gaps(c, rate); got = c.taken()
    real = CLOCK / 64 / ((control & 0x3FF) + 1); w = 2 * np.pi * 440 * np.arange(len(got)) / real; parts = []
    for i in range(0, len(got) - 1023, 1024):               # which sine fits best?
        part = slice(i, i + 1024); a = np.stack([np.sin(w[part]), np.cos(w[part]), np.ones(1024)], 1); x = np.linalg.lstsq(a, got[part], rcond=None)[0]
        parts.append((np.hypot(x[0], x[1]), np.arctan2(x[1], x[0]), x[2], (got[part] - a @ x).std()))
    loud, phase, mean, noise = np.array(parts).T; phase = np.ptp(np.unwrap(phase))
    assert abs(loud - 3000).max() < 30 and phase < .02 and abs(mean).max() < 35 and noise.max() < 100, (loud, phase, mean, noise); c.fine()
    return "%d samples, the phase of the tone moves by %.3f rad at most, offset %.0f was removed in the first piece and %.0f at the end" % (len(got), phase, offset[:PIECE].mean(), offset[-1])


@test()
def microphone_sides():
    """by chance the microphone is on the one or on the other channel whenever its amplifier has been switched on"""
    sides = []
    for k in range(10):                                     # starts of the camera
        c = Camera(ready=False); chance = c.part(Converter); chance.random.seed(k); c.record(60); c.listen(16000); c.run(300); c.call("microphone_stop")
        sides.append(chance.side); gaps(c, 16000); c.fine()
    for side in 1, 0, 0, 1:                                 # and as if it had been off between two recordings
        c.microphone_side = side; c.record(60); c.listen(16000); c.run(300); c.call("microphone_stop"); gaps(c, 16000)
    c.fine(); assert 2 < sum(sides) < 8, sides
    return "10 starts, %d of them with the first channel, and 4 recordings with changes in between: all of them right" % sum(sides)


@test(*itertools.product((.25, .75), (0, 1)))
def microphone_loud(high, side):
    """louder than the microphone can be, and not even: what is left without the offset has to stop at the end of the range and must not turn over"""
    c = Camera(); c.microphone_side = side; c.voice = lambda t, n, rate: np.where((t + np.arange(n) / rate) * 440 % 1 < high, 40000, -40000); c.record(100)
    c.listen(16000); c.run(1500); c.call("microphone_stop"); got = c.taken(); sent = np.concatenate(c.mouth.sent)[2 * PIECE:][:len(got)]
    assert (np.sign(got) == np.sign(sent)).all(), got[:40]; assert (got.max() == 32767) if high < .5 else (got.min() == -32768); c.fine()


@test()
def microphone_drift():
    """the offset changes while the microphone is on: a second later it is gone again"""
    c = Camera(); c.voice = lambda t, n, rate: np.where(t + np.arange(n) / rate < 1.5, 0, 1000); c.record(300)
    c.listen(16000); real = CLOCK / c.mouth.period(); c.run(3500); c.call("microphone_stop"); got = c.taken()
    new = int(np.ceil((1.5 - c.mouth.start) * real)) - 2 * PIECE; assert 15000 < new < len(got) - 17000 and got[new] - got[new - 1] > 500
    assert abs(got[new - 4096:new].mean()) < 20 and 900 < got[new:new + 256].mean() < 1050 and abs(got[new + 16000:].mean()) < 40; c.fine()
    return "a jump of 1000 is down to %.0f after a second" % got[new + 16000:new + 17000].mean()


@test()
def microphone_stop_waits():
    """take sleeps, although it must not: microphone_stop comes back only after it"""
    c = Camera(); c.record(100); c.slow("in", 1, 100000, sleeps=1); count = lambda: c.r32(symbols()["in"] + 8)
    for ms in 60, 100, 133, 170, 222: c.listen(16000); c.run(ms); c.call("microphone_stop"); n = count(); assert n; c.run(250); assert count() == n
    c.fine()


@test()
def microphone_registers():
    c = Camera(); r = c.part(Converter).r; c.record(100); c.listen(16000); c.run(100)
    for v, x in (0, 0), (20, 20), (31, 31), (32, 31), (99, 31), (15, 15): c.call("microphone_gain", v); assert r[0x44] == 0x100 | x and r[0x40] == 0x17
    assert c.listen(16000) == E_BUSY and c.listen(8000) == E_BUSY; c.call("microphone_stop"); c.call("microphone_stop"); n = len(c.taken())
    assert [c.listen(x) for x in (7999, 16001, 0, 44100)] == [E_BAD_DATA] * 4; assert c.listen(8000) == 0; c.call("microphone_stop"); assert len(c.taken()) == n; c.fine()


@test()
def microphone_quick():
    c = Camera(); c.record(4000); rates = c.memory(struct.pack("<3I", 8000, 11025, 16000)); q = c.memory(bytes(60 * 16)); free = c.call("mem_available")
    c.call("quick_microphone", rates, 3, q, 60, ms=60000); rows = list(struct.iter_unpack("<3Ii", c.read(q, 960)))
    assert all(result == 0 and then == count for _, count, then, result in rows) and c.call("mem_available") == free; c.fine()
    return "60 recordings, %d pieces" % rows[-1][1]


@test((8000,), (16000,))
def take_too_slow(rate):
    c = Camera(); c.record(300); c.slow("in", 4, int(PIECE / rate * 2.7e6)); c.listen(rate); c.run(2500); c.slow("in", 0, 0); c.run(100); c.call("microphone_stop")
    _, lost = gaps(c, rate, lost=True); assert lost > 10; c.fine(); return "%d whole pieces lost, %d are right" % (lost, len(c.taken()) // PIECE)


# ------------------------------------------------------------------ both

@test((48000, 8000, 0), (44100, 16000, 1), (8000, 11025, 0))
def both(rate, other, side):
    """three seconds together; the speaker stops and starts again in between, for the last second somebody switches interrupts off again and again"""
    c = Camera(); c.microphone_side = side; c.source(tone(rate)); c.record(400); c.start(rate); c.run(33); c.listen(other); c.run(1500); c.call("speaker_stop"); n = c.pieces()
    c.run(100); c.start(rate); c.run(500); c.call("others_block"); c.run(900); c.call("microphone_stop"); c.run(100); c.call("speaker_stop"); a, b = c.ear.sound()
    exact(a[3], c.delivered()[:n * PIECE]); exact(b[3], c.delivered(n), late=rate // 1000); gaps(c, other); c.fine(); c.silent()
    return "%d samples played, %d recorded" % (len(c.delivered()), len(c.taken()))


@test()
def long_block():
    """interrupts are off for longer than a piece: that is heard, but afterwards everything is as before"""
    c = Camera(); c.source(tone(16000)); c.record(200); c.start(16000); c.listen(16000); blocks = 13000, 20000, 31000, 45000
    for us in blocks: c.run(100); c.call("no_interrupts", us); c.run(70); c.ahead(60, SPEAKER, MICROPHONE)
    c.call("microphone_stop"); c.call("speaker_stop"); silent, _ = with_silence(np.concatenate([x[3] for x in c.ear.sound()]), c.delivered())
    assert silent <= sum(us > 16000 for us in blocks) and c.call("speaker_played") == c.pieces() * PIECE; c.fine("nothing to play", "words are lost")
    return "after blocks of up to 45 ms nothing is lost or repeated, %d pieces of silence, and one piece is ahead again" % silent


@test(("speaker",), ("microphone",))
def two_ends(side):
    """the interrupt of the DMA is blocked until about the moment at which the second piece ends, too: the driver has to see one or two ends, never
    three or none"""
    c = Camera(); c.source(tone(16000)); c.record(400); tries = range(-1400, 200, 36); masks, dma = c.interrupts.r, 1 << 0x40 - 0x38
    n, unit, start = (SPEAKER, c.ear, c.start) if side == "speaker" else (MICROPHONE, c.mouth, c.listen); start(16000); c.run(100)
    for late in tries:                                      # cycles after that moment
        while not (n in c.dma.waiting and c.dma.jobs[n].left > 50): c.run(.3)
        end = c.dma.end_of(n) + c.dma.jobs[n].count * unit.period() + late
        masks[0x30] |= dma; c.run((end - c.cycles) * 1000 / CLOCK); masks[0x30] &= ~dma; c.run(3); c.ahead(40, n)
    if side == "speaker": c.call("speaker_stop"); (*_, heard), = c.ear.sound(); lost, _ = with_silence(heard, c.delivered())
    else: c.call("microphone_stop"); _, lost = gaps(c, 16000, lost=True)
    assert 0 < lost <= len(tries), lost; c.fine(); return "%d moments, %d whole pieces %s" % (len(tries), lost, "of silence" if side == "speaker" else "lost")


# ------------------------------------------------------------------ errors

@test()
def wrong_calls():
    c = Camera(); f = symbols()["fill"]; c.call("speaker_stop"); c.call("microphone_stop"); assert c.call("speaker_played") == 0
    assert [c.start(x) for x in (0, 7999, 48001, 0xFFFFFFFF)] == [E_BAD_DATA] * 4 and not c.pieces()
    assert c.calls(("speaker_start", 8000, f), ("speaker_start", 8000, f), ("speaker_start", 44100, f)) == [0, E_BUSY, E_BUSY]
    c.run(50); c.call("speaker_stop"); c.call("speaker_stop"); exact(c.ear.sound()[0][3], c.delivered()); assert c.start(48000) == 0; c.call("speaker_stop"); c.fine(); c.silent()


@test()
def broken():
    """units that do not answer: nothing hangs"""
    class Never(Ear):                                       # its analog part never gets ready
        def read(self, o): return super().read(o) | (0x100 if o == 0x2C else 0)
    c = Camera(Never, ready=False); c.call("sound_init"); c.run(400); c.start(16000); c.run(50); c.call("speaker_stop"); exact(c.ear.sound()[0][3], c.delivered()); c.fine()

    class Dead(Mouth):
        def read(self, o): return super().read(o) & ~1
    c = Camera(Dead); assert c.listen(16000) == E_HARDWARE; ms = c.us[0] / 1000; assert 100 <= ms < 110, ms
    assert not c.part(System).r[0x70] >> 10 & 1 and not c.dma.jobs and c.listen(16000) == E_HARDWARE; c.fine()

    c = Camera(); c.start(16000); c.run(50); c.part(Timers).write(0x80, 0); n = c.pieces()      # the clock of the speaker stands still
    c.call("speaker_stop"); s = c.us[0] / 1e6; assert 1 <= s < 1.1, s; c.run(50); assert c.pieces() == n; c.silent(); c.fine(log=["speaker: the sound does not end"])
    c.start(8000); c.run(50); c.call("speaker_stop"); assert np.array_equal(c.ear.sound()[-1][3][FIFO:FIFO + PIECE], c.delivered(n)[:PIECE])
    return "microphone_start gives up after %.0f ms, speaker_stop after %.1f s" % (ms, s)


# ------------------------------------------------------------------ costs

def cost(speaker, microphone):
    """us for one piece in the interrupt and in the thread, without fill and take; two cycles per instruction"""
    c = Camera(); s = symbols(); c.record(200); thread = c.r32(s["work"] + 4); handler = c.r32(s["handlers"] + 4 * 0x38); n = [0, 0]; back = [None, None]

    def block(u, at, size, _):                              # back: where the interrupt, fill or take returns to; None = not inside
        if at == handler: back[0] = u.reg_read(UC_ARM_REG_LR)
        elif at == back[0]: back[0] = None
        if at in (s["fill"], s["take"]): back[1] = u.reg_read(UC_ARM_REG_LR)
        elif at == back[1] and not back[0]: back[1] = None
        if back[0]: n[0] += size // 4
        elif not back[1] and c.r32(s["thread_current"]) == thread: n[1] += size // 4

    if speaker: c.start(16000)
    if microphone: c.listen(16000)
    c.run(200); c.watch(UC_HOOK_BLOCK, block); c.run(800); c.fine(); return [x / 50 * 2 * 1e6 / CLOCK for x in n] + [c.call("stack_left", ord("s") | ord("o") << 8)]


@test()
def costs():
    a, b, stack = cost(True, False); d, e, other = cost(False, True); percent = (a + b + d + e) / 160; stack = min(stack, other)
    assert all(.5 < x < 10 for x in (a, d)) and all(1 < x < 200 for x in (b, e)) and percent < 1, (a, b, d, e)
    c = Camera(ready=False); c.call("sound_init"); c.run(100); short = c.call("stack_left", ord("s") | ord("p") << 8); assert stack > 1024 and short > 100
    return ("per piece: speaker %.1f us in the interrupt + %.1f in the thread, microphone %.1f + %.1f; both at 16 kHz %.2f %% of the time; %d of 2048 bytes of stack are "
            "left for fill and take, %d of 512 while switching on" % (a, b, d, e, percent, stack, short))


# ------------------------------------------------------------------ start

def one(name, case):
    start = time.time()
    try: ok, text = True, globals()[name](*case) or ""
    except Exception as e:
        at = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename == __file__][-2:]; ok, text = False, "line %s: %s: %s" % (at, type(e).__name__, str(e)[:1500])
    return ok, text, time.time() - start


if __name__ == "__main__":
    start = time.time(); make.build(NAME, [s for s in SOURCES if os.path.exists(os.path.join(ROOT, s))]); failed = 0
    jobs = [t for t in TESTS if not sys.argv[1:] or any(w in t[0] for w in sys.argv[1:])]
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for (name, case), (ok, text, s) in zip(jobs, pool.map(one, *zip(*jobs))):
            failed += not ok; print("%-32s %s %5.1f s  %s" % (" ".join([name, *map(str, case)]), "ok    " if ok else "FAILED", s, text), flush=True)
    print("%d of %d checks failed, %.0f s" % (failed, len(jobs), time.time() - start)); sys.exit(failed > 0)
