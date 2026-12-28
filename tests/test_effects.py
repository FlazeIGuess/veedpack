"""Every effect with an artificial scene: does it stay inside of its memory, does it give it back, how long does it take?

    python tests/test_effects.py [FOLDER]      FOLDER: also writes a sheet with pictures of all effects"""
import hashlib, itertools, os, shutil, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from machine import Machine
import scene
FLAGS = "--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft -O2 -std=c11 -ffreestanding -fno-builtin -Wall -Wextra -Werror".split()
LINK = "ENTRY(start) SECTIONS { . = 0; .text : { *(.text.start) *(.text*) *(.rodata*) } .data : { *(.data*) *(.bss*) } /DISCARD/ : { *(.ARM.*) *(.comment) } }"
ORDER, PICTURE, BYTES = 0x7E0000, 0x7D0000 - 320 * 240 * 2, 320 * 240 * 2
NAMES = "Off Aura Tunnel Corridor Ghost Rainbow Thermal Neon Kaleidoscope Waves Pixels Glitch".split()
FIELDS = "volume dark_after off_after mains photo_size video_size video_sound loop_minutes effect strength motion delay sound picture clean".split()


def build():
    d = tempfile.mkdtemp(); at = lambda n: os.path.join(d, n); src = ("tests/effects_test.c", "src/ui/effects.c", "src/ui/delay.c", "src/ui/maths.c", "src/kernel/fast.S")
    with open(at("t.ld"), "w") as f: f.write(LINK)
    run = lambda *a: subprocess.run(a, check=True)
    for s in src: run("clang", *FLAGS, "-c", os.path.join(HERE, "..", s), "-o", at(os.path.basename(s) + ".o"))
    run(shutil.which("ld.lld"), "-T", at("t.ld"), *(at(os.path.basename(s) + ".o") for s in src), "-o", at("t.elf")); run("llvm-objcopy", "-O", "binary", at("t.elf"), at("t.bin"))
    with open(at("t.bin"), "rb") as f: image = f.read()
    shutil.rmtree(d); return image


class Show:
    def __init__(self, image, heap=None):
        self.m = m = Machine(image); self.image = image; self.start = 0
        if heap is not None:
            at = [i for i in range(0, len(image) - 3, 4) if image[i:i + 4] == struct.pack("<I", 0x500000)]; assert len(at) >= 1; m.write(at[-1], struct.pack("<I", heap))
        self.fence = bytes(range(256)) * 256; m.write(PICTURE - 65536, self.fence); m.write(PICTURE + BYTES, self.fence[:0xFF00])

    def order(self, t, level, beat, end, s):
        m = self.m; m.write(ORDER, struct.pack("<5I", 0, t, level, beat, end) + bytes(s.get(f, 0) for f in FIELDS)); m.write(ORDER, struct.pack("<I", 1)); c = m.cycles
        done = lambda: not struct.unpack("<I", m.read(ORDER, 4))[0]
        assert m.run(3000, until=done), "does not end"
        free, = struct.unpack("<I", m.read(ORDER + 16, 4)); self.kept = dict(zip(FIELDS, m.read(ORDER + 20, len(FIELDS)))); return free, (m.cycles - c) / 144000

    def frame(self, n, s, level=0, beat=0, fps=20):
        self.m.write(PICTURE, scene.frame(n, fps)); free, ms = self.order(1000 + n * 100 // fps, level, beat, 0, s); return self.m.read(PICTURE, BYTES), ms, free

    def end(self):
        free, _ = self.order(0, 0, 0, 1, {}); m = self.m
        assert m.read(PICTURE - 65536, 65536) == self.fence and m.read(PICTURE + BYTES, 0xFF00) == self.fence[:0xFF00], "wrote outside of the picture"
        return free


def one(image, s, frames=12, level=lambda n: 0, beat=lambda n: 0, heap=None):
    show = Show(image, heap); times = []; pics = []
    for n in range(frames):
        p, ms, _ = show.frame(n, s, level(n), beat(n)); pics.append(p); times.append(ms)
    all_ = heap or 0x500000; assert show.end() == all_, "memory not given back"
    return pics, times, show


if __name__ == "__main__":
    image = build(); sheet = []; original = [scene.frame(n) for n in range(12)]
    for fx in range(12):
        pics, times, _ = one(image, {"effect": fx, "strength": 1}); sheet.append((NAMES[fx], pics[-1]))
        assert (pics[-1] == original[-1]) == (fx == 0), NAMES[fx]
        loud, t2, _ = one(image, {"effect": fx, "strength": 2, "motion": 1 + fx % 4, "picture": fx % 5}, 8, lambda n: 255, lambda n: 255 if n % 4 == 0 else 255 >> n % 4)
        print("%-13s %5.1f ms, with everything %5.1f ms" % (NAMES[fx], sum(times[4:]) / 8, max(t2)))
    for which, seconds in ((1, 0.5), (2, 1)):               # the picture shown is the one from half a second or a second before
        pics, _, show = one(image, {"delay": which}, 30); shown = [next((k for k, o in enumerate(original + [scene.frame(n) for n in range(12, 30)]) if o == p), None) for p in pics]
        late = [n - k for n, k in enumerate(shown) if k is not None]; print("delay %.1f s: %d pictures late of %d" % (seconds, late[-1], seconds * 20)); assert late[0] == 0 and seconds * 20 <= late[-1] <= seconds * 20 + 2
    for heap in (0x500000, 0x380000, 0x200000, 0x100000):   # little memory: the effect may be missing, nothing else
        for fx, delay in ((1, 4), (2, 4), (8, 3)): one(image, {"effect": fx, "delay": delay, "motion": 2}, 5, heap=heap)
    print("little memory: fine")
    if len(sys.argv) > 1:
        from PIL import Image
        im = Image.new("RGB", (4 * 325 - 5, 3 * 245 - 5), (90, 90, 90))
        for i, (_, p) in enumerate(sheet): im.paste(scene.from565(p), (i % 4 * 325, i // 4 * 245))
        im.save(os.path.join(sys.argv[1], "effects.png"))
