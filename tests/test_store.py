"""The internal store: right contents, and a power failure at any moment damages nothing but what is being written.   python tests/test_store.py"""
import os, random, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.argv = sys.argv[:1] + ["none"]
import test_image as t
from machine import Machine

AT, SECTORS, S = 0x420000, 990 * 8, 512
IMAGE = t.build("store_test.c", ("image.c", "store.c"))


class Chip(t.Host):
    """writing may also turn 1 into 0 where something is written already"""
    def write(self, o, v):
        if o != 12 or v != 3: return super().write(o, v)
        a, b, c = (self.r.get(i, 0) for i in (0, 4, 8)); self.answer = 0; d = self.m.read(b, c); assert AT <= a and a + c <= t.SIZE
        for i in range(0, c, 256):
            new = d[i:i + 256]; old = bytes(self.chip[a + i:a + i + len(new)]); assert all(x & y == y for x, y in zip(old, new)), "written without erasing: %X" % (a + i); self.step(a + i, new)


def go(chip, jobs=None, data=b"", empty=0):
    m = Machine(IMAGE, blocks=[Chip]); h = m.part(Chip); h.chip = chip; h.r[24] = 1 if jobs else 2; h.r[28] = empty; h.r[32] = len(jobs or []); h.r[44] = 0
    if jobs: m.write(0x2F0000, b"".join(struct.pack("<2I", *j) for j in jobs)); m.write(0x300000, data)
    m.run(60000, until=lambda: h.done); assert h.done and h.r[40] == 0 and h.r[36] == SECTORS, (h.done, h.r.get(40), h.r.get(36)); assert h.r[48] == empty
    return h if jobs else m.read(0x300000, SECTORS * S)


def work(n, places):
    """n groups of writes, each one ends with a flush; returns jobs, data and the sectors of each group"""
    jobs, data, groups = [], b"", []
    for _ in range(n):
        new = {}
        for _ in range(rnd.randrange(1, 5)):
            count = rnd.choice((1, 1, 1, 2, 5, 8, 16, 33)); at = rnd.randrange(min(places, SECTORS - count)); d = rnd.choice((rnd.randbytes(count * S), rnd.randbytes(count * S), b"\0" * (count * S), b"\xFF" * (count * S)))
            jobs.append((at, count)); data += d
            for i in range(count): new[at + i] = d[i * S:(i + 1) * S]
        jobs.append((0, 0)); groups.append(new)
    return jobs, data, groups


rnd = random.Random(5); chip = t.ours(bytearray(b"\xFF" * t.SIZE)); first = bytes(chip[:AT]); h = go(chip, [(0, 0)], empty=1); print("empty store: is formatted once")
content = bytearray(b"\xFF" * (SECTORS * S))
for part, places in ((0, 200), (1, SECTORS)):
    jobs, data, groups = work(60, places); h = go(chip, jobs, data)
    for g in groups:
        for s, d in g.items(): content[s * S:(s + 1) * S] = d
    assert go(chip) == content; print("60 groups of writes to %d sectors: every sector is right after a new start, %d blocks erased" % (places, sum(len(d) == 0x1000 for _, d in h.log)))
assert chip[:AT] == first

# the power fails. After the new start every sector that was not being written has to be what it was, and everything that was flushed is there
jobs, data, groups = work(14, 260); before = bytearray(chip); h = go(chip, jobs, data); total = len(h.log); marks = []
states = [bytes(content)]
for g in groups:
    c = bytearray(states[-1])
    for s, d in g.items(): c[s * S:(s + 1) * S] = d
    states.append(bytes(c))
assert go(bytearray(chip)) == states[-1]
torn = last = 0
for c, state in t.failures(before, h.log, sorted(rnd.sample(range(total), min(70, total)))):
    state = bytearray(state); o, d = h.log[c]
    if rnd.random() < 0.5:                                  # in the middle of a page or of erasing
        if len(d) == 256: k = rnd.randrange(1, 256); state[o:o + k] = d[:k]
        else: state[o:o + 0x1000] = bytes(x | rnd.getrandbits(8) for x in state[o:o + 0x1000])
        torn += 1
    now = go(bytearray(state)); block = {s for s in range((o - AT) // S // 8 * 8, (o - AT) // S // 8 * 8 + 8)}
    # sectors of the block that was being written without a copy may be anything, but only if all of them were new
    g = [i for i in range(len(groups) + 1) if all(now[s * S:(s + 1) * S] in (states[i][s * S:(s + 1) * S], *( [groups[i][s]] if i < len(groups) and s in groups[i] else [])) or (i < len(groups) and s in block and s in groups[i]) for s in range(SECTORS))]
    assert g, "step %d of %d (%X, %d bytes): damaged" % (c, total, o, len(d)); assert g[-1] >= last or g[-1] + 1 >= last, (g, last); last = max(last, g[0])
print("power failure at 70 of %d steps, %d of them in the middle of a step: nothing damaged but what was being written" % (total, torn))
