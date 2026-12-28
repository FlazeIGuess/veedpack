"""Settings survive power failures and a worn out chip.   python tests/test_settings.py"""
import os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.argv = sys.argv[:1] + ["none"]
import test_image as t
from machine import Machine

AT = 0x410000
IMAGE = t.build("settings_test.c", ("image.c", "settings.c"))


def go(chip, changes=0, value=0, bad=-1):
    m = Machine(IMAGE, blocks=[t.Host]); h = m.part(t.Host); h.chip, h.bad = chip, bad; h.r[24], h.r[28] = changes, value
    m.run(20000, until=lambda: h.done); assert h.done; return h


random.seed(3); chip = t.ours(bytearray(b"\xFF" * t.SIZE))
h = go(chip); assert h.r[32] == 0x070100, hex(h.r[32]); print("empty chip: defaults")
h = go(chip, 700, 1); assert (h.r[36], h.r[40]) == (700, 0); assert go(chip).r[32] & 0xFFFF == 700
erased = sum(len(d) == 0x1000 for _, d in h.log); assert erased == 44, erased; assert all(AT <= o < AT + 0x10000 for o, _ in h.log); print("700 changes: the last one is there after a new start, %d blocks erased, nothing else touched" % erased)
before = bytearray(chip); h = go(chip, 40, 701); n = 0
steps = [0]; value = 700; now = {0: 700}
for i, (o, d) in enumerate(h.log):                          # value that must be found at least after each step
    if len(d) == 256: value += 1
    now[i + 1] = value
for c, state in t.failures(before, h.log, range(len(h.log) + 1)): got = go(bytearray(state)).r[32] & 0xFFFF; assert got == now[c], (c, got, now[c]); n += 1
print("power failure after each of %d steps: always the newest complete values" % n)
n = 0
for i, (o, d) in enumerate(h.log):                          # a page that is only half written
    if len(d) != 256: continue
    for c, state in t.failures(before, h.log, [i]): half = bytearray(state); half[o:o + random.randrange(1, 40)] = d[:random.randrange(1, 40)]; got = go(half).r[32] & 0xFFFF; assert got in (now[i], now[i + 1]); n += 1
print("half written page, %d times: values from before or the new ones" % n)
chip = t.ours(bytearray(b"\xFF" * t.SIZE)); go(chip, 5, 1); h = go(chip, 30, 6, bad=AT + 9 * 256 + 20); assert (h.r[36], h.r[40]) == (35, 0); print("worn out page: is left out")
chip = t.ours(bytearray(random.randbytes(t.SIZE))); h = go(chip, 3, 9); assert h.r[32] == 0x070100 and h.r[36] == 11; print("chip full of something else: defaults, then it works")
chip = bytearray(random.randbytes(t.SIZE)); chip[:32] = t.pack.boot_header(300000)[:32]; h = go(chip, 3, 9); assert not h.log and h.r[32] == 0x070100 and h.r[40] == 6; print("another firmware is in the chip: nothing is written")
