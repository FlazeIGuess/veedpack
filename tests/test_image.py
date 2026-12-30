"""Installing firmware: works, and the power may fail at any moment.   python tests/test_image.py"""
import os, random, shutil, struct, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
from machine import Machine, Block
import pack

A, B, SLOT, REC, SIZE = 0x20000, 0x210000, 0x1F0000, 0x20000, 0x800000
FLAGS = "--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft -Os -std=c11 -ffreestanding -fno-builtin -Wall -Wextra".split()


class Host(Block):
    base = 0xC0290000

    def __init__(self, m): super().__init__(m); self.chip = self.file = None; self.saved = bytearray(); self.log = []; self.done = self.removed = False; self.bad = self.forgets = -1; self.answer = self.reads = self.moody = 0

    def step(self, at, data): self.log.append((at, data)); self.chip[at:at + len(data)] = data

    def read(self, o): return {16: self.answer & 0xFFFFFFFF, 20: len(self.saved or self.file or b"")}.get(o, self.r.get(o, 0))

    def write(self, o, v):
        self.r[o] = v
        if o != 12: return
        a, b, c = (self.r.get(i, 0) for i in (0, 4, 8)); self.answer = 0
        if v == 1: assert a + c <= SIZE; self.m.write(b, self.chip[a:a + c])
        elif v == 2:
            assert not (a | b) & 0xFFF and b and a + b <= SIZE
            for i in range(a, a + b, 0x1000): self.step(i, b"\xFF" * 0x1000)
        elif v == 3:
            d = self.m.read(b, c); assert a + c <= SIZE
            for i in range(0, c, 256):
                old = self.chip[a + i:a + i + len(d[i:i + 256])]; assert old == b"\xFF" * len(old), "written without erasing: %X" % (a + i)
                self.step(a + i, d[i:i + 256])
            if a <= self.bad < a + c: self.chip[self.bad] &= 0xF0                          # a worn out place
        elif v == 4:
            d = bytearray((self.saved or self.file)[a:a + c]); self.reads += 1
            if d and self.moody and self.reads % 50 == 0 and a >= REC: self.moody -= 1; d[len(d) // 2] ^= 4
            self.m.write(b, bytes(d)); self.answer = len(d)
        elif v == 5:
            self.saved[a:a + c] = self.m.read(b, c); self.answer = c
            if a <= self.forgets < a + c: self.saved[self.forgets] ^= 1
        elif v == 6: self.done = True; self.m.u.emu_stop()
        elif v == 7: self.removed = True


def build(test="image_test.c", services=("image.c",)):
    out = os.path.join(tempfile.mkdtemp(), "t"); src = os.path.join(HERE, "..", "src")
    ld = out + ".ld"; open(ld, "w").write("ENTRY(start) SECTIONS { . = 0; .text : { *(.text.start) *(.text*) *(.rodata*) *(.data*) *(.bss*) } /DISCARD/ : { *(.ARM.*) *(.comment) } }")
    files = [os.path.join(HERE, test)] + [os.path.join(src, "services", f) for f in services] + [os.path.join(src, "kernel", "fast.S")]; objects = [out + "%d.o" % i for i in range(len(files))]
    for f, o in zip(files, objects): subprocess.run(["clang", *(FLAGS if f.endswith(".c") else FLAGS[:2]), "-c", f, "-o", o], check=True)
    subprocess.run([shutil.which("ld.lld"), "-T", ld, *objects, "-o", out + ".elf"], check=True); subprocess.run(["llvm-objcopy", "-O", "binary", out + ".elf", out + ".bin"], check=True)
    return open(out + ".bin", "rb").read()


def job(n, chip, file=b"", bad=-1, running=0, moody=0, forgets=-1):
    m = Machine(IMAGE, blocks=[Host]); h = m.part(Host); h.chip, h.file, h.bad, h.moody, h.forgets = chip, file, bad, moody, forgets; h.r[24] = n
    if running: m.w32(0x7FF000, 0x56504B31); m.w32(0x7FF000 + 3348, running)            # struct survivor in kernel.h: what the recovery has started
    m.run(60000, until=lambda: h.done); assert h.done
    signed = lambda v: struct.unpack("<i", struct.pack("<I", v))[0]
    h.result, h.look, h.kind, h.chip_kind = signed(h.r[32]), signed(h.r[36]), h.r[40], h.r.get(52)
    assert h.r[44] & 255 == 0, "memory not given back"; assert h.r[48] != 0xFFFFFFFF, "progress beyond the end"
    return h


def failures(before, log, places):
    """the chip as it is when the power fails after so many steps (one step = a block erased or a page written)"""
    chip, at = bytearray(before), 0
    for c in places:
        for o, d in log[at:c]: chip[o:o + len(d)] = d
        at = c; yield c, chip


def ours(chip): chip[pack.RECOVERY_HEAD:pack.RECOVERY_HEAD + pack.HEAD] = pack.head(pack.RECOVERY_MAGIC, b"program", 1, "test"); return chip             # so little is enough for settings and photos
def newest(chip): h = job(4, chip); return h.kind, h.result
def cuts(n, some): return sorted(set([0, 1, 2, 3, n - 3, n - 2, n - 1] + random.sample(range(n), min(n, some))))


IMAGE = build(); random.seed(1); rnd = lambda n: random.randbytes(n)
old_recovery, new_recovery, one, two = rnd(40000), rnd(41111), rnd(150001), rnd(180000)
first = pack.pack(old_recovery, one, "0.1.0-beta"); update = pack.pack(new_recovery, two, "0.1.0-beta")


def update_part():
    chip = bytearray(first.ljust(SIZE, b"\xFF")); assert newest(chip) == (A, 1)
    h = job(1, chip, update); assert (h.result, h.kind) == (0, 1); assert newest(chip) == (B, 2); log, total = h.log, len(h.log)
    assert chip[:B] == first.ljust(B, b"\xFF") and chip[B + 0x1000:B + 0x1000 + len(two)] == two and chip[B + SLOT:] == b"\xFF" * (SIZE - B - SLOT)
    print("update: goes into the free slot, nothing else changes, %d steps" % total)
    n = 0
    for c, chip in failures(first.ljust(SIZE, b"\xFF"), log, cuts(total, 60)):
        assert newest(chip) == (A, 1) and chip[:B] == first.ljust(B, b"\xFF"); n += 1
        if n % 10 == 0: again = bytearray(chip); assert job(1, again, update).result == 0 and newest(again) == (B, 2)
    print("update: power failure at %d places, the old version still starts" % n)

    chip = bytearray(first.ljust(SIZE, b"\xFF")); job(1, chip, update); h = job(1, chip, first); assert h.result == 0 and newest(chip) == (A, 3); print("update: slots take turns")
    broken = bytearray(update); broken[A + 0x11000 + 99] ^= 1; chip = bytearray(first.ljust(SIZE, b"\xFF")); h = job(1, chip, bytes(broken)); assert h.result < 0 and newest(chip) == (A, 1)
    assert not h.log, "something was erased before the file was checked"
    for at in A + 9, pack.RECOVERY_HEAD + 13: broken = bytearray(update); broken[at] ^= 1; h = job(1, chip, bytes(broken)); assert h.look < 0
    broken = bytearray(update); broken[0x200 + 333] ^= 1; h = job(1, chip, bytes(broken)); assert h.look == 0 and h.result < 0 and not h.log
    end = A + 0x1000 + len(two); assert update[end:] == b"\xFF" * (-end % 0x1000); h = job(1, chip, update[:end - 1]); assert h.look < 0; h = job(1, chip, b"\0" * 20000); assert h.look < 0     # behind the end only fills the last block
    h = job(1, chip, update, bad=B + 0x1234 + 0x1000); assert h.result < 0 and newest(chip) == (A, 1); print("update: damaged files and a damaged chip are refused, the old version stays")

    # the recovery has gone back to the version before, and that is the one that must not be touched now
    chip = bytearray(first.ljust(SIZE, b"\xFF")); job(1, chip, update); assert newest(chip) == (B, 2)
    for running, free in (A, B), (B, A): c = bytearray(chip); h = job(1, c, update, running=running); assert h.result == 0 and newest(c) == (free, 3) and c[running:running + SLOT] == chip[running:running + SLOT], hex(running)
    print("update: never into the slot that is running")


def recovery_part():
    newer = pack.start(new_recovery, "0.2", number=7) + pack.slot(two, "0.2", needs=7); before = bytearray(first.ljust(SIZE, b"\xFF")); chip = bytearray(before)
    h = job(1, chip, newer); assert h.result == 0 and newest(chip) == (B, 2) and chip[:REC] == newer[:REC] and chip[A:B] == before[A:B]; log, total = h.log, len(h.log); old, new, waits = 0, 0, 0
    for c, chip in failures(before, log, sorted(set(cuts(total, 60) + list(range(total - 200, total))))):
        if chip[:0x1000] == before[:0x1000]: assert chip[:REC] == before[:REC] and newest(chip) == (A, 1), c; old += 1
        elif chip[:0x1000] == newer[:0x1000]: assert chip[:REC] == newer[:REC] and newest(chip) in ((A, 1), (B, 2)), c; new += 1
        else: assert struct.unpack("<8I", chip[:32])[0] == 0xFFFFFFFF or chip[0x1000:REC] == newer[0x1000:REC], c; waits += 1
    print("a system that needs a newer recovery brings it: power failure at %d places, %d times the old one starts, %d times the new one, %d times the boot ROM waits on USB" % (old + new + waits, old, new, waits))
    chip = bytearray(newer.ljust(SIZE, b"\xFF")); h = job(1, chip, update); assert h.result == 0 and chip[:REC] == newer[:REC] and newest(chip) == (B, 2); print("an older one never replaces a newer one")


def other_part():
    foreign = (pack.boot_header(500000).ljust(0x200, b"\0") + rnd(3000000)).ljust(SIZE, b"\xFF"); before = bytearray(first.ljust(SIZE, b"\xFF")); chip = bytearray(before)
    assert job(4, chip).chip_kind == 1; h = job(2, chip, foreign); assert (h.look, h.kind, h.result) == (0, 2, 0) and chip == foreign; log, total = h.log, len(h.log); print("other firmware: the whole chip is exactly the file, %d steps" % total)
    assert job(4, chip).chip_kind == 2; h = job(1, chip, update); assert (h.look, h.kind, h.result) == (0, 1, 0) and chip == update.ljust(SIZE, b"\xFF") and newest(chip) == (A, 1); print("VeedPack in the place of another firmware: everything is replaced, also the recovery")
    chip = bytearray(b"\xFF" * SIZE); assert job(4, chip).chip_kind == 0; assert job(1, chip, update).result == 0 and chip == update.ljust(SIZE, b"\xFF"); print("VeedPack into an empty chip: the same")
    copy = bytearray(first.ljust(SIZE, b"\xFF")); job(1, copy, update); copy[0x410000:0x410100] = rnd(256); chip = bytearray(rnd(SIZE)); h = job(2, chip, bytes(copy)); assert (h.kind, h.result) == (3, 0) and chip == copy; print("copy of a chip with VeedPack: comes back with everything in it")
    stays, waits = 0, 0; late = [c for c in range(total - 300, total)]
    for c, chip in failures(before, log, sorted(set(cuts(total, 200) + late))):
        if chip[:32] == before[:32]: assert chip[:REC] == before[:REC], c; stays += 1               # our recovery still starts
        else:
            w = struct.unpack("<8I", chip[:32]); valid = w[0] == 0x49495053 and w[5] == w[1] ^ w[0]
            assert not valid or chip[REC:] == foreign[REC:] and chip[0x1000:REC] == foreign[0x1000:REC], c; waits += 1       # the ROM waits on USB, or only the rest of the first block is missing
    print("other firmware: power failure at %d places: %d times our recovery still starts, %d times the boot ROM waits on USB" % (stays + waits, stays, waits))
    for n in (700000, 0x20000, 0x10000, 40001, 0x2000):
        small = pack.boot_header(n - 0x200).ljust(0x200, b"\0") + foreign[0x200:n]; assert job(2, chip, small[:-1]).look < 0; chip = bytearray(rnd(SIZE)); assert job(2, chip, small).result == 0 and chip == small.ljust(SIZE, b"\xFF"), n
    print("other firmware: a shorter file leaves nothing old behind")
    chip = bytearray(first.ljust(SIZE, b"\xFF")); h = job(2, chip, foreign, moody=5); assert h.result == -5 and chip[:REC] == before[:REC], h.result; print("a card that does not read the same twice: the recovery is still there")
    long = bytearray(foreign); long[16:20] = struct.pack("<I", SIZE); h = job(2, chip, bytes(long)); assert h.look < 0; print("a program that would be longer than the chip is refused")
    chip = bytearray(rnd(SIZE)); h = job(3, chip); assert h.result == 0 and h.saved == chip and not h.log; print("copy: the file is exactly the chip")
    h = job(3, chip, forgets=0x345678); assert h.result < 0 and h.removed; print("copy: a card that does not keep it is noticed, the bad copy is removed")
    wrong = bytearray(chip); wrong[SIZE - 1] ^= 1; results = [job(5, chip, f).result for f in (bytes(chip), bytes(wrong), bytes(chip[:-1]), b"")]; assert results[0] == 0 and all(r < 0 for r in results[1:]), results; print("copy: an older one counts only if every byte is the same")


PARTS = {"update": update_part, "recovery": recovery_part, "other": other_part}
if len(sys.argv) > 1: PARTS.get(sys.argv[1], int)()
else:                                                       # both at the same time
    runs = [subprocess.Popen([sys.executable, __file__, n]) for n in PARTS]
    sys.exit(max(r.wait() for r in runs))
