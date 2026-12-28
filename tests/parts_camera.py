"""The way of a camera picture for machine.py: sensor, serial bus, MIPI receiver, colour processor, scaler. Modelled from docs/hardware/camera.md and camera-isp.md.

    m.scene = lambda ms: array of 720 x 1280 x 3 bytes      what is in front of the camera (default: a chart with a moving square)
    m.brightness = 1.0                                      light in the room; 1.0 looks right with 375 lines and gain 4
    m.part(TwoWire).sensor.regular = False                  from now on the sensor sends something, but no pictures (camera-isp.md, "When no regular pictures come")
    m.part(TwoWire).sensor.spoilt = 2                       that happens at the next two starts although everything is right

The model is strict: a register without its value, a wrong order or a missing gate gives no picture and an entry in m.problems, like the real parts, only with an explanation."""
import struct
from parts import Block, Cache, CLOCK, Pins, System

NOWHERE = 0xF8500000                        # this address means "no RAM"
DOTS = 43_200_000                           # per second, from the sensor
TINT = 1 / 1.27, 1.0, 1 / 1.95              # colour of the light and of the sensor, before the white balance


def chart(ms):
    """grey wall, six coloured fields and a grey one, and a white square that moves once around in 2 seconds"""
    import numpy as np
    if not hasattr(chart, "wall"):
        a = np.zeros((720, 1280, 3), np.uint8); a[:] = np.linspace(90, 150, 1280)[None, :, None]
        for i, c in enumerate(((200, 40, 40), (40, 170, 60), (50, 70, 200), (220, 200, 50), (60, 190, 200), (190, 60, 180), (128, 128, 128))): a[420:660, 180 + i * 134:290 + i * 134] = c
        chart.wall = a
    a = chart.wall.copy(); t = ms / 2000 % 1; x = 200 + int(800 * abs(2 * t - 1)); a[80:200, x:x + 120] = 245; return a


