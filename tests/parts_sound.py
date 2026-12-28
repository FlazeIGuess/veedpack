"""Speaker and microphone for machine.py, modelled from docs/hardware/sound.md.

    m.part(Speaker).sound()             [(ms, samples per second, volume 0 to 63, numpy array of int16), ...]: everything that was heard, one entry for every change
    m.voice = lambda t, n, rate: ...    what the microphone hears: n samples (float, 0 = silence) from second t on; default: a tone of 440 Hz
    m.keep_sound = False                for long runs that only look at the times

Values go through a FIFO like in the chip, DMA pieces follow each other without a gap if the next one has been written ahead. What would crackle, pop or lose samples ends up in m.problems."""
import numpy as np
from parts import Block, Cache, Converter, Dma, CLOCK, Pins, System, Timers


def signed(d): return np.frombuffer(bytes(d), "<i2")


class Speaker(Block):
    base, stream, SIZE = 0xC00E0000, 0x0A, 16

    def __init__(self, m):
        super().__init__(m); self.r = {0: 0xD, 0x20: 0}; self.fifo = np.zeros(0, np.int16); self.t = 0; self.heard = []; self.empty = None; self.starting = self.ramp = 0; self.said = set()

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("speaker: " + what)

    def period(self):
        """cycles from one value to the next, None = the output stands still"""
        t = self.m.part(Timers).r
        if not t.get(0x80, 0) & 0x2000: return None
        return self.m.part(Timers).step(4) * (0x10000 - (t.get(0x88, 0) & 0xFFFF)) * (2 if self.r[0x20] >> 10 & 3 == 3 else 1)

    def read(self, o):
        self.update()
        if o == 8: return self.r.get(o, 0) & 0x7FFF | (len(self.fifo) >= self.SIZE) << 15
        if o == 0x2C: return self.r.get(o, 0) | (self.m.cycles < self.starting) << 8
        return self.r.get(o, 0)

    def write(self, o, v):
        self.update(); was = self.r.get(o, 0)
        if o == 4:
            if len(self.fifo) >= self.SIZE: self.once("a value is lost, the FIFO was full")
            else: self.arrive(np.array([v & 0xFFFF], np.uint16).astype(np.int16))
            return
        if o in (0, 0x20):
            if v & 0x4000: self.once("its own interrupts are not modelled")
            v &= ~0x8000
        self.r[o] = v
        if o != 0: return
        if v & 0x1000 and not was & 0x1000: self.starting = self.m.cycles + CLOCK // 200                # 5 ms, guess
        a, b = was & 15, v & 15
        if a != b and v & 0x1000:
            if self.m.cycles < self.starting: self.once("LEVEL changed before the analog part is ready (bit 8 of VOLUME)")
            if not (was | v) & 0x40:
                if abs(a - b) > 2: self.once("pops, LEVEL jumps from %d to %d" % (a, b))
                if self.m.cycles - self.ramp < CLOCK // 500: self.once("pops, LEVEL changes faster than every 2 ms")
            self.ramp = self.m.cycles
        if not v & 0x40 and v & 0x30: pass
        if v & 0x40 and not was & 0x40: self.silent()

    def silent(self):
        """output muted or stopped: the values may run out now"""
        if self.empty is not None and self.m.cycles - self.empty > CLOCK // 500: self.once("ran out of values %.1f ms before it was muted" % ((self.m.cycles - self.empty) * 1000 / CLOCK))
        self.empty = None

    def arrive(self, values):
        if len(values) and self.empty is not None:
            if not self.r[0] & 0x40: self.once("nothing to play for %.2f ms in the middle of a sound" % ((self.m.cycles - self.empty) * 1000 / CLOCK))
            self.empty = None
        self.fifo = np.concatenate([self.fifo, values])

    def refill(self):
        """the DMA keeps the FIFO full"""
        d = self.m.part(Dma)
        while (n := d.serves(self.stream)) is not None and len(self.fifo) < self.SIZE and self.r[0] & 0x2000:
            j = d.jobs[n]
            if j.size != 2 or j.v & 0x30000 or d.r.get(n * 64 + 0x18, 0): self.once("DMA with wrong size, burst or time limit"); return
            k = min(self.SIZE - len(self.fifo), j.left); self.arrive(signed(self.m.read(j.src + (j.count - j.left) * 2, k * 2))); j.left -= k
            if not j.left: d.piece_done(n)

    def update(self):
        now, p = self.m.cycles, self.period(); self.refill()
        if p is None:
            if self.t is not None: self.t = None; self.silent()
            return
        if self.t is None: self.t = now; self.rate = p; self.check()
        if p != self.rate: self.once("the rate or the mode changed during a sound"); self.rate = p
        while (n := int((now - self.t) / p)) > 0:
            k = min(n, len(self.fifo))
            if not k:
                if self.empty is None: self.empty = int(self.t)
                self.t += n * p; return
            out, self.fifo = self.fifo[:k], self.fifo[k:]; muted = self.r[0] & 0x70; volume = 0 if muted else self.r.get(0x2C, 0) & 63
            if getattr(self.m, "keep_sound", True):
                if self.heard and self.heard[-1][1:3] == [p, volume] and abs(self.heard[-1][4] - self.t) < p / 2: self.heard[-1][3].append(out)
                else: self.heard.append([self.t, p, volume, [out], 0])
                self.heard[-1][4] = self.t + k * p
            self.t += k * p; self.refill()

    def check(self):
        s = self.m.part(System).r; a, b = self.r[0], self.r[0x20]
        if a & 0x3820 != 0x3800 or b & 0x3000 != 0x3000 or b >> 10 & 3 < 2 or not self.r.get(8, 0) & 0x100: self.once("is not set up (A %X, B %X)" % (a, b))
        if s.get(0x64, 0) >> 8 & 7 != 1: self.once("0xD0000064 bits 10:8 are not 1")
        if not self.m.part(Pins).output(0x24): self.once("pin 0x24 is not 1")

    def end_of(self, j):
        """when the last value of this DMA piece is in the FIFO"""
        self.update(); p = self.period()
        return self.t + j.left * p if p and self.t is not None else None

    def tick(self): self.update()

    def next(self):
        """nothing happens here without DMA except that the FIFO runs empty"""
        return None

    def sound(self): self.update(); return [(t * 1000 / CLOCK, CLOCK / p, volume, np.concatenate(l)) for t, p, volume, l, _ in self.heard]


