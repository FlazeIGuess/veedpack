"""The parts of the camera for machine.py, modelled from docs/hardware/. Times that nobody has measured are marked as guess."""
import array, random, struct
from unicorn.arm_const import UC_ARM_REG_CPSR
from unicorn import UC_HOOK_MEM_READ, UC_PROT_NONE, UC_PROT_READ

RAM_SIZE, FLASH_SIZE = 8 << 20, 8 << 20
CLOCK = 144_000_000


class Block:
    """64 KB of registers that only remember what was written. Real parts are subclasses with read_/write_ methods or their own read and write."""
    base = 0

    def __init__(self, m):
        self.m, self.r = m, {}

    def read(self, o): return self.r.get(o, 0)
    def write(self, o, v): self.r[o] = v
    def tick(self): pass                        # called when time has passed
    def next(self): return None                 # time in cycles when something will happen here, None = nothing


class Timers(Block):
    """hardware/system.md: eight timers of 0x20 bytes; the counter runs up to 0x10000 and starts again at the reload value"""
    base = 0xC0020000
    IRQ = [0x39, 0x31, 0x2A, 0x29, 0x32, 0x1C, 0x18, 0x17]

    def __init__(self, m):
        super().__init__(m); self.t = [None] * 8            # (cycles at the last start, start value, cycles per step)

    def step(self, n):
        return {0: 2, 1: 256, 2: CLOCK / 32768, 3: CLOCK / 8192, 4: CLOCK / 4096}.get(self.r.get(n * 32, 0) & 15, 256)

    def write(self, o, v):
        n, k = divmod(o, 32)
        if n < 8 and k == 0:
            flag = self.r.get(o, 0) & 0x8000 & ~v
            was, self.r[o] = self.r.get(o, 0), v & 0x7FFF | flag
            if v & 0x2000 and not was & 0x2000: self.t[n] = (self.m.cycles, self.r.get(o + 16, self.r.get(o + 8, 0)) & 0xFFFF)
            if not v & 0x2000: self.t[n] = None
        else: self.r[o] = v

    def read(self, o):
        n, k = divmod(o, 32)
        if n < 8 and k == 16 and self.t[n]:
            at, start = self.t[n]; return start + int((self.m.cycles - at) / self.step(n)) & 0xFFFF
        return super().read(o)

    def next(self):
        l = [at + (0x10000 - start) * self.step(n) for n, x in enumerate(self.t) if x and self.r.get(n * 32, 0) & 0x4000 for at, start in [x]]       # the others tell nobody
        return min(l) if l else None

    def tick(self):
        for n in range(8):
            while self.t[n]:
                at, start = self.t[n]; end = at + (0x10000 - start) * self.step(n)
                if self.m.cycles < end: break
                again = self.r.get(n * 32 + 8, 0) & 0xFFFF; turn = (0x10000 - again) * self.step(n)
                if not self.r[n * 32] & 0x4000: end += (self.m.cycles - end) // turn * turn             # many at once, nobody counts them
                self.t[n] = (end, again)
                self.r[n * 32] |= 0x8000
                if self.r[n * 32] & 0x4000: self.m.irq(self.IRQ[n])


class Interrupts(Block):
    """hardware/system.md: number of the waiting source, masks"""
    base, IRQ, PULSE = 0xD0100000, (0x26,), CLOCK // 60

    def __init__(self, m):
        super().__init__(m); self.waiting = set(); self.r = {0x30: 0xFFFFFFFF, 0x54: 0xFFFFFFFF, 0x38: 1}; self.pulse = self.PULSE

    def next(self): return self.pulse if self.r.get(0x20, 0) & 1 else None

    def tick(self):                                 # pulses of the panel (TE) at external interrupt 0
        while self.m.cycles >= self.pulse:
            self.pulse += self.PULSE
            if not self.m.panel.on: continue
            self.r[0x20] = self.r.get(0x20, 0) | 0x40
            if self.r[0x20] & 1: self.m.irq(0x26)

    def irq_active(self, n): return self.r.get(0x20, 0) >> 6 & self.r.get(0x20, 0) & 1

    def write(self, o, v):
        if o == 0x20: v = v & ~0x1C0 | self.r.get(o, 0) & 0x1C0 & ~v
        super().write(o, v)

    def masked(self, n): return self.r[0x54] >> (0x20 - n) & 1 if n <= 0x20 else self.r[0x30] >> (0x40 - n) & 1

    def first(self):
        if self.r[0x38] & 1: return 0
        return next((n for n in sorted(self.waiting) if not self.masked(n) and self.m.irq_still(n)), 0)

    def read(self, o):
        if o == 0x28: return self.first()
        if o == 0x2C: return 0
        return super().read(o)