class Sensor:
    """1280 x 720 behind the serial bus. What has been written stays there until a reset, also while the sensor has no clock: nobody knows what the real one keeps"""
    RESET = bytes.fromhex("""
        00 1F 00 FF FF 1F 1F 40 00 01 08 48 40 50 11 04 28 80 00 81 80 44 C0 40 99 20 80 49 02 00 10 00
        6E 03 00 03 80 D0 22 6C 15 03 64 13 00 00 BA 40 8C 0C 40 0C 44 48 00 00 00 41 2F 30 C0 00 00 00
        00 84 02 00 40 81 20 62 0A 10 05 00 00 00 00 00 02 00 00 00 00 00 72 C0 30 87 00 B0 C0 C4 83 01
        20 10 00 0F C0 37 16 78 80 BB 1B 00 40 02 0C 00 C9 8A C8 63 03 2B 40 06 90 00 82 57 28 00 4C 52
        01 C0 00 28 26 03 00 80 80 00 40 01 01 C1 40 80 00 12 00 40 00 00 84 00 45 48 58 83 01 00 F8 00
        00 0F 00 00 C0 00 02 00 00 28 00 00 E4 11 10 22 7B FF 80 00 00 04 82 49 00 00 00 00 17 10 10 00
        0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A
        0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A 0A""")
    # the list of camera.md, "The values" (first register: values), and the registers where other values make sense, too
    VALUES = {int(first, 16) + i: v for first, values in (run.split(":") for run in """
        0C: 00 A0 / 0F: 84 24 / 1B: 4F / 1E: 04 10 80 04 EE 02 / 27: 36 / 2A: 2B / 2F: 60 / 31: 07 14 12 1C 1C / 3A: AC 18 5D 80 6E / 45: 01 08 46 / 49: 04 01
        / 56: 12 60 18 20 / 5B: A0 6C 44 81 / 64: D2 12 43 79 00 78 28 20 50 / 6E: 2C / 70: 8C 6D 6A 46 02 / 78: 8E / 7A: 66 / 7F: 56 / 85: 14 40 / 89: 01 00
        / 8D: 41 / 8F: 90 / 93: 00 C0 / 9C: E1 / A3: 40 87 03 00 80 / A9: 48 / B1: 00 / B5: 0C / B7: 4A / BC: 11""".split("/")) for i, v in enumerate(bytes.fromhex(values))}
    FREE = {0x00, 0x01, 0x02, 0x12, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x48, *range(0xC0, 0xC6)}
    NEEDED = {0x22, 0x6E, 0x74}                              # no pictures without them. What comes instead has not been measured; here it is the worst, the same as without the pulse

    def __init__(self, m): self.m, self.r, self.values, self.spoilt, self.busy, self.changes = m, dict(enumerate(self.RESET)), [], 0, 0, 0; self.sleep()

    def sleep(self):
        """since: when the first picture has begun, None = sends nothing"""
        self.since, self.regular, self.pulse = None, False, False

    def clock(self):
        s, d, p = self.m.part(System).r, self.m.parts[0xD0500000].r, self.m.part(Pins).r
        return bool(s.get(0x58, 0) & 2 and s.get(0x0C, 0) & 0x6900 == 0x2900 and d.get(0x244, 0) & 0x800 and p.get(0x10C, 0) & 0xF00000 == 0x400000)

    def awake(self):
        if self.m.cycles < self.busy: self.m.problem("sensor: used too soon after its reset")

    def read(self, n): self.awake(); return self.r[n & 255]

    def write(self, n, v):
        self.awake()
        if n == 0x12 and v & 0x80: self.r = dict(enumerate(self.RESET)); self.busy = self.m.cycles + CLOCK // 100; return self.sleep()
        if n == 0x48 and self.r[n] & ~v & 0x80: self.pulse = self.r[0x12] & 0x40 > 0
        if n not in (0x0A, 0x0B): self.r[n] = v
        if n == 0x1F and v & 0x80:
            self.changes += 1
            for i in (0xC0, 0xC2, 0xC4):
                if self.r[i] in (0, 1, 2): self.r[self.r[i]] = self.r[i + 1]
        if n in (0, 1, 2) or n == 0x1F and v & 0x80: self.values.append((self.picture() + 2 + self.changes % 2, self.lines(), self.gain()))          # measured: in half of the cases one picture later
        if n == 0x12 and v & 0x40: self.sleep()
        if n == 0x12 and v & 0x44 == 4 and self.since is None: self.run()

    def run(self):
        want = {**dict(enumerate(self.RESET)), **self.VALUES}; wrong = [n for n in want if self.r[n] != want[n] and (n not in self.FREE or n in self.VALUES and self.r[n] == self.RESET[n])]
        if wrong: self.m.problem("sensor: registers without their value: %s" % " ".join("%02X" % n for n in wrong))
        if not self.pulse: self.m.problem("sensor: bit 7 of register 48 has to go from 1 to 0 while the sensor sleeps")
        self.regular = self.pulse and not self.NEEDED & set(wrong) and self.r[0x22] | self.r[0x23] << 8 >= 750 and not self.spoilt; self.spoilt -= self.spoilt > 0
        self.since = self.m.cycles; self.values = [(0, self.lines(), self.gain())]

    def lines(self): return self.r[1] | self.r[2] << 8
    def gain(self): g = self.r[0]; return (1 << (g >> 4 & 7)) * (1 + (g & 15) / 16)
    def line(self): return (self.r[0x20] | self.r[0x21] << 8) * 2 * CLOCK // DOTS         # in cycles
    def period(self): return self.line() * (self.r[0x22] | self.r[0x23] << 8)
    def picture(self): return (self.m.cycles - self.since) // self.period() if self.since is not None else 0

    def light(self, n):
        """exposure x gain of picture n; 1.0 = 375 lines, gain 4"""
        while len(self.values) > 1 and self.values[1][0] <= n: self.values.pop(0)
        _, lines, gain = self.values[0]; return min(lines, self.period() // self.line()) * gain / 1500


class TwoWire(Block):
    """camera.md, serial bus: I2C 0 with the sensor at address 0x40; single jobs and lists"""
    base, IRQ = 0xC00B0000, (0x28,)

    def __init__(self, m): super().__init__(m); self.sensor = Sensor(m); self.end = None; self.stop = 0; self.over = self.nack = self.done = self.sending = False; self.list = []; self.pairs = []; self.tries = 0; self.used = False; self.bytes = 0; self.number = 0; self.on = None

    def tick(self):
        clock = self.sensor.clock()
        if clock and self.on is None: self.on = self.m.cycles
        if not clock and self.on is not None: self.on = None; self.sensor.sleep()
        if self.end and self.m.cycles >= self.end[0]: job = self.end[1]; self.end = None; job()

    def next(self):
        if self.sensor.clock() != (self.on is not None): return self.m.cycles + 1
        return self.end[0] if self.end else self.stop if self.stop > self.m.cycles else None

    def bit(self): return 2 * ((self.r.get(0x14, 0) & 255 | (self.r.get(0, 0) & 15) << 8) + 1)
    def later(self, bits, job): self.end = (self.m.cycles + bits * self.bit(), job)

    def ready(self):
        p = self.m.part(Pins).r
        if p.get(0x108, 0) >> 25 & 3 or p.get(0x28, 0) >> 4 & 3 or p.get(0x24, 0) >> 4 & 3 != 3: self.m.problem("serial bus: pins are not set up"); return False
        if self.bit() < CLOCK // 400000: self.m.problem("serial bus: faster than 400 kHz"); return False
        if self.on is not None and self.m.cycles - self.on < CLOCK // 100: self.m.problem("sensor: used too soon after its clock has started")
        return self.on is not None

    def read(self, o):
        if o == 0: return self.r.get(0, 0) & ~0x50 | self.over << 4 | bool(self.asks()) << 6
        if o == 4: return self.r.get(4, 0) & ~0x21 | 0x20 * bool(self.busy() or self.m.cycles < self.stop) | self.nack
        return self.r.get(o, 0)

    def busy(self): return self.bytes > 0 or self.sending

    def reset(self):
        """bits 6:5 of 0xD0000018"""
        self.end = None; self.over = self.nack = self.done = self.sending = self.used = False; self.list, self.pairs, self.bytes = [], [], 0

    def asks(self): return self.done or self.over and self.r.get(0, 0) & 0x20

    def alarm(self):
        """list mode: a refusal or the end, but only while bit 5 is on"""
        if self.r.get(0, 0) & 0x20 and self.r.get(0x18, 0) & 0x80: self.done = True; self.m.irq(0x28)

    def write(self, o, v):
        if o == 0:
            going = v & 0x10 and self.over
            if v & 0x10: self.over = False
            if v & 0x40 and self.done: self.done = self.nack = False
            self.r[0] = v & ~0x50
            if self.nack: self.alarm()
            if going and self.bytes: self.byte()
        elif o == 4:
            self.r[4] = v
            if v & 0x20:
                if self.pairs: return self.m.problem("serial bus: started in the middle of a list. It looks idle for 5 us after every pair")
                if self.busy(): return self.m.problem("serial bus: started while it is busy")
                if self.r.get(0x18, 0) & 0x80: return self.start_list()
                self.over = False; self.bytes = 1; ok = self.ready(); a = self.r.get(0x0C, 0); self.later(10, lambda: self.end_byte(ok and a == (0x80 if v & 0x40 else 0x81)))
            elif self.pairs: self.m.problem("serial bus: stopped in the middle of a list")
            elif self.bytes: self.bytes = 0; self.end = None; self.stop = self.m.cycles + 2 * self.bit()
        elif o == 0x24 and self.r.get(0x18, 0) & 0x80: self.list.append(v & 255)
        elif o == 0x18:
            if self.pairs: self.m.problem("serial bus: mode changed in the middle of a list")
            self.r[o] = v
            if self.nack: self.alarm()
        else: self.r[o] = v

    def end_byte(self, ok):
        self.nack = not ok; self.over = True
        if self.r.get(0, 0) & 0x20: self.m.irq(0x28)

    def byte(self):
        """the program has let the bus go on"""
        self.bytes += 1
        if self.r[4] & 0x40:
            v = self.r.get(0x0C, 0) & 255
            def sent():
                if self.bytes == 2: self.number = v
                elif self.bytes > 2: self.sensor.write(self.number, v); self.number += 1
                self.end_byte(True)
            self.later(9, sent)
        else:
            def received(): self.r[0x0C] = self.sensor.read(self.number); self.number += 1; self.end_byte(True)
            self.later(9, received)

    def start_list(self):
        l, self.list = self.list, []
        if not l or len(l) % 2 or len(l) > 16: return self.m.problem("serial bus: a list has 1 to 8 pairs")
        if self.used: self.m.problem("serial bus: another list without a reset of the unit (0xD0000018 bits 6:5) in front of it, the real one gets out of step")
        self.used = True
        self.over = False; self.pairs = list(zip(l[::2], l[1::2])); self.tries = 0; self.pair(self.r.get(0, 0) & 0x20)

    def pair(self, refused=False):
        """every pair is a transfer of its own, a refused one is repeated twice. Measured: with the interrupt on, the first address is always refused"""
        refused = refused or not self.ready() or self.r.get(0x20) != 0x80 or self.r.get(0x28) != 1; self.sending = True

        def address():
            self.nack = bool(refused)
            if refused: self.tries += 1; self.alarm(); self.later(2, stop)
            else: self.later(19, value)

        def value():
            self.sensor.write(*self.pairs[0]); self.nack = not self.ready(); self.tries = self.tries + 1 if self.nack else 3
            if self.nack: self.alarm()
            stop()

        def stop():
            self.sending = False
            if self.tries == 3: self.pairs.pop(0); self.tries = 0
            if self.pairs: self.end = (self.m.cycles + self.bit() // 2, self.pair)          # looks idle
            else: self.alarm()
        self.later(10, address)

    def irq_active(self, n): return self.asks()


class Receiver(Block):
    """camera.md: MIPI receiver"""
    base = 0xD0F00000

    def __init__(self, m): super().__init__(m); self.since = None
    def read(self, o): return {0x24: 0x2B if self.arrives() else 0, 0x28: 0x303 if self.arrives() else 0, 0x34: int(self.arrives()), 8: 5, 0x18: 0xFA00FA}.get(o, self.r.get(o, 0))

    def write(self, o, v):
        if o == 0x80: self.r[o] = self.r.get(o, 0) & ~v; return
        on = self.r.get(0, 0) & 1; self.r[o] = v
        if o == 0 and v & 1 and not on:
            self.since = self.m.cycles
            if self.m.part(TwoWire).sensor.since is not None: self.once("MIPI receiver was switched on while the sensor was sending")
        if o == 0 and not v & 1: self.since = None

    def arrives(self):
        s = self.m.part(TwoWire).sensor
        if self.since is None or s.since is None: return False
        good = self.r.get(0x0C, 0) & 0xFFFF00FF == 0x00010007 and 2 <= self.r.get(0x0C, 0) >> 8 & 255 <= 32 and (self.r.get(0x10), self.r.get(0x14), self.r.get(0x20)) == (0x10002, 0x2D20500, 0x80)
        if not good: self.once("MIPI receiver is not set up")
        if self.since > s.since: self.once("MIPI receiver was switched on after the sensor")
        return good and self.since <= s.since

    def once(self, what):
        if what not in self.__dict__.setdefault("said", set()): self.said.add(what); self.m.problem(what)


class Processor(Block):
    """camera-isp.md: front end and colour processor"""
    base, IRQ = 0xD0800000, (0x2C,)
    RESET = {0x014: 0x202040, 0x01C: 0x80, 0x0C0: 0x20, 0x0C4: 0x20, 0x0C8: 0x20, 0x0CC: 0x20, 0x0D4: 0x20, 0x240: 0x300, 0x10C: 0x211, 0x408: 0x1001, 0x418: 0, 0x41C: 0}
    FRONT = {0x600: 0x10, 0x610: 4, 0x61C: 0, 0x638: 0, 0x63C: 0x1FF, 0x650: 0x1002, 0x654: 0x2002, 0x658: 0x2D0500, 0x664: 0x3F}
    FIXED = {0x010: 2, 0x0EC: 0xF00C, 0x0F0: 0x3F, 0x0F4: 0, 0x170: 0x280, 0x198: 0x2D00500, 0x224: 0x28, 0x230: 0x8A0, 0x240: 0xC320, 0x324: 0}

    def __init__(self, m):
        super().__init__(m); self.r = dict(self.RESET); self.flags = self.front = 0; self.tables = {}; self.done, self.stage = -1, 2; self.said = set(); self.since_run = 0
        self.second = False; self.behind = self.place = self.blocks = 0; self.due = None        # cells: which buffer, so many blocks are there already, its address

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("colour processor: " + what)

    def read(self, o):
        if o == 0x164: return self.flags
        if o == 0x67C: return self.front
        if o == 0x248: return (self.flags & self.r.get(0x158, 0) != 0) | (self.front & self.r.get(0x680, 0)) << 1
        if o == 0x2A4: return self.m.cycles // 7680 % 750 if self.running() else 0
        if o == 0x408: return self.r.get(o, 0) & 0x7FFF | self.second << 15
        return self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x164: self.flags &= ~v; return
        if o == 0x67C: self.front &= ~v; return
        if o == 0x228 and v & 0x30 != 0x20: self.since_run = 0; self.due = None
        if o == 0x17C and v & 1: self.r = {k: x for k, x in self.r.items() if k >= 0x600} | self.RESET; self.behind = 0
        if o == 0x664 and v & 0x100: self.r = {k: x for k, x in self.r.items() if k < 0x600} | {0x610: 0x1000}
        if o >= 0x800:
            n = self.r.get(0, 0) & 255
            if self.r.get(0, 0) != n * 0x101 or not n: self.once("table written, but none is selected")
            self.tables.setdefault(n, {})[(o - 0x800) // 4] = v; return
        self.r[o] = v

    def running(self):
        if self.r.get(0x228, 0) & 0x30 != 0x20 or not self.m.part(Receiver).arrives(): return False
        if self.since_run and not self.r.get(0x180, 0) & 0xE0: self.once("stands still after the first picture, one of bits 7:5 of +0x180 has to be 1"); return False
        return True

    def frame_time(self):
        """(number of the picture that arrives now, cycles when its last line is there)"""
        s = self.m.part(TwoWire).sensor; n = s.picture(); return n, s.since + n * s.period() + 725 * s.line()

    STAGES = ("cells", CLOCK * 183 // 100000), ("white", CLOCK * 12 // 100000), ("end", 0)            # measured: so long before the end of a picture

    def next(self):
        if not self.running(): return None
        s = self.m.part(TwoWire).sensor
        if not s.regular: return min(self.due) if self.due else self.m.cycles + 1
        n, end = self.frame_time()
        for i, (_, before) in enumerate(self.STAGES):
            if (n, i) > (self.done, self.stage): return end - before
        return end + s.period() - self.STAGES[0][1]

    def size(self):
        """window and size of the output, or None if the registers do not fit together"""
        g = self.r.get; x, w, y, h = g(0xDC, 0), g(0xE0, 0), g(0xE4, 0), g(0xE8, 0); ow, oh = g(0x304, 0) & 0xFFF, g(0x304, 0) >> 12
        good = 0 < w and x + w <= 1280 and 0 < h and y + h <= 720 and g(0xD8, 0) == (x != 0) | (y != 0) << 1 and g(0x178) == w and g(0x208) == 0x1000 + ow and g(0x30C) == g(0x304)
        fh = 0 if ow == w else ow * 65536 // w + 1; fv = 0 if oh == h else (oh + 3) * 65536 // h
        good = good and (ow == w or g(0xB0) == g(0xB4) == fh) and (oh == h or g(0xA8) == g(0xAC) == fv) and g(0xB8) == 0x110 | (ow != w) << 11 | (oh != h) << 7 and ow <= w and oh <= h
        if not good: self.once("crop and size do not fit together"); return None
        return x, y, w, h, ow, oh

    def works(self):
        s = self.m.part(System).r; g = self.r.get
        if not (s.get(0x10, 0) >> 14 & 1 and s.get(0xE0, 0) >> 11 & 1 and s.get(0x1C, 0) >> 3 & 1 and s.get(8, 0) & 0x1F == 0x19): self.once("a clock gate is closed or 0xD0000008 is wrong"); return False
        bad = [k for k, v in {**self.FRONT, **self.FIXED}.items() if g(k, 0) != v]
        if g(0x620) not in (0x20500, 0x500) or g(0x624) not in (0x202D0, 0x2D0): bad.append(0x620)
        if not g(0xD0, 0) & 0x10: bad.append(0xD0)
        for bit, table, words, what in ((g(0xD0, 0) >> 8 & 1, 2, 128, "gamma"), (g(0xD0, 0) & 7 == 3, 14, 64, "brightness curve")):
            if bit and len(self.tables.get(table, {})) != words: self.once("the table for %s is not loaded" % what); return False
        if bad: self.once("wrong value in " + " ".join("+%03X" % k for k in bad)); return False
        return self.size() is not None

    # --- the picture -----------------------------------------------------------------------
    def raw(self, n, rows, columns):
        """linear red, green, blue (1.0 = full) of picture n at these places"""
        import numpy as np
        s = self.m.part(TwoWire).sensor; a = (self.m.scene or chart)((s.since + n * s.period()) * 1000 / CLOCK)
        a = a[::-1 if s.r[0x12] & 0x10 else 1, ::-1 if s.r[0x12] & 0x20 else 1][np.ix_(rows, columns)]
        t = np.minimum((np.arange(256) / 255.0)[:, None] ** 2.2 * self.m.brightness * s.light(n) * np.array(TINT), 1.0); return np.stack([t[:, i][a[..., i]] for i in range(3)], -1)

    def curve(self):
        import numpy as np
        t = self.tables[2]; out = np.zeros(1024)
        for i in range(128):
            v = t[i]; x = v & 255; steps = [v >> 8 + 2 * k & 3 for k in range(6)] + [v >> 20 & 15]
            for k in range(8): out[i * 8 + k] = x; x += steps[k] if k < 7 else 0
        return np.minimum(out, 255)

    def finished(self, n, rows, columns):
        """bytes red, green, blue after all units that are on"""
        import numpy as np
        g = self.r.get; a = self.raw(n, rows, columns); d = g(0xD0, 0)
        if d >> 7 & 1: a = a * np.array([g(0xC0) & 511, g(0xC4) & 511, g(0xC8) & 511]) / 64
        a = np.minimum(a * g(0xD4) / 64, 1.0); a = self.curve()[(a * 1023).astype(int)] if d >> 8 & 1 else a * 255
        if g(0x12C, 0) >> 11 & 1:
            s = lambda v: (v & 1023) - 1024 * (v >> 9 & 1); w = [g(k, 0) for k in (0x11C, 0x120, 0x124, 0x128, 0x12C)]
            k = np.array([[s(w[0]), s(w[0] >> 12), s(w[1])], [s(w[1] >> 12), s(w[2]), s(w[2] >> 12)], [s(w[3]), s(w[3] >> 12), s(w[4])]]) / 64; a = np.clip(a @ k.T, 0, 255)
        if d & 7 == 3 or g(0x154, 0) >> 4 & 1:
            y = a @ np.array([.299, .587, .114]); u = a - y[..., None]
            if g(0x154, 0) >> 4 & 1: y = np.clip(y * (g(0x14) & 255) / 128 + ((g(0x0C, 0) & 255) ^ 128) - 128, 0, 255); u = u * (g(0x14) >> 8 & 255) / 32
            if g(0x154, 0) >> 4 & 1:                         # hue
                s = lambda v: (v & 255) - 256 * (v >> 7 & 1); cb, cr = u[..., 2] / 1.772, u[..., 0] / 1.402; h, k = g(0x14C, 0), g(0x150, 0)
                cb, cr = (cb * s(h >> 8) + cr * s(h)) / 64, (cr * s(k >> 8) + cb * s(k)) / 64; u = np.stack([1.402 * cr, -.344 * cb - .714 * cr, 1.772 * cb], -1)
            if d & 7 == 3: t = np.frombuffer(b"".join(struct.pack("<I", self.tables[14][i]) for i in range(64)), np.uint8); y = t[y.astype(int)]
            a = np.clip(y[..., None] + u, 0, 255)
        return a

    def picture(self, n, width, height, window=None):
        """picture n in this size, as the scaler gets it; window: part of the output of this unit"""
        import numpy as np
        x, y, w, h, ow, oh = self.size(); wx, wy, ww, wh = window or (0, 0, ow, oh)
        rows = y + ((wy + (np.arange(height) + .5) * wh / height) * h / oh).astype(int); columns = x + ((wx + (np.arange(width) + .5) * ww / width) * w / ow).astype(int)
        return self.finished(n, np.minimum(rows, 719), np.minimum(columns, 1279))

    # --- statistics and flags --------------------------------------------------------------
    def tick(self):
        """done, stage: number of the picture and the last of the STAGES that it has reached"""
        if not self.running(): return
        if not self.m.part(TwoWire).sensor.regular: return self.mess()
        self.due = None; n, end = self.frame_time()
        if self.done > n: self.done, self.stage = n - 1, 2   # the sensor has started again
        for i, (what, before) in enumerate(self.STAGES):
            if (n, i) <= (self.done, self.stage) or self.m.cycles < end - before: continue
            self.done, self.stage = n, i
            if self.works(): getattr(self, "at_" + what)(n)
            if what == "end": self.since_run += 1
        if self.irq_active(0x2C): self.m.irq(0x2C)

    def mess(self):
        """measured with a sensor that sends something, but no regular pictures: the cells are written every 36 to 56 ms and reported every 104 ms, nothing else happens"""
        if not self.due: self.due = [self.m.cycles + CLOCK * ms // 1000 for ms in (36, 104)]
        if self.m.cycles >= self.due[0]: self.blocks += 1; self.due[0] += CLOCK * (36, 56, 44)[self.blocks % 3] // 1000; self.block(bytes(range(256)) * 4)
        if self.m.cycles >= self.due[1]: self.due[1] += CLOCK * 104 // 1000; self.flags |= 1 << 2
        if self.irq_active(0x2C): self.m.irq(0x2C)

    def block(self, cells):
        """measured: only a picture event or a reset brings the unit back to the start of a buffer, and only there it looks at the addresses. Without such an event it writes on and on behind
        the last cells, to whomever that belongs. "Hold" (bit 0) and "off" (bit 8) stop it, but then it goes on where it was"""
        if self.r[0x408] & 0x101 != 0x100: return
        if not self.behind: self.place = self.r[0x41C if self.second else 0x418]
        if self.place != NOWHERE: at = self.place + 1024 * self.behind; self.m.write(at & 0x7FFFFF, cells); self.m.part(Cache).unit_wrote(at, 1024)
        self.behind += 1

    def at_end(self, n):
        self.front |= 1
        if self.since_run < 2: return                        # measured: the first two pictures after RUN are not reported and do not reach the scaler
        self.flags |= 1 << 4; self.second = not self.second; self.behind = 0

    def at_cells(self, n):
        """8 x 8 cells of 4 words: brightness of all dots, of the dark ones, of the bright ones; number of the dark ones and of the bright ones. The first picture after RUN
        leaves nothing, the second one is reported, but there is no picture event, so the third one comes behind it (without a report)"""
        import numpy as np
        g = self.r.get; k = self.since_run
        if g(0x408) & 0x101 != 0x100 or not k: return
        if (g(0x410), g(0x414), g(0x408) & 0x7000) != (0x1004C, 0x10029, 0x1000): self.once("brightness cells are not set up")
        a = self.raw(n, np.arange(36, 692, 8), np.arange(36, 1248, 8)) * 255 @ np.array([.299, .587, .114]); out = bytearray(1024); f = 76 * 41 / 190; low, high = g(0x40C, 0) >> 16 & 255, g(0x40C, 0) >> 24
        for i in range(64):
            c = a[(i >> 3) * 10:(i >> 3) * 10 + 10, (i & 7) * 19:(i & 7) * 19 + 19]; dark, bright = c < low, c >= high
            struct.pack_into("<4I", out, i * 16, int(c.sum() * f), int(c[dark].sum() * f), int(c[bright].sum() * f), int(dark.sum() * f) | int(bright.sum() * f) << 16)
        self.block(out)
        if k != 2: self.flags |= 1 << 2

    def at_white(self, n):
        """sums over a window. The two ratios are not green / red and green / blue: on the camera both have the same unknown factor between 0.7 and 1.5"""
        import numpy as np
        g = self.r.get
        if not g(0x1A4, 0) >> 31 or self.since_run < 2: return
        x0, x1, y0, y1 = g(0x19C) & 0xFFFF, g(0x19C) >> 16, g(0x1A0) & 0xFFFF, g(0x1A0) >> 16; d = lambda a, b: max(1, min(8, (b - a) // 20)); a = self.raw(n, np.arange(y0, y1, d(y0, y1)), np.arange(x0, x1, d(x0, x1))) * 255
        k = ((x1 - x0 + 1) // 2) * ((y1 - y0 + 1) // 2); m = np.maximum(a, 1).reshape(-1, 3); f = k / len(m); y = m @ np.array([.299, .587, .114]); red, blue = 53 * m[:, 1] / m[:, 0], 53 * m[:, 1] / m[:, 2]
        def inside(v, o, s=lambda x: x): return (v >= s(g(o, 0) & 0xFFFF)) & (v <= s(g(o, 0) >> 16))
        near = inside(red + blue, 0x1A8) & inside(blue - red, 0x1AC, lambda x: x - 65536 * (x >> 15)) & inside(blue, 0x1B0) & inside(red, 0x1B4) & (y > (g(0x1A4) & 255)) & (y < (g(0x1A4) >> 8 & 255)); more = g(0x1BC, 0)
        e = f * (0 if not more else 1 if more >> 16 >= 0x7FFF else .15)
        self.r.update({0x354: k, 0x348: int(m[:, 0].mean() * k), 0x34C: int(m[:, 1].mean() * k), 0x350: int(m[:, 2].mean() * k), 0x344: int(red.mean() * k), 0x340: int(blue.mean() * k),
                       0x360: int(near.sum() * e), 0x35C: int(red[near].sum() * e), 0x358: int(blue[near].sum() * e)}); self.flags |= 1 << 7

    def irq_active(self, n): return self.flags & self.r.get(0x158, 0) or self.front & self.r.get(0x680, 0)


def rgb565(a):
    import numpy as np
    a = a.astype(np.uint16); return ((a[..., 0] >> 3) << 11 | (a[..., 1] >> 2) << 5 | a[..., 2] >> 3).astype("<u2").tobytes()


def compact(a):
    """4:2:0: brightness of the upper line, Cb Cr Cb Cr ..., brightness of the lower line"""
    import numpy as np
    y = np.clip(a @ np.array([.299, .587, .114]), 0, 255); h, w = y.shape; m = a.reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3)); ym = m @ np.array([.299, .587, .114])
    out = np.zeros((h // 2, 3, w), np.uint8); out[:, 0] = y[0::2]; out[:, 2] = y[1::2]; out[:, 1, 0::2] = np.clip(128 + (m[..., 2] - ym) / 1.772, 0, 255); out[:, 1, 1::2] = np.clip(128 + (m[..., 0] - ym) / 1.402, 0, 255)
    return out.tobytes()


class CameraScaler(Block):
    """camera-isp.md: scaler 1, follows the pictures of the camera. It takes the address of a buffer at the moment when it begins to fill it; an address that is written
    later is not accepted (bit 0 reads 1), and the buffer before is filled once more"""
    base, IRQ = 0xD1400000, (0x1F,)
    ADDRESS = (0x28, 0x2C), (0x78, 0x7C)
    SIZES = 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x30, 0x3C

    def __init__(self, m): super().__init__(m); self.flags = 0; self.said = set(); self.stop()
    def stop(self): self.events = []; self.now = None; self.turn = [0, 0]; self.filling = [None, None]; self.old = {}; self.picture = None

    def once(self, what):
        if what not in self.said: self.said.add(what); self.m.problem("scaler 1: " + what)

    def read(self, o): return self.flags if o == 0x84 else (self.turn[0] == 0) << 28 if o == 0xA0 else self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x84: self.flags &= ~v; return
        if o == 0:
            was = self.r.get(0, 0); self.r[0] = v & ~8 | (was & 0xF << 28 if v & 1 else 0)
            if not v & 1: self.stop()
            elif not was & 1: self.stop(); self.used = {k: self.r.get(k, 0) for k in self.SIZES}; self.plan(True)
            return
        self.r[o] = v
        for k, pair in enumerate(self.ADDRESS):
            if o not in pair: continue
            if v != NOWHERE and (v & 15 or not v & 0x7FFFFF): self.once("bad address of a buffer: %X" % v)
            self.r[o] = v & ~1 | (self.filling[k] == o)

    def plan(self, first=False):
        """the events of the next whole picture: (cycles, what)"""
        p = self.m.part(Processor); s = self.m.part(TwoWire).sensor
        if not p.running() or not s.regular or not p.size(): self.events = []; return
        n = s.picture() + 1 if first or self.now is None else max(self.now + 1, s.picture()); start = s.since + n * s.period(); every = self.r.get(0x4C, 0) & 0x1FFF; h = p.size()[5]; cut = p.size()[3] / h
        self.now = n; strips = [(start + int((min((i + 1) * every, h) * cut + 4) * s.line()), i) for i in range(-(-h // every))] if self.r.get(0x4C, 0) & 0x4000 and every else []
        self.events = sorted([(start, "begin"), (start + 725 * s.line(), "end"), *strips], key=lambda e: (e[0], str(e[1])))

    def next(self):
        if not self.r.get(0, 0) & 1: return None
        if not self.events: self.plan(self.now is None)
        return self.events[0][0] if self.events else None

    def take(self, k):
        """begins to fill the next buffer of this output"""
        o = self.ADDRESS[k][self.turn[k]]; v = self.r.get(o, NOWHERE)
        if not v & 1: self.old[o] = v
        self.filling[k] = o; return self.old.get(o, NOWHERE)

    def full(self, k): self.flags |= 1 << (5, 18)[k] + self.turn[k]; self.turn[k] ^= 1; self.filling[k] = None

    def tick(self):
        if not self.r.get(0, 0) & 1: return
        while self.next() is not None and self.m.cycles >= self.events[0][0]:
            _, what = self.events.pop(0); p = self.m.part(Processor)
            if not p.running() or not self.m.part(TwoWire).sensor.regular: self.events = []; self.now = None; return
            if not (p.works() and p.r.get(0x228, 0) & 0x80 and self.m.parts[0xD0500000].r.get(0x240, 0) >> 24 & 1): continue
            if what == "begin":
                if p.since_run < 2: continue
                if self.r[0] >> 28: self.used = {k: self.r.get(k, 0) for k in self.SIZES}; self.r[0] &= 0x0FFFFFFF; self.flags |= 1 << 15
                self.to = [self.take(0), self.take(1) if self.r.get(0x4C, 0) & 0x4000 else NOWHERE]
            elif self.filling[0] is None: continue
            elif what == "end":
                if self.first(p, self.now, self.to[0]): self.full(0); self.flags |= 1 << 17
            else:
                self.second(p, self.now, what, self.to[1]); self.full(1)
                if any(e[1] not in ("begin", "end") for e in self.events): self.to[1] = self.take(1)
        if self.irq_active(0x1F): self.m.irq(0x1F)

    def step(self, size, source, first, average, o):
        """the part of the source that a step register describes"""
        v = self.used[o]; used = size * v / 65536 if not average else size * 65536 / max(v, 1)
        if first + used > source + 2 or used < 1: self.once("step +%02X does not fit: %.1f of %d" % (o, used, source)); return source
        return used

    def first(self, p, n, at):
        g = self.r.get; u = self.used; w, h = (u[8] & 0x1FFF) + 1, (u[0x0C] & 0x1FFF) + 1; _, _, _, _, ow, oh = p.size(); skip = u[8] >> 16
        if (g(0) & 0x000F1770, g(0x38), u[0x20], u[0x24], u[0x30]) != (0x1400, 0x8060, ow - 1, oh - 1, h) or g(0xC8, 0) & 0x133F3 != 0x2181 & 0x133F3: self.once("is not set up (control %X)" % g(0)); return False
        if at != NOWHERE:
            x, y = u[0x18] >> 16, u[0x1C] >> 16; a = rgb565(p.picture(n, w, h, (x, y, self.step(w, ow, x, u[0x3C] >> 16 & 1, 0x10), self.step(h, oh, y, u[0x3C] >> 17 & 1, 0x14)))); at &= 0x7FFFFF
            if not skip: self.m.write(at, a)
            else:
                for i in range(h): self.m.write(at + i * (w + skip) * 2, a[i * w * 2:i * w * 2 + w * 2])
            self.m.part(Cache).unit_wrote(at, (w + skip) * h * 2 - skip * 2)
        return True

    def second(self, p, n, strip, at):
        every = self.r.get(0x4C) & 0x1FFF; _, _, _, _, ow, oh = p.size()
        if at == NOWHERE: return
        if self.picture is None or self.picture[0] != n: self.picture = n, compact(p.picture(n, ow, oh))
        line = ow * 3 // 2; d = self.picture[1][strip * every * line:(strip + 1) * every * line]; self.m.write(at & 0x7FFFFF, d); self.m.part(Cache).unit_wrote(at, len(d))

    def irq_active(self, n): return self.flags & self.r.get(0x80, 0)


CAMERA = [TwoWire, Receiver, Processor, CameraScaler]