class Microphone(Block):
    """m.microphone_side = 0 or 1 chooses the channel on which the microphone is; otherwise it changes by chance whenever its amplifier is switched on"""
    base, stream, SIZE = 0xC0200000, 0x0F, 8

    def __init__(self, m): super().__init__(m); self.r = {0x10: 0x4A20, 0x18: 1}; self.words = np.zeros(0, np.uint32); self.t = None; self.count = 0; self.said = set(); self.random = np.random.default_rng(1)

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("microphone: " + what)

    def period(self):
        v = self.m.part(System).r.get(0x70, 0x1E); return 64 * (1 + (self.r[0x10] >> 21 & 1)) * ((v & 0x3FF) + 1) if v >> 10 & 1 else None

    def side(self):
        s = getattr(self.m, "microphone_side", None); return self.m.part(Converter).side if s is None else s

    def read(self, o): self.update(); return self.r.get(o & 0x1F, 0)

    def write(self, o, v):
        self.update(); o &= 0x1F
        if o == 0x10 and v >> 18 & 1: self.words = self.words[:0]
        self.r[o] = v

    def samples(self, n):
        rate = CLOCK / self.period() * (1 + (self.r[0x10] >> 21 & 1)); t = self.m.ms / 1000 if not self.count else self.start + self.count / rate
        if not self.count: self.start = t
        c = self.m.part(Converter).r; on = c.get(0x40, 0) & 31 == 0x17 and c.get(0x44, 0) & 0x100; gain = 10 ** (((c.get(0x44, 0) & 31) - 15) * 1.5 / 20)
        voice = getattr(self.m, "voice", None) or (lambda t, n, rate: 3000 * np.sin(2 * np.pi * 440 * (t + np.arange(n) / rate)))
        a = (voice(t, n, rate) * gain + 250 + self.random.normal(0, 90, n)) if on else np.zeros(n); self.count += n; return np.clip(a, -32768, 32767).astype(np.int16)

    def update(self):
        p = self.period(); now = self.m.cycles
        if p is None: self.t = None; self.count = 0; return
        if self.t is None: self.t = now; self.rate = p
        if p != self.rate: self.once("new rate during a recording"); self.rate = p
        d = self.m.part(Dma)
        while (n := int((now - self.t) / p)) > 0:
            job = d.serves(self.stream); k = min(n, 4096, d.jobs[job].left if job is not None else 4096)
            if self.r[0x10] >> 21 & 1: a = self.samples(2 * k).astype(np.uint16).astype(np.uint32) * self.side(); w = a[0::2] | a[1::2] << 16
            else: w = self.samples(k).astype(np.uint16).astype(np.uint32) << 16 * self.side()
            self.t += k * p; self.words = np.concatenate([self.words, w])
            if job is None:
                if len(self.words) > self.SIZE: self.once("words are lost, nobody has fetched them"); self.words = self.words[-self.SIZE:]
                continue
            j = d.jobs[job]
            if self.r[0x10] & 0x0C4A21 != 0x084821: self.once("is not set up (CONTROL %X)" % self.r[0x10])
            if j.size != 4 or j.v & 0x30000 or d.r.get(job * 64 + 0x18, 0): self.once("DMA with wrong size, burst or time limit"); return
            if j.dst & 15 or j.count & 3: self.once("buffer is not aligned to the cache")
            k = min(len(self.words), j.left); at = (j.dst & 0x7FFFFF) + (j.count - j.left) * 4
            if j.dst != 0xF8500000: self.m.write(at, self.words[:k].astype("<u4").tobytes())
            self.words = self.words[k:]; j.left -= k
            if not j.left: self.m.part(Cache).unit_wrote(j.dst, j.count * 4) if j.dst != 0xF8500000 else None; d.piece_done(job)

    def end_of(self, j): self.update(); p = self.period(); return self.t + max(1, j.left - len(self.words)) * p if p and self.t is not None else None
    def tick(self): self.update()


SOUND = [Speaker, Microphone]
