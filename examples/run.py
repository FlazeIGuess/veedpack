#!/usr/bin/env python3
"""Builds an example and runs it in the model of the camera. No camera is needed.

    python examples/run.py hello                        3 seconds of the camera's time; prints the log
    python examples/run.py keys -s 5 -k 1000:OK 2000:LEFT+RIGHT:800
                                                        keys: OK after 1000 ms, LEFT and RIGHT together from 2000 ms on for 800 ms
    python examples/run.py drawing -p end.png           the screen at the end as a picture; 1500:early.png = after 1500 ms
    python examples/run.py folder -c notes.txt          a memory card with these files is in the slot; -c alone: an empty card
    python examples/run.py photo -c -o FOLDER           afterwards the files of the card are copied into this folder
    python examples/run.py tone -w tone.wav             what the speaker has played
    python examples/run.py blink --pins                 also tells when LED, light and lamp go on and off
    python examples/run.py hello --chip                 the program is in the flash chip and the boot ROM loads it, instead of a start in RAM
    python examples/run.py timebase -u examples/timebase.py
                                                        the camera gets a part that the model does not have yet
    python examples/run.py hello -b                     only builds it: build/examples/hello.bin
    python examples/run.py programs/snake.c             a program for the memory card (sdk/): it is put on a card and started from there

NAME is a file in this folder, or the path of a program somewhere else in the project. Keys: OK PROJECTOR LEFT RIGHT POWER SHUTTER.
Ends with 0 if the program did nothing wrong. Needs clang (see make.py) and the Python packages unicorn, numpy and Pillow.
How it works: docs/programming/model.md"""
import argparse, bisect, glob, os, re, runpy, sys, wave
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "tools"), ROOT]
import make

SURVIVOR, LOADER = 0x7FF000, 0x7E0000                       # the page that survives a restart, and where tools/ram.py has its loader
CRASHES, CRASH, LOG_AT, LOG, LOADER_WORD, LOG_BYTES = SURVIVOR + 8, SURVIVOR + 12, SURVIVOR + 268, SURVIVOR + 272, SURVIVOR + 3344, 3072         # struct survivor in src/kernel/kernel.h
DRAWING = ["src/ui/gfx.c", "src/ui/assets.c", "src/ui/maths.c", "src/ui/loop.c", "src/ui/panic.c"]
WITH = {r"files/files\.h": ["src/files/*"], r"ui/gfx\.h": DRAWING, r"ui/ui\.h": DRAWING + ["src/ui/ui.c", "src/services/settings.c", "src/services/audio.c"],       # what an #include brings along
        r"services/(?!settings|audio)\w+\.h": ["src/services/*", "src/files/*"], r"\bwith_card\(": ["src/ui/install.c", "src/services/*", "src/files/*"]}
WATCHED = {0x24: "sensor", 0x25: "light", 0x26: "lamp", 0x27: "LED"}
KEYS = {"OK", "PROJECTOR", "LEFT", "RIGHT", "POWER", "SHUTTER"}

# Starts a program from the card like the page "Programs" of the firmware does it (src/ui/programs.c), but without the pages before it
HOST = """#include "../../src/ui/programs.c"

void main_thread(void *none)
{
    int r = E_NOT_THERE;
    (void)none;
    power_init();
    settings_reset();
    rtc_init();
    input_init();
    lcd_init();
    sound_init();
    show(picture());
    wake();
    if (storage_card() == CARD_READY) r = run_file("C:/VEEDPACK/PROGRAM.VPP");
    if (r < 0) log_line("the program did not start: %d", r); else log_line("the program has ended");
    lcd_wait();
    system_restart();
}
"""
HOST_NEEDS = ["src/drivers/*", "src/files/*", "src/services/*", "src/ui/[!p]*", "src/ui/p[!r]*", "build/examples/host.c"]       # all but programs.c, which is in host.c


# --- building ---------------------------------------------------------------------------

def build(path, text):
    """compiles a program with everything that it needs; returns its name. A program without main_thread is built alone, without kernel and drivers"""
    own = os.path.relpath(path, ROOT).replace("\\", "/"); name = "examples/" + os.path.splitext(os.path.basename(path))[0]; common = make.COMMON
    if re.search(r"\bvoid main_thread\(", text): sources = ["src/drivers/*", *[s for h, l in WITH.items() if re.search(h, text) for s in l], own]
    else: sources = [own]; make.COMMON = []
    try: make.build(name, sources); return name
    finally: make.COMMON = common