class Pins(Block):
    """hardware/system.md: 32 bytes per port; +0 level of the pins, +4 output"""
    base = 0xC0000000

    def __init__(self, m):
        super().__init__(m); self.level = [0] * 8; self.r[0x6C] = 8               # bit 3: the clock pin of the flash chip, as the boot ROM leaves it after it has found a program

    def read(self, o):
        p, k = divmod(o, 32)
        if p < 8 and k == 0:
            out = self.r.get(p * 32 + 8, 0); return self.level[p] & ~out | self.r.get(p * 32 + 4, 0) & out
        return super().read(o)

    def output(self, pin): return self.r.get((pin >> 4) * 32 + 4, 0) >> (pin & 15) & self.r.get((pin >> 4) * 32 + 8, 0) >> (pin & 15) & 1

    def write(self, o, v):
        before = self.output(0x13); super().write(o, v)
        if o in (0x6C, 0x108): self.m.part(Flash).connected()
        if o >> 5 < 2 and not before and self.output(0x13) and not self.output(0x12): self.m.panel.byte(self.output(0x11), self.r.get(4, 0) & self.r.get(8, 0) & 255, "pins")


class Panel:
    """hardware/display.md: the screen with its own picture memory, 240 columns x 320 rows, mounted sideways"""
    def __init__(self, m): self.m, self.memory, self.at, self.on, self.awake, self.command, self.log, self.half, self.frames = m, bytearray(153600), 0, False, None, None, [], None, 0

    def byte(self, data, b, way):
        if (way == "pins") == bool(self.m.part(Display).r.get(0x2C0, 0) & 0xF0): return              # the other side owns the bus
        if not data:
            self.command = b; self.log.append([b, bytearray(), self.m.ms]); self.half = None
            if b == 0x11: self.awake = self.m.ms + 120
            if b == 0x10: self.awake = None
            if b == 0x29: self.on = self.awake is not None and self.m.ms >= self.awake or self.m.problem("picture on before the panel is awake")
            if b == 0x28: self.on = False
            if b == 0x2C: self.at = 0
        elif self.command == 0x2C: self.pixels(bytes([b]))
        else: self.log[-1][1].append(b)

    def pixels(self, d):                            # high byte first, like on the bus
        if self.command != 0x2C: return self.m.problem("pixels, but the panel expects no picture")
        for i in range(0, len(d), 153600 - self.at):
            n = min(len(d) - i, 153600 - self.at); self.memory[self.at:self.at + n] = d[i:i + n]; self.at = (self.at + n) % 153600


class Display(Block):
    """hardware/display.md: sends a picture from RAM to the panel; about 6 ms (guess)"""
    base, IRQ, TIME = 0xD0500000, (0x3B,), CLOCK * 64 // 10000

    def __init__(self, m): super().__init__(m); self.end = None; self.r = {0x2D0: 0x01240000, 0x2E0: 0x06900000, 0x3C8: 1}
    def source(self): return self.m.read(self.r.get(0x1E0, 0) & 0x7FFFFF, 153600)

    def write(self, o, v):
        if o == 0x18C: self.r[o] = self.r.get(o, 0) & ~v; return
        if o == 0x1E0 and self.end: self.m.problem("picture address changed during a transfer")
        self.r[o] = v
        if o != 0x2C0 or not v & 1: return
        kind = v >> 4 & 15
        if kind in (8, 10): self.r[o] &= ~1; self.m.panel.byte(kind == 10, self.r.get(0x2EC, 0) & 255, "block"); return
        if self.end: return self.m.problem("picture started while another one is being sent")
        if kind != 13 or not v & 0x2000 or self.r.get(0x1FC) != 0x01000080 or (self.r.get(0x2D4), self.r.get(0x2C4)) != (0x13F, 0xEF): return self.m.problem("display block is not set up")
        self.end = self.m.cycles + self.TIME; self.before = self.source()

    def next(self): return self.end

    def tick(self):
        if self.end and self.m.cycles >= self.end:
            self.end = None; d = bytearray(self.source())
            if d != self.before: self.m.torn += 1
            d[0::2], d[1::2] = d[1::2], d[0::2]; self.m.panel.pixels(d); self.m.panel.frames += 1
            self.r[0x2C0] &= ~1; self.r[0x18C] = self.r.get(0x18C, 0) | 1 << 19
            if self.r.get(0x188, 0) >> 19 & 1: self.m.irq(0x3B)

    def irq_active(self, n): return self.r.get(0x188, 0) & self.r.get(0x18C, 0) & 1 << 19


class Rotator(Block):
    """hardware/display.md: turns a picture by a quarter; about 3 ms (guess)"""
    base, IRQ, TIME = 0xC0240000, (0x40,), CLOCK * 3 // 1000

    def __init__(self, m): super().__init__(m); self.end = None; self.flag = 0
    def read(self, o): return {0x14: int(self.end is not None), 0x18: 0x600E, 0x24: 0, 0x28: 3}.get(o, self.r.get(o, 0))
    def next(self): return self.end

    def write(self, o, v):
        if o == 0x18: self.flag &= ~v; return
        if o == 0x24: self.end = None; return
        if o != 0x14: self.r[o] = v; return
        if not v & 1: return
        if self.end: return self.m.problem("rotator started while it is working")
        if self.r.get(0x10) != 0x12A00 or (self.r.get(8), self.r.get(12)) != (320, 240) or self.r.get(0) != self.r.get(0x20): return self.m.problem("rotator is not set up")
        self.end = self.m.cycles + self.TIME

    def tick(self):
        if not self.end or self.m.cycles < self.end: return
        self.end = None; self.flag = 1; a = array.array("H", self.m.read(self.r[0] & 0x7FFFFF, 153600)); out = array.array("H", bytes(153600))
        for x in range(320): out[x * 240:x * 240 + 240] = a[x::320][::-1]
        self.m.write(self.r[4] & 0x7FFFFF, out.tobytes())
        if self.r.get(0x1C, 0) & 1: self.m.irq(0x40)

    def irq_active(self, n): return self.flag & self.r.get(0x1C, 0) & 1


