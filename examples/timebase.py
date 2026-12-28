"""Time base A for the model of the camera, see docs/programming/own-driver.md, "A unit for the model".

    python examples/run.py timebase -s 20 -u examples/timebase.py"""
from parts import Block, CLOCK


class TimeBase(Block):
    """hardware/system.md, "Timers". The rates are INVENTED: they only show whether the program finds them. Nobody has measured the real ones yet"""
    base, IRQ = 0xC0030000, (0x22,)
    HZ = {0: 1, 1: 2, 2: 16, 3: 1024}

    def __init__(self, m):
        super().__init__(m); self.due = None                # time of the next flag in cycles; None = it does not run

    def write(self, o, v):
        if o: return super().write(o, v)                    # the time bases B and C: only remember
        self.r[0] = v & 0x7FFF | self.r.get(0, 0) & 0x8000 & ~v                     # writing 1 to bit 15 clears it, writing 0 leaves it
        hz = self.HZ.get(v & 15) if v & 0x2000 else None
        self.due = None if not hz else self.due or self.m.cycles + CLOCK // hz

    def next(self): return self.due

    def tick(self):
        while self.due and self.due <= self.m.cycles:
            self.due += CLOCK // self.HZ[self.r[0] & 15]
            self.r[0] |= 0x8000
            if self.r[0] & 0x4000: self.m.irq(self.IRQ[0])

    def irq_active(self, n): return self.r.get(0, 0) & 0xC000 == 0xC000