def build_for_card(path):
    """a program for the card and the one that starts it; that takes some seconds, so only if something in the firmware has changed. Returns the name of the second one and the file for the card"""
    import program
    name = os.path.splitext(os.path.basename(path))[0]; data = program.pack(program.link([path]), name); out = os.path.join(ROOT, "build", "examples", "host.bin")
    os.makedirs(os.path.dirname(out), exist_ok=True); print("%s for the card: %d bytes" % (name, len(data)))
    if not os.path.isfile(out) or os.path.getmtime(out) < max(map(os.path.getmtime, [__file__, *glob.glob(ROOT + "/src/*/*"), *glob.glob(ROOT + "/sdk/*")])):
        with open(os.path.join(ROOT, "build", "examples", "host.c"), "w", newline="\n") as f: f.write(HOST)
        make.build("examples/host", HOST_NEEDS)
    return "examples/host", data


# --- running ----------------------------------------------------------------------------

def units(paths):
    """parts for the model: all classes in these files that are a Block. One with the address of an existing part takes its place"""
    from parts import Block
    return [c for p in paths for c in runpy.run_path(p).values() if isinstance(c, type) and issubclass(c, Block) and c.__module__ == "<run_path>"]


class Run:
    """a program in the model, started like tools/ram.py does it on the real camera"""
    def __init__(self, name, chip=False, card=None, tell_pins=False, blocks=()):
        from machine import Machine, Pins
        with open(os.path.join(ROOT, "build", name + ".bin"), "rb") as f: image = f.read()
        self.names = sorted((a, n) for n, a in make.symbols(name).items()); self.end = make.symbols(name)["heap_start"]
        if chip:
            import pack
            self.m = m = Machine(flash=pack.boot_header(len(image) + 31 & ~31).ljust(pack.PROGRAM_AT, b"\0") + image, blocks=blocks); m.boot()
        else: self.m = m = Machine(image, blocks=blocks); m.write(0xF840001E, b"\x83"); m.w32(SURVIVOR, 0x56504B31); m.w32(LOADER_WORD, LOADER); m.w32(LOADER, 0xEAFFFFFE)       # a loader that only waits: b .
        m.card = card; self.chip, self.seen, self.rest, self.stopped = chip, 0, b"", None; pins = m.part(Pins); write = pins.write

        def watched(o, v):
            before = {p: pins.output(p) for p in WATCHED}; write(o, v)
            for p, name in WATCHED.items():
                if pins.output(p) != before[p]: print("  %8.1f ms  %s %s" % (m.ms, name, "off" if before[p] else "on"))
        if tell_pins: pins.write = watched

    def log(self):
        """prints the lines that have come since the last call"""
        at = self.m.r32(LOG_AT)
        if at >= LOG_BYTES or at == self.seen: return
        ring = self.m.read(LOG, LOG_BYTES); new = ring[self.seen:at] if at > self.seen else ring[self.seen:] + ring[:at]; self.seen = at
        *lines, self.rest = (self.rest + new).split(b"\n")
        for l in lines: print(l.decode("latin-1"), flush=True)

    def crash(self):
        """the text of panic(), and which functions the addresses in it belong to; 0 = there was none"""
        if self.m.r32(SURVIVOR) != 0x56504B31 or not self.m.r32(CRASHES): return 0
        s = self.m.read(CRASH, 256).split(b"\0")[0].decode("latin-1")
        for what, a in re.findall(r"\b(pc|lr|from) ([0-9a-f]+)", s):
            a = int(a, 16); i = bisect.bisect(self.names, (a, "~")) - 1
            if 0x20 <= a < self.end and i >= 0: s += "\n%s = %s + %X" % (what, self.names[i][1], a - self.names[i][0])
        return s

    def until(self, ms):
        """goes on until this moment or until the program has ended"""
        m = self.m; back = lambda: m.pc == LOADER
        while not self.stopped and m.ms < ms:
            try:
                if m.run(min(20, ms - m.ms), until=back): self.stopped = "the program has given the camera back"
                elif m.over: self.stopped = {"off": "the camera is off", "watchdog": "the watchdog has restarted the camera"}.get(m.over, m.over)
                elif self.crash(): m.run(60); self.stopped = "the program has stopped. The camera would start again after 10 seconds"           # time to show it
            except RuntimeError as e: self.stopped = "stopped: %s" % e
            self.log()

    def fine(self): return not (self.m.problems or self.crash()) and (not self.stopped or self.m.pc == LOADER or self.m.over == "off" or self.chip and self.m.over == "watchdog")