class Flash(Block):
    """hardware/flash.md: controller C0010000 and the chip behind it. While a command is sent or the chip is busy the window at 0x30000000 cannot be read."""
    base = 0xC0010000
    TIMES = {0x20: 50, 0xD8: 300, 0x60: 20000, 0x02: 0.7}               # ms, guess
    protected = 0                                                       # tests: status bits 6:2, parts of the chip refuse to be changed

    def __init__(self, m):
        super().__init__(m); self.window = (1, 3, 0x4000, 1); self.r = {0: 1, 4: 3, 8: 0x4000, 0x20: 32, 0x24: 0x700, 0x2C: 1}
        self.busy = 0; self.allowed = False; self.words = []; self.latched = self.receiving = False; self.sent = 0; self.open = True; self.count = {}; self.held = False       # held: somebody holds a pin

    def chip_busy(self): return self.m.cycles < self.busy
    def next(self): return min([t for t in (self.busy, self.sent) if t > self.m.cycles], default=None)
    def sending(self): return self.m.cycles < self.sent

    def connected(self):
        """changes the pins, too: hardware/flash.md, clock and pins"""
        self._set_window()

    def wired(self): p = self.m.part(Pins).r; return bool(self.r[0x2C] & 1 and p.get(0x6C, 0) & 8 and not p.get(0x108, 0) & 1 << 30) and not self.held
    def answers(self): return self.wired() and not self.m.flash_asleep

    def _set_window(self):
        r = self.r; open_ = self.answers() and not r[0] & 0x500 and not self.chip_busy() and (r[4] & 0x3FF, r[8] >> 12 & 7, r.get(0x1C, 0), r[0x20], r[0x2C]) == (3, 4, 0, 32, 1)
        if open_ != self.open:
            self.open = open_
            for a in (0x30000000, 0xB0000000): self.m.u.mem_protect(a, FLASH_SIZE, UC_PROT_READ if open_ else UC_PROT_NONE)

    def tick(self): self._set_window() if not self.open else None

    def read(self, o):
        if o == 0: return self.r[0] & ~0x6001 | (0 if self.sending() else 0x2001) | (0x4000 if self.receiving and not self.words else 0)       # 0x2001 when nothing is going on: measured
        if o == 0x18:
            if not self.latched or not self.words: self.m.problem("flash: no received word there"); return 0
            self.latched = False; return self.words.pop(0)
        return self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x18: self.latched = True; return
        if self.sending(): self.m.problem("flash: register %02X changed while data are being sent" % o)
        self.r[o] = v & 0x7FFF if o == 0 else v
        if o == 4: self.start(v)
        self._set_window()

    def start(self, v):
        r, m, f = self.r, self.m, self.m.flash; c, para, ctrl = v & 255, r[8], r[0]; self.words = []; self.receiving = False
        if not ctrl & 0x500: return                                             # window mode
        at = None if v & 0x200 or para & 0x1000 else (r.get(0xC, 0) & 0xFFFF | r.get(0x10, 0) << 16) & 0xFFFFFF
        send = r.get(0x1C, 0) if ctrl & 0x400 else 0; get = r.get(0x20, 0)
        if at is not None and not para & 0x4000: m.problem("flash: command %02X would send a mode byte" % c)
        if ctrl >> 2 & 0x3F: m.problem("flash: more than one line")
        data = m.read(r.get(0x30, 0) & 0x7FFFFF, send) if send else b""; self.receiving = bool(get)
        if send: self.sent = m.cycles + send * 8 * CLOCK // 24_000_000
        if self.chip_busy() and c != 5: return m.problem("flash: command %02X while the chip is busy" % c)
        self.count[c] = self.count.get(c, 0) + 1; answer = b""
        if c == 0xAB and self.wired(): m.flash_asleep = False
        if not self.answers(): answer = b"\xFF" * 4                              # nobody listens
        elif c == 0xAB: pass
        elif c == 0xB9: m.flash_asleep = True
        elif c == 6: self.allowed = True
        elif c == 4: self.allowed = False
        elif c == 5: answer = bytes([int(self.chip_busy()) | (2 if self.allowed else 0) | self.protected]) * 4
        elif c == 0x9F: answer = bytes.fromhex("85601785")
        elif c == 3: answer = bytes(f[at:at + get])
        elif c in self.TIMES:
            if not self.allowed: return m.problem("flash: command %02X without permission to write" % c)
            self.allowed = False; self.busy = max(m.cycles, self.sent) + int(self.TIMES[c] * CLOCK / 1000)
            if c == 2:
                if not send or send > 256 or r.get(0x30, 0) & 3: m.problem("flash: bad page write")
                for i, b in enumerate(data): j = at & ~255 | at + i & 255; f[j] &= b
            else:
                n = {0x20: 0x1000, 0xD8: 0x10000, 0x60: FLASH_SIZE}[c]; at = (at or 0) & ~(n - 1); f[at:at + n] = b"\xFF" * n
        else: m.problem("flash: unknown command %02X" % c)
        if get and answer: answer = (answer * 8)[:get + 3 & ~3] if len(answer) < get else answer; self.words = list(struct.unpack("<%dI" % (len(answer) // 4), answer[:len(answer) & ~3]))


class System(Block):
    """hardware/system.md: watchdog, POWER key, supply. Feeding the watchdog outside of an interrupt is what the idle thread does, so the model
    jumps to the next event then. With masked interrupts it may be a loop that has work to do, for example copying a program: only after WORK
    times in a row it counts as waiting.
    The watchdog is off until the program or the list in the boot header (Machine.boot) switches it on"""
    base = 0xD0000000
    TIMES = {2: 0.2, 3: 0.4, 5: 1.0}                # seconds; not measured yet
    WORK = 20000

    def __init__(self, m):
        super().__init__(m); self.keys = [0, 0]; self.end = None; self.feeds = self.masked = 0
        self.r = {0x08: 0x8110, 0x0C: 0x3000, 0x10: 0x7FFF, 0x14: 0xEFFF, 0x1C: 0x8008, 0x20: 0xD00, 0x28: 5, 0x3C: 2, 0x50: 0, 0x5C: 0x0C1D, 0x64: 0x4D, 0x74: 0, 0xAC: 0x104, 0xE0: 0x193E}

    def read(self, o):
        if o == 0x68: return int("POWER" in self.m.keys) | self.m.usb << 2 | 0x20
        return self.r.get(o, 0)

    def write(self, o, v):
        if o in (0x88, 0x8C): self.keys[(o - 0x88) // 4] = v; return
        if o == 0x28:
            ok = self.keys == [0xA12B, 0x2495]; self.keys = [0, 0]
            if not ok: return self.m.problem("watchdog control written without the two keys")
        if o == 0x2C:
            if v != 0xA005: return self.m.problem("wrong value for feeding the watchdog")
            self.feeds += 1
            cpsr = self.m.u.reg_read(UC_ARM_REG_CPSR); self.masked = self.masked + 1 if cpsr & 0x80 else 0
            if cpsr & 31 != 0x12 and (not self.masked or self.masked > self.WORK): self.m.nothing_to_do()
        self.r[o] = v
        if o == 0x18 and v & 0x60 and 0xC00B0000 in self.m.parts: self.m.parts[0xC00B0000].reset()
        if o in (0x28, 0x2C): self.end = self.m.cycles + int(self.TIMES.get(self.r[0x28] & 7, 1.0) * CLOCK) if self.r[0x28] & 0x8000 else None
        if o == 0x64: self.tick()

    def next(self): return self.end

    def tick(self):
        if not self.r[0x64] & 1 and "POWER" not in self.m.keys and not self.m.usb: self.m.finish("off")
        elif self.end and self.m.cycles >= self.end: self.m.finish("watchdog")


class AlwaysOn(Block):
    """hardware/power.md: the small circuit that lives from the battery; self.r = the unit in front of it, m.battery_part = its registers, they survive everything"""
    base, IRQ, SLOW = 0xC0050000, (0x23,), {0, 0x40, 0x50, 0x60, 0x62, 0x63, 0x64, 0x65, 0x66, 0x68, *range(0x10, 0x16)}

    def __init__(self, m):
        super().__init__(m); self.ready = 0; self.slow = 0; self.r = {0: 1}; self.a = m.battery_part
        for k, v in {2: 0xA5, 4: 0x12, 5: 0x34, 6: 0x56}.items(): self.a.setdefault(k, v)

    def counter(self): return self.m.battery_time + self.m.cycles * 32768 // CLOCK
    def next(self): return self.ready if self.ready > self.m.cycles else None

    def read(self, o):
        if o == 0x10: return int(self.m.cycles >= self.ready)
        return self.r.get(o, 0)

    def write(self, o, v):
        if o != 0x0C: self.r[o] = v; return
        if not v & 3: return
        if self.m.cycles < self.ready: return self.m.problem("always-on part: next access before the last one was ready")
        n = self.r.get(4, 0) & 255; self.ready = self.m.cycles + CLOCK // 20000                                             # 50 us, guess
        if v & 2: self.r[0x14] = self.counter() >> (n - 0x30) * 8 & 255 if 0x30 <= n <= 0x35 else 0x10 * (self.m.cycles < self.slow) | self.a.get(0, 0) & ~0x10 if n == 0 else self.a.get(n, 0); return
        if n in self.SLOW:
            if self.m.cycles < self.slow: self.m.problem("always-on part: register %02X written while the write before is still being carried over" % n)
            self.slow = self.m.cycles + CLOCK // 5000
        d = self.r.get(8, 0) & 255; self.a[n] = d
        if 0x10 <= n <= 0x15: c = self.counter(); s = (n - 0x10) * 8; self.m.battery_time += (c & ~(255 << s) | d << s) - c

    def tick(self):
        goal = sum(self.a.get(0x20 + i, 0) << i * 8 for i in range(1, 6))
        if self.a.get(0x50, 0) & 2 and self.counter() >> 15 == goal >> 15 and not self.a.get(0x40, 0) & 2: self.a[0x40] = self.a.get(0x40, 0) | 2; self.m.irq(0x23)

    def irq_active(self, n): return self.a.get(0x40, 0) & self.a.get(0x50, 0)


class Converter(Block):
    """hardware/power.md: five keys and the battery on one line"""
    base, IRQ = 0xC00D0000, (0x3D,)
    KEYS = {"PROJECTOR": 0.543, "RIGHT": 0.816, "LEFT": 1.206, "OK": 2.095, "SHUTTER": 8.131}

    def __init__(self, m): super().__init__(m); self.end = None; self.flags = 0; self.random = random.Random(0x1234); self.side = self.random.randrange(2)

    def level(self):
        c = sum(self.KEYS[k] for k in self.m.keys if k in self.KEYS)
        return max(1, min(4095, round((self.m.battery + 4095 * c) / (1 + c) + self.random.gauss(0, 6))))

    def read(self, o): return self.r.get(4, 0) & 0x4007 | self.flags if o == 4 else self.r.get(o, 0)
    def next(self): return self.end

    def write(self, o, v):
        if o == 0x44 and v & ~self.r.get(o, 0) & 0x100: self.side = self.random.randrange(2)                                     # sound.md: the channel of the microphone
        self.r[o] = v
        if o != 4: return
        self.flags &= ~(v & 0x8030)
        if v & 0x40:
            if self.r.get(0, 0) & 0x8700 != 0x8400 or not self.r.get(0x18, 0) >> (v & 7) & 1: return self.m.problem("converter is not set up")
            self.flags &= ~0x80; self.end = self.m.cycles + CLOCK // 25000                                                # 40 us, guess

    def tick(self):
        if self.end and self.m.cycles >= self.end:
            self.end = None; self.flags |= 0x8080; self.r[8] = (self.level() if self.r[4] & 7 == 0 else 100) << 4
            if self.r[4] & 0x4000: self.m.irq(0x3D)

    def irq_active(self, n): return self.flags & 0x8000 and self.r.get(4, 0) & 0x4000


class Cache(Block):
    """hardware/system.md: only checks. A range that a unit has written has to be forgotten before the processor reads it: afterwards, or before the unit starts if the processor does not look
    into the range until the unit has finished"""
    base, early = 0xFF000000, True      # early = False: forgetting before the unit has finished never counts

    def __init__(self, m): super().__init__(m); self.stale = {}; self.fresh = {}         # range: the hook that watches it. stale: written by a unit, fresh: forgotten and not read since then
    def on(self): return self.r.get(0, 0) & 1
    def watch(self, ranges, a, e, f): ranges[a, e] = self.m.u.hook_add(UC_HOOK_MEM_READ, f, None, a, e - 1)

    def drop(self, ranges, wanted):
        for (b, e), h in list(ranges.items()):
            if wanted(b, e): self.m.u.hook_del(h); del ranges[b, e]

    def write(self, o, v):
        self.r[o] = v
        if o == 0x20 and v & 3 == 1: self.forget(v & 0x3FFFFFF0, self.r.get(0x1C, 0))
        if o == 0x18 and v & 3 == 1: self.forget(0, RAM_SIZE)

    def forget(self, a, n):
        if n & 15: self.m.problem("cache: length is no multiple of 16")
        a &= 0x7FFFFF; self.drop(self.stale, lambda b, e: a <= b and e <= a + n)
        if not n or not self.early or (a, a + n) in self.fresh: return
        if len(self.fresh) > 7: first = next(iter(self.fresh)); self.drop(self.fresh, lambda *r: r == first)
        self.watch(self.fresh, a, a + n, self._looked)

    def unit_wrote(self, a, n):
        a &= 0x7FFFFF
        if self.on() and n and (a, a + n) not in self.stale and not any(b <= a and a + n <= e for b, e in self.fresh): self.watch(self.stale, a, a + n, self._read)

    def _looked(self, u, kind, a, size, v, _): self.drop(self.fresh, lambda b, e: b <= a < e)
    def _read(self, u, kind, a, size, v, _):
        self.m.problem("reads %X, which a unit has written, without forgetting the cache" % a); self.drop(self.stale, lambda b, e: b <= a < e)


class Job:
    """a piece that a DMA channel moves"""
    def __init__(self, v, src, dst, count, size, end): self.v, self.src, self.dst, self.count, self.size, self.end = v, src, dst, count, size, end; self.left = count


class Dma(Block):
    """hardware/system.md, card.md, sound.md: four channels. Units offer dma_time(bytes, writing) = cycles or None (no request), dma_take(bytes) and dma_give(data). Units with an endless
    stream (parts_sound.py) have their request number in .stream, fetch the values themselves and call piece_done(). A piece that is written during another one waits and follows without a gap"""
    base, IRQ = 0xD0300000, (0x38,)

    def __init__(self, m): super().__init__(m); self.jobs = {}; self.waiting = {}; self.flags = 0

    def read(self, o):
        n, k = divmod(o, 64)
        if o == 0x1FC: return self.flags | sum(256 << n for n in self.jobs)
        if n < 4 and k == 0: return self.r.get(o, 0) & ~0x202 | 2 * (n in self.jobs)
        if n in self.jobs and k in (4, 8, 12):
            j = self.jobs[n]; self.end_of(n); j = self.jobs.get(n, j); return {4: j.src, 8: j.dst if j.v & 0x400 else j.dst + (j.count - j.left) * j.size, 12: j.left}[k]
        return self.r.get(o, 0)

    def write(self, o, v):
        if o == 0x1FC: self.flags &= ~v; return
        self.r[o] = v; n, k = divmod(o, 64)
        if n > 3: return
        if k == 12 and self.r.get(n * 64, 0) & 1 and v:
            if n not in self.jobs: self.begin(n)            # the stream had stopped, the count starts it again
            elif n in self.waiting: self.m.problem("DMA: a second piece written ahead, the first one has not been taken over yet")
            else: self.waiting[n] = self.r.get(n * 64 + 4, 0), self.r.get(n * 64 + 8, 0), v & 0xFFFFFF
        if k: return
        if v & 0x200:
            j = self.jobs.pop(n, None); self.waiting.pop(n, None)
            if j and not j.v & 0xC00 and j.v >> 16 & 3 and self.m.cycles < j.end: self.m.problem("DMA: a copy with several units at once was broken off, after that the other channels of the real chip stand still")
            return
        if not v & 1: return
        if self.flags >> n & 1: self.m.problem("DMA: channel started with its old flag")
        self.begin(n)

    def begin(self, n):
        o = n * 64; v = self.r[o]; src, dst, count = (self.r.get(o + k, 0) for k in (4, 8, 12)); count &= 0xFFFFFF; size = 1 << (v >> 12 & 3)
        if src % size or dst % size or count % (1, 4, 8, 1)[v >> 16 & 3] or not count or not v & 0x100: return self.m.problem("DMA: bad address, count or control %X" % v)
        if self.r.get(o + 16, 0): return self.m.problem("DMA: copying rectangles is not modelled")
        self.jobs[n] = Job(v, src, dst, count, size, None if v & 0xC00 else self.m.cycles + (count * size * 57 if src >> 28 in (3, 11) else count * size // 2) + 200)          # 57: out of the window of the flash chip, 256 KB in 103 ms (measured)

    def device(self, a): return self.m.parts[a & 0xFFFF0000]
    def unit(self, j): return self.device(j.dst if j.v & 0x400 else j.src) if j.v & 0xC00 else None

    def request(self, n): return self.r.get(0x1F4, 0x76543210) >> 4 * n & 15 | (self.r.get(0x1F8, 1) >> 8 + n & 1) << 4

    def serves(self, request):
        """channel that works for this stream or None"""
        for n, j in self.jobs.items():
            if getattr(self.unit(j), "stream", None) == request == self.request(n): return n

    def end_of(self, n):
        j = self.jobs[n]; unit = self.unit(j)
        if hasattr(unit, "stream"): return unit.end_of(j) if self.request(n) == unit.stream else None
        if j.end is None: j.end = unit.dma_time(j.count * j.size, bool(j.v & 0x400))
        return j.end

    def next(self): return min([e for e in map(self.end_of, list(self.jobs)) if e is not None], default=None)

    def piece_done(self, n):
        j = self.jobs.pop(n); o = n * 64; self.r[o + 8] = j.dst if j.v & 0x40 else j.dst + j.count * j.size; self.r[o + 12] = 0; self.flags |= 1 << n
        if j.v & 8: self.m.irq(0x38)
        if n in self.waiting: self.r[o + 4], self.r[o + 8], self.r[o + 12] = self.waiting.pop(n); self.begin(n)

    def tick(self):
        for n in list(self.jobs):
            j = self.jobs.get(n)
            if j is None or hasattr(self.unit(j), "stream"): continue
            end = self.end_of(n)
            if end is None or self.m.cycles < end: continue
            total = j.count * j.size
            data = self.device(j.src).dma_take(total) if j.v & 0x800 else self.m.read(j.src, j.size) * j.count if j.v & 0x80 else self.m.read(j.src, total)
            if j.v & 0x400: self.device(j.dst).dma_give(data)
            else: self.m.write(j.dst & 0x7FFFFF, data); self.m.part(Cache).unit_wrote(j.dst, total)
            self.piece_done(n)

    def irq_active(self, n): return self.flags & 0xFF


class Card:
    """A memory card. image: bytearray of the content; m.card = Card(...) puts it in, m.card = None pulls it out"""
    def __init__(self, image, new=True, fast=True):
        self.image, self.new, self.fast = image, new, fast; self.reset(); self.busy = 0; self.log = []; self.reads = self.writes = 0
        self.bad_blocks, self.fail_next, self.busy_ms = set(), 0, 2.0                       # blocks that always give a checksum error; number of transfers that fail once; time after writing

    busy_now = False
    def reset(self): self.state, self.app, self.tries, self.selected, self.high, self.stage = "idle", False, 0, False, False, "idle"
    def blocks(self): return len(self.image) // 512

    ALLOWED = {0: "", 8: "idle", 55: "idle standby transfer", 41: "idle", 2: "ready", 3: "named standby", 7: "standby transfer", 9: "standby", 13: "standby transfer reading writing", 12: "reading writing",
               6: "transfer", 16: "transfer", 51: "transfer", 17: "transfer", 18: "transfer", 24: "transfer", 25: "transfer"}

    def command(self, c, arg):
        """returns (words of the answer or None, data to the PC or None). Like a real card it answers only commands that are allowed in its state, and only with its own address"""
        mine = arg >> 16 == 7; own = c not in (7, 9, 13, 55) or mine or c == 55 and self.stage == "idle" or c == 13 and self.app
        if c and (self.stage not in self.ALLOWED[c].split() or c in (41, 51) and not self.app or not own and c != 7 or self.busy_now and c not in (12, 13)): self.app = False; return None, None
        answer, data = self.answer(c, arg)
        if c == 41 and answer[0] >> 31: self.stage = "ready"
        self.stage = {0: "idle", 2: "named", 3: "standby", 7: "transfer" if mine else "standby", 18: "reading", 25: "writing", 12: "transfer"}.get(c, self.stage)
        if c == 13 and data is None: answer = [{"standby": 3, "transfer": 7 if self.busy_now else 4, "reading": 5, "writing": 6}[self.stage] << 9 | (not self.busy_now) << 8]
        return answer, data

    def answer(self, c, arg):
        app, self.app = self.app, False; r1 = [0x900 if self.selected else 0x500]
        if c == 0: self.reset(); return [], None
        if c == 8: return ([arg & 0xFFF], None) if self.new else (None, None)
        if c == 55: self.app = True; return [0x120], None
        if app and c == 41: self.tries += 1; ready = self.tries > 4; return [(0x80FF8000 | (0x40000000 if self.new and arg >> 30 & 1 else 0)) if ready else 0xFF8000], None
        if c == 2: return [0x03534453, 0x43313647, 0x80123456, 0x78019A01], None
        if c == 3: return [0x00070500], None
        if c == 7:
            self.selected = arg >> 16 == 7; return ([0x700], None) if self.selected else ([], None)
        if c == 9:
            if self.new: n = self.blocks() // 1024 - 1; return [0x400E005A if self.high else 0x400E0032, 0x5B590000 | n >> 16, (n & 0xFFFF) << 16 | 0x7F80, 0x0A4000DB], None
            n = self.blocks() // 256 - 1; return [0x002E0032, 0x5B590000 | n >> 2, (n & 3) << 30 | 0x3FFFDF80 & ~(7 << 15) | 6 << 15, 0x0A4000DB], None
        if app and c == 51: return [0x920], bytes.fromhex("0235800301000000" if self.fast else "0135800000000000")
        if app and c == 13: return [0x920], bytes.fromhex("0000000004000000040090010 0AA1F00".replace(" ", "")).ljust(64, b"\0")
        if c == 6 and not app: self.high |= bool(arg >> 31); return [0x900], bytes(13) + b"\3" + bytes(50)
        return r1, None


class CardPort(Block):
    """hardware/card.md: the controller of the memory card, one data line. The checksum of a block comes after its last word, and after a stop only one old word is left"""
    base, late = 0xC0260000, 0

    def __init__(self, m):
        super().__init__(m); self.status = 0x1100; self.answer = []; self.queue = bytearray(); self.job = None; self.end = None; self.stop = 0; self.sent = bytearray(); self.bit = 2 * 180
        self.silent = False                         # what happens without a card is not known: False = an error bit comes, True = nothing comes and bit 0 stays 1

    def clocks(self, n): return self.m.cycles + int(n * self.bit)
    def next(self): return min([t for t in (self.end and self.end[0], self.stop if self.stop > self.m.cycles else None) if t], default=None)

    def read(self, o):
        if o == 0x14: return self.status & ~0x82 | (0x80 if self.queue and self.word_ready() else 0) | (2 if self.busy_seen else 0)
        if o == 8: return self.r.get(8, 0) & ~0xC0 | (0x40 if self.m.cycles < self.stop else 0)
        if o == 0x10:
            if not self.answer: return 0
            v = self.answer.pop(0)
            if not self.answer: self.status &= ~0x40
            return v
        if o == 4:
            if not self.queue: return 0
            d = bytes(self.queue[:4]); del self.queue[:4]; self.word = self.clocks(32); self.after_data(4); return int.from_bytes(d, "little")
        return self.r.get(o, 0)

    busy_seen, word = False, 0
    def word_ready(self): return self.m.cycles >= self.word

    def write(self, o, v):
        if o == 0x14: self.status &= ~(v & 0x263C); return
        if o == 0x18:
            if self.status & 1: self.m.problem("card: CONTROL changed while the controller is busy")
            self.bit = 2 * ((v & 255) + 1)
        if o == 0: self.give(v.to_bytes(4, "little")); return
        self.r[o] = v
        if o == 8: self.command(v)

    def command(self, v):
        m = self.m
        if v == 0x40: self.job = None; self.end = None; self.status &= ~1; self.stop = self.clocks(8); del self.queue[4:]; self.late = 0; return
        if v == 0x800: self.begin(74, "clocks"); return
        if not v & 0x80: return
        if self.status & 1: return m.problem("card: command %d while the controller is busy" % (v & 63))
        if not self.r.get(0x18, 0) & 0x800: return m.problem("card: controller is off")
        self.status &= ~0x44; self.answer = []; self.begin(150, v)

    def begin(self, clocks, what): self.status |= 1; self.end = (self.clocks(clocks), what)

    def tick(self):
        if self.m.card: self.m.card.busy_now = self.m.cycles < self.m.card.busy
        if not self.end or self.m.cycles < self.end[0]: return
        what, self.end = self.end[1], None; card = self.m.card
        if what == "clocks": self.busy_seen = bool(card and self.m.cycles < card.busy); self.status = self.status & ~1 | 4; return
        if what == "block":                         # a written block has been confirmed
            self.status &= ~1; return
        c, arg, kind = what & 63, self.r.get(12, 0), what >> 12 & 7; answer, data = None, None
        if card: card.log.append((c, arg, self.m.ms)); answer, data = card.command(c, arg)
        if answer is None and kind or not card and kind:
            if self.silent: self.status |= 1; return
            self.status = self.status & ~1 | 0x14; return
        if card and card.state == "gone": return
        if card and self.bit < 2 * 180 and not card.selected and c not in (7, 9, 13): self.m.problem("card: command %d too fast, the card is not started yet" % c)
        if card and c in (17, 18, 24, 25) and self.m.cycles < card.busy: self.m.problem("card: command %d while the card is busy" % c)
        self.answer = list(answer or []); self.status = self.status | 4 | (0x40 if self.answer and kind else 0)
        if not what & 0x100: self.status &= ~1; return
        length = self.r[0x18] >> 16 & 0xFFF; block = arg if not card or card.new else arg // 512
        if c in (17, 18, 24, 25) and length != 512: self.m.problem("card: wrong block length %d" % length)
        if c in (17, 18, 24, 25) and (arg if card.new else arg // 512) >= card.blocks(): self.m.problem("card: block %d is behind the end" % block)
        if what & 0x200: self.job = ["write", block, bool(what & 0x400)]; self.sent = bytearray(); return
        if data is not None:
            if len(data) != length: self.m.problem("card: wrong block length %d for command %d" % (length, c))
            self.queue += data; self.job = ["read", None, False]
        else: self.job = ["read", block, bool(what & 0x400)]; card.reads += 1; self.fill()
        self.word = self.clocks(32) + CLOCK // 5000                                          # 0.2 ms until the first data

    def fill(self):                                 # the next block from the card
        self.status |= self.late; self.late = 0; card = self.m.card
        if not card or self.job[1] >= card.blocks(): return
        if self.job[1] in card.bad_blocks or card.fail_next: self.late = 0x400; card.fail_next = max(0, card.fail_next - 1)
        self.queue += card.image[self.job[1] * 512:self.job[1] * 512 + 512]; self.job[1] += 1

    def after_data(self, n):
        if self.queue or not self.job: return
        if self.job[2]: self.fill()
        else: self.job = None; self.status = self.status & ~1 | self.late; self.late = 0

    def give(self, d):
        if not self.job or self.job[0] != "write": return self.m.problem("card: data without a write command")
        self.sent += d; card = self.m.card
        while len(self.sent) >= 512 and self.job:
            if card:
                card.writes += 1; card.image[self.job[1] * 512:self.job[1] * 512 + 512] = self.sent[:512]; card.busy = self.m.cycles + int(card.busy_ms * CLOCK / 1000); self.busy_seen = True
                if self.job[1] in card.bad_blocks or card.fail_next: self.status |= 0x400; card.fail_next = max(0, card.fail_next - 1)
            del self.sent[:512]; self.job[1] += 1
            if not self.job[2]: self.job = None; self.end = (self.clocks(60), "block")

    # --- for the DMA
    def dma_time(self, n, out):
        if not self.job or not self.m.card or (self.job[0] == "write") != out: return None
        return max(self.word, self.m.cycles) + int(n * 8 * self.bit * 1.03)

    def dma_take(self, n):
        while len(self.queue) < n and self.job and self.job[2]:
            before = len(self.queue); self.fill()
            if len(self.queue) == before: break
        if len(self.queue) < n: self.m.problem("card: the DMA wants more data than the command delivers")
        d = bytes(self.queue[:n]).ljust(n, b"\0"); del self.queue[:n]; self.after_data(n); return d

    def dma_give(self, d): self.give(d)