def steps(a):
    """all that happens from outside: (ms, function of a Run)"""
    out = []
    for k in a.keys:
        m = re.fullmatch(r"(\d+):([A-Z+]+)(?::(\d+))?", k.upper()); names = set(m[2].split("+")) if m else {k}
        if names - KEYS: sys.exit("%s is not a time and a key, for example 1000:OK" % k)
        out += [(int(m[1]), lambda r, n=names: r.m.keys.update(n)), (int(m[1]) + int(m[3] or 100), lambda r, n=names: r.m.keys.difference_update(n))]
    for p in a.pictures:
        m = re.match(r"(\d+):(.+)", p)
        out.append((int(m[1]) if m else a.seconds * 1000, lambda r, f=m[2] if m else p: r.m.screen().save(f)))
    return sorted([s for s in out if s[0] <= a.seconds * 1000], key=lambda s: s[0])


def save_sound(m, path):
    """as loud as it was, from the first sample on; only what was played with the most used rate"""
    import numpy as np
    from parts_sound import Speaker
    heard = [(ms, round(rate), v * (volume / 63)) for ms, rate, volume, v in m.part(Speaker).sound() if volume and len(v)]
    if not heard: print("nothing was to be heard"); return
    rate = max({r for _, r, _ in heard}, key=lambda r: sum(len(v) for _, x, v in heard if x == r)); heard = [(round((ms - heard[0][0]) * rate / 1000), v) for ms, r, v in heard if r == rate]
    out = np.zeros(max(at + len(v) for at, v in heard), np.int16)
    for at, v in heard: out[at:at + len(v)] = v
    with wave.open(path, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(out.astype("<i2").tobytes())


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("name"); a.add_argument("-s", "--seconds", type=float, default=3); a.add_argument("-k", "--keys", nargs="+", default=[], metavar="MS:KEY[:MS]")
    a.add_argument("-p", "--pictures", nargs="+", default=[], metavar="[MS:]FILE.png"); a.add_argument("-c", "--card", nargs="*", metavar="FILE"); a.add_argument("-o", "--out", metavar="FOLDER")
    a.add_argument("-w", "--wave", metavar="FILE.wav"); a.add_argument("--pins", action="store_true"); a.add_argument("--chip", action="store_true"); a.add_argument("-u", "--units", nargs="+", default=[], metavar="FILE.py"); a.add_argument("-b", "--build", action="store_true"); a = a.parse_args()
    path = next((p for p in (a.name, *[os.path.join(HERE, a.name + e) for e in (".c", ".S")], os.path.join(ROOT, a.name)) if os.path.isfile(p)), None)
    if not path: sys.exit("there is no example " + a.name)
    with open(path, encoding="utf-8") as f: text = f.read()
    files = {}; happens = steps(a)
    for f in a.card or []:
        with open(f, "rb") as d: files[os.path.basename(f)] = d.read()
    if re.search(r"\bvoid program\(void\)", text) and '"veedpack.h"' in text: name, files["VEEDPACK/PROGRAM.VPP"] = build_for_card(path); a.card = a.card or []
    else: name = build(path, text); print("build/%s.bin: %d bytes, %d in RAM" % (name, os.path.getsize(os.path.join(ROOT, "build", name + ".bin")), make.symbols(name)["heap_start"]))
    if a.build: return 0
    card = None
    if a.card is not None:
        import fatimage
        from machine import Card
        card = Card(fatimage.make(64, files))
    r = Run(name, a.chip, card, a.pins, units(a.units))
    for ms, do in happens: r.until(ms); do(r)
    r.until(a.seconds * 1000)
    print("---- %.0f ms: %s" % (r.m.ms, r.stopped or "the program is still running"))
    if r.crash(): print("    " + r.crash().replace("\n", "\n    "))
    if r.m.problems: print("The real parts would not have accepted this:\n    " + "\n    ".join(r.m.problems[:20]))
    if a.wave: save_sound(r.m, a.wave)
    if card and a.out:
        import fatimage
        os.makedirs(a.out, exist_ok=True)
        for f, data in fatimage.read(card.image).items():
            if data is None: continue                       # a folder
            with open(os.path.join(a.out, f.replace("/", "_")), "wb") as d: d.write(data)
    return 0 if r.fine() else 1


if __name__ == "__main__": sys.exit(main())
