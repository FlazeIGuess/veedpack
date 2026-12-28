"""Films: recording, playing, repairing. Also with damaged films, a full card and power failures at any moment.
    python tests/test_avi.py [part ...]            VP_JOBS = number of processes, default 2

The service runs in the emulator; Python plays the files, the memory and the clock, and reads the films with a strict parser of its own."""
import bisect, io, os, random, re, shutil, struct, subprocess, sys, tempfile, time
from PIL import Image
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_ALL, UC_PROT_READ, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..")
TARGET = "--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft".split()
FLAGS = "-std=c11 -ffreestanding -fno-builtin -fno-strict-aliasing -fomit-frame-pointer -Os -Wall -Wextra -Werror".split()
CHECKS = "-fsanitize=undefined -fsanitize-trap=undefined -fno-sanitize=function".split()             # every access behind the end of an array or to an odd address ends in a trap
LINK = "ENTRY(table) SECTIONS { . = 0x10000; .all : { KEEP(*(.table)) *(.text*) *(.rodata*) . = ALIGN(4096); *(.data*) *(.bss*) } /DISCARD/ : { *(.ARM.*) *(.comment) } }"     # code and data in one page would be slow
NAMES = "create add_picture add_sound sync size finish repair open next take jump time close".split()
TIMEOUT, NO_MEMORY, HARDWARE, NOT_THERE, BAD_DATA, FULL, BUSY = range(-1, -8, -1)
END, PICTURE, SOUND = range(3)
LIMIT = 0x7F000000
even = lambda n: n + (n & 1)


def build(*flags, **limits):
    """the service for the camera's processor, with the traps of avi_test.c around it. limits: other values for some of its constants, to reach them quickly"""
    d = tempfile.mkdtemp(); at = lambda n: os.path.join(d, n)
    with open(at("ld"), "w") as f: f.write(LINK)
    with open(os.path.join(ROOT, "src/services/avi.c"), encoding="utf-8") as f: source = f.read()
    for k, v in limits.items(): source, n = re.subn(r"(?m)^(#define %s) \w+" % k, r"\1 %d" % v, source); assert n == 1, k
    with open(at("avi.c"), "w", encoding="utf-8") as f: f.write(source)
    for s in (os.path.join(ROOT, "tests/avi_test.c"), at("avi.c"), os.path.join(ROOT, "src/kernel/lib.c"), os.path.join(ROOT, "src/kernel/fast.S")):
        own = s == at("avi.c"); subprocess.run(["clang", *TARGET, *(FLAGS if s.endswith(".c") else []), *(flags if own else []), *(["-I", os.path.join(ROOT, "src/services")] if own else []), "-c", s, "-o", at(os.path.basename(s) + ".o")], check=True)
    subprocess.run([shutil.which("ld.lld"), "-T", at("ld"), *[at(n) for n in ("avi_test.c.o", "avi.c.o", "lib.c.o", "fast.S.o")], "-o", at("elf")], check=True)
    subprocess.run(["llvm-objcopy", "-O", "binary", at("elf"), at("bin")], check=True)
    with open(at("bin"), "rb") as f: image = f.read()
    shutil.rmtree(d); return image


class Film:
    """The content of a file. It remembers which piece of which bytes lies where, so a film of 2 GB that shows the same pictures again and again needs hardly any memory"""
    def __init__(self, data=b""): self.starts, self.parts, self.size = [], [], 0; self.add(data, 0, len(data))

    def add(self, data, at, n):
        if n: self.starts.append(self.size); self.parts.append((data, at, n)); self.size += n

    def cut(self, n):
        """the first bytes as a film of their own"""
        f = Film(); i = bisect.bisect_left(self.starts, n); f.starts, f.parts = self.starts[:i], self.parts[:i]; f.size = min(n, self.size)
        if i: data, at, _ = f.parts[-1]; f.parts[-1] = data, at, f.size - f.starts[-1]
        return f

    def copy(self): return self.cut(self.size)

    def write(self, at, data, start=0, n=None):
        n = len(data) - start if n is None else n
        if at > self.size: self.add(bytes(at - self.size), 0, at - self.size)
        if at == self.size or not n: self.add(data, start, n); return
        end = at + n; i = bisect.bisect_right(self.starts, at) - 1; j = bisect.bisect_left(self.starts, end)          # all parts from i to j are touched
        first, (fd, fa, _) = self.starts[i], self.parts[i]; last, (ld, la, ln) = self.starts[j - 1], self.parts[j - 1]; new = []
        if at > first: new.append((first, (fd, fa, at - first)))
        new.append((at, (data, start, n)))
        if last + ln > end: new.append((end, (ld, la + end - last, last + ln - end)))
        self.starts[i:j], self.parts[i:j] = [s for s, _ in new], [p for _, p in new]; self.size = max(self.size, end)

    def read(self, at, n):
        n = min(n, self.size - at)
        if n <= 0: return b""
        i = bisect.bisect_right(self.starts, at) - 1; data, a, length = self.parts[i]; skip = at - self.starts[i]
        if skip + n <= length: return bytes(data[a + skip:a + skip + n])
        out = []
        while n: k = min(n, length - skip); out.append(data[a + skip:a + skip + k]); n -= k; i += 1; skip = 0; data, a, length = self.parts[i] if n else (b"", 0, 0)
        return b"".join(out)

    def __bytes__(self): return self.read(0, self.size)


class Failed(Exception): pass


class Camera:
    """the program and everything around it"""
    CODE, STACK, HEAP, DATA, BUFFER, PAGE = 0x10000, 0x200000, 0x1000000, 0x4000000, 0x6000000, 0x1000

    def __init__(self, image, strict=False):
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_ARM); size = len(image) + 0x1FFF & ~0xFFF
        u.mem_map(self.CODE, size); u.mem_write(self.CODE, image); u.mem_map(self.STACK - 0x4000, 0x4000); u.mem_map(self.BUFFER, 0x200000)
        self.box, self.start, self.end, *functions = struct.unpack_from("<%dI" % (len(NAMES) + 3), image); self.functions = dict(zip(NAMES, functions))
        self.traps = [self.open, self.read, self.write, self.seek, self.tell, self.size, self.reserve, self.sync, self.close, self.remove, self.alloc, self.free, lambda *_: int(self.ms)]
        self.titles = "open read write seek tell size reserve sync close remove alloc free now".split()
        self.films, self.handles, self.blocks, self.spare, self.next_handle, self.next_block = {}, {}, {}, {}, 0x100, self.HEAP          # memory at address 0 does not exist, so using a 0 as a pointer ends the test
        u.mem_write(self.STACK - 0x4000, b"\xA5" * 0x4000); u.reg_write(UC_ARM_REG_SP, self.STACK - 16); self.ms, self.room, self.pictures, self.good = 0.0, 1 << 40, [], 0; self.strict = strict
        self.fail = lambda name: 0; self.partly = False; self.watch = None; self.most = 100000                        # most: so many calls of file functions are allowed for one call of the service
        self.bad = 0, 0; self.refused = 0           # from here to there the card cannot be read any more; how often the card has refused something during one call of the service
        self.clear(); u.hook_add(UC_HOOK_INTR, self.trap)
        if strict: u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.aligned)

    def clear(self): self.count = dict.fromkeys(self.titles, 0); self.bytes_read = self.bytes_written = 0; self.uneven = []

    def aligned(self, u, kind, a, size, v, _):
        if a & size - 1: raise Failed("access to %X with %d bytes at %X" % (a, size, u.reg_read(UC_ARM_REG_PC)))

    def load(self, pictures):
        """puts pictures (or sound) into memory that the program can only read; returns their addresses"""
        out = []
        for p in pictures:
            a = self.pictures[-1][0] + len(self.pictures[-1][1]) + 63 & ~31 if self.pictures else self.DATA
            self.pictures.append((a, bytes(p))); out.append(a)
        self.addresses = [a for a, _ in self.pictures]; end = out[-1] + len(pictures[-1]); size = end - self.DATA + 0x1FFF & ~0xFFF
        try: self.u.mem_unmap(self.DATA, self.loaded)
        except AttributeError: pass
        self.loaded = size; self.u.mem_map(self.DATA, size, UC_PROT_ALL)
        for a, p in self.pictures: self.u.mem_write(a, p)
        self.u.mem_protect(self.DATA, size, UC_PROT_READ); return out

    # ---- calling the program
    def call(self, name, *args):
        u = self.u; self.patience = self.most; self.refused = 0; u.mem_write(self.box, struct.pack("<4I", *args, *(0,) * (3 - len(args)), self.functions[name]))
        try: u.emu_start(self.start, self.end)
        except UcError as e: raise Failed("%s in avi_%s at %X, lr %X" % (e, name, u.reg_read(UC_ARM_REG_PC), u.reg_read(UC_ARM_REG_LR))) from None
        assert self.refused <= 3, "avi_%s asks a card %d times that takes a second to say no" % (name, self.refused)
        return struct.unpack("<i", u.mem_read(self.box, 4))[0]

    def trap(self, u, number, _):
        what, a, b, c = struct.unpack("<4I", u.mem_read(self.box, 16))
        if number != 2: raise Failed("exception %d at %X, lr %X" % (number, u.reg_read(UC_ARM_REG_PC), u.reg_read(UC_ARM_REG_LR)))
        name = self.titles[what]; self.count[name] += 1; self.patience -= 1
        if self.patience < 0: raise Failed("too many calls of file functions, this does not end")
        r = self.fail(name) if name not in ("tell", "size", "free", "now") else 0
        if r and name == "close": self.traps[what](a, b, c)                 # also a close that fails gives the memory back
        if r and name == "write" and self.partly: f = self.handles[a]; f[0].write(f[1], bytes(u.mem_read(b, c))[:random.randrange(c)])
        if name == "alloc" and r: r = 0
        elif not r: r = self.traps[what](a, b, c)
        self.refused += r < 0 and name in ("read", "write", "seek", "sync", "reserve")
        if self.watch: self.watch(name)
        u.mem_write(self.box + 16, struct.pack("<I", r & 0xFFFFFFFF))

    def text(self, a): return bytes(self.u.mem_read(a, 64)).split(b"\0")[0].decode()

    def used_stack(self):
        d = bytes(self.u.mem_read(self.STACK - 0x4000, 0x4000 - 16)); return len(d) - next((i for i in range(0, len(d), 4) if d[i:i + 4] != b"\xA5" * 4), len(d))

    # ---- memory: every block ends just before a page that does not exist. New memory is full of A5, and what was given back has to stay like this (or it does not exist any more: strict)
    def alloc(self, n, *_):
        n = n + 31 & ~31; spare = self.spare.setdefault(n, [])
        if spare: p, a, pages = spare.pop(); assert bytes(self.u.mem_read(a, pages)) == b"\xA5" * pages, "written after it was given back"
        else: pages = n + self.PAGE - 1 & -self.PAGE; a = self.next_block; self.next_block += pages + self.PAGE; self.u.mem_map(a, pages); self.u.mem_write(a, b"\xA5" * pages); p = a + pages - n
        self.blocks[p] = a, pages, n; return p

    def free(self, p, *_):
        if not p: return 0
        a, pages, n = self.blocks.pop(p); assert bytes(self.u.mem_read(a, p - a)) == b"\xA5" * (p - a), "written in front of a block"
        if self.strict: self.u.mem_unmap(a, pages)
        else: self.u.mem_write(p, b"\xA5" * n); self.spare[n].append((p, a, pages))
        return 0

    # ---- files
    def open(self, out, path, mode):
        path = self.text(path)
        if path not in self.films:
            if not mode & 4: return NOT_THERE
            self.films[path] = Film()
        if mode & 8: self.films[path] = Film()
        h = self.next_handle; self.next_handle += 4; self.handles[h] = [self.films[path], 0, mode, path]; self.u.mem_write(out, struct.pack("<I", h)); return 0

    def read(self, h, to, n):
        f = self.handles[h]; assert f[2] & 1; assert n < 512 or not to & 3, "large pieces can only be read to a multiple of 4"
        if f[1] < self.bad[1] and f[1] + n > self.bad[0]: return HARDWARE
        d = f[0].read(f[1], n); f[1] += len(d); self.u.mem_write(to, d); self.bytes_read += len(d); return len(d)

    def write(self, h, start, n):
        f = self.handles[h]; assert f[2] & 2, "written to a file that is only open for reading"; film, at = f[0], f[1]
        if at + n > film.size and sum(x.size for x in self.films.values()) - film.size + at + n > self.room:
            if self.partly: film.write(at, bytes(max(0, min(n, self.room - at))))
            return FULL
        if (at | n) & 511: self.uneven.append((at, n))
        i = bisect.bisect_right(self.addresses, start) - 1 if self.pictures and start >= self.DATA else -1
        if i >= 0 and start + n <= self.pictures[i][0] + len(self.pictures[i][1]): self.store(film, at, self.pictures[i][1], start - self.pictures[i][0], n)
        else: self.store(film, at, bytes(self.u.mem_read(start, n)), 0, n)
        f[1] += n; self.bytes_written += n; return n

    def store(self, film, at, data, start, n): film.write(at, data, start, n); self.good = max(self.good, at + n)          # good: so far everything has been written without an error

    def seek(self, h, at, _):
        f = self.handles[h]
        if at > f[0].size:
            if not f[2] & 2: return BAD_DATA
            if at > self.room: return FULL
            f[0].write(at, b"")
        f[1] = at; return 0

    def tell(self, h, *_): return self.handles[h][1]
    def size(self, h, *_): return self.handles[h][0].size
    def reserve(self, h, n, _): return 0 if sum(f.size for f in self.films.values()) + n <= self.room else FULL
    def sync(self, h, *_): self.handles[h]; return 0
    def close(self, h, *_): del self.handles[h]; return 0
    def remove(self, path, *_): return 0 if self.films.pop(self.text(path), None) else NOT_THERE

    # ---- the functions of the service
    def put(self, data): self.u.mem_write(self.BUFFER, data); return self.BUFFER

    def create(self, width=640, height=480, rate=22050, reserve=0, path="C:/A.AVI"):
        self.put(struct.pack("<4I", width, height, rate, reserve) + bytes(16) + path.encode() + b"\0"); self.good = 0
        r = self.call("create", self.BUFFER + 16, self.BUFFER + 32, self.BUFFER); self.film = self.word(16); return r

    def word(self, o): return struct.unpack("<I", self.u.mem_read(self.BUFFER + o, 4))[0]
    def add_sound(self, data): return self.call("add_sound", self.film, self.put(data), len(data) // 2)
    def picture(self, i): return self.call("add_picture", self.film, self.pictures[i][0], len(self.pictures[i][1]))
    def finish(self, ms): return self.call("finish", self.film, int(ms))
    def repair(self, path="C:/A.AVI"): return self.call("repair", self.put(path.encode() + b"\0"))

    def play(self, path="C:/A.AVI"):
        """opens a film; returns the error or its values"""
        self.put(bytes(64) + path.encode() + b"\0"); r = self.call("open", self.BUFFER, self.BUFFER + 64, self.BUFFER + 16); self.film = self.word(0)
        return r if r < 0 else dict(zip("width height pictures ms us rate channels bits".split(), struct.unpack("<8I", self.u.mem_read(self.BUFFER + 16, 32))))

    def next(self): k = self.call("next", self.film, self.BUFFER); return k, self.word(0)
    def take(self, n): r = self.call("take", self.film, self.BUFFER + 16, n); return bytes(self.u.mem_read(self.BUFFER + 16, r)) if r >= 0 else r
    def stop(self): self.call("close", self.film)

    def pieces(self, take=True, most=1 << 30):
        """plays to the end"""
        out = []
        while len(out) < most:
            k, n = self.next()
            if k == END: break
            out.append((k, self.take(n) if take else n))
        return out

    def off(self):
        """the power is gone: memory and open files with it"""
        for p in list(self.blocks): self.free(p)
        self.handles.clear()

    def nothing_left(self):
        assert not self.blocks and not self.handles, "memory or files not given back: %s %s" % (self.blocks, self.handles); n = 0x4000 - 16 - 1024
        assert bytes(self.u.mem_read(self.STACK - 0x4000, n)) == b"\xA5" * n, "more than 1 KB of stack"


def strict(film, clean=1 << 32):
    """Reads a film as the description of the format demands it: every size, all filling, every entry of the index, every number of the header. Returns the numbers and the pieces (kind, place of the data, bytes).
    Behind the place "clean" there is what a power failure has left: a filling byte can have any value there, and pieces with unknown names are possible"""
    r = film.read; word = lambda at: struct.unpack("<I", r(at, 4))[0]
    def inside(at, end, what):
        """the pieces of a list have to fill it exactly"""
        while at < end:
            name, n = struct.unpack("<4sI", r(at, 8)); assert at + 8 + even(n) <= end, "%s in %s at %d is too long" % (name, what, at)
            if n & 1 and at + 8 + n < clean: assert r(at + 8 + n, 1) == b"\0", "filling byte at %d" % (at + 8 + n)
            yield name, at + 8, n
            at += 8 + even(n)
        assert at == end, what
    size = film.size & ~1                                       # a failed write can leave an odd size, the last byte is then not used
    assert r(0, 4) == b"RIFF" and r(8, 4) == b"AVI " and word(4) == size - 8, ("size of RIFF", word(4), film.size)
    top = [(n if n != b"LIST" else r(at, 4), at, size) for n, at, size in inside(12, size, "RIFF")]; assert [n for n, _, _ in top if n != b"JUNK"] == [b"hdrl", b"movi", b"idx1"], top
    lists = {n: (at, size) for n, at, size in top}; at, n = lists[b"hdrl"]; head = list(inside(at + 4, at + n, "hdrl")); assert head[0][0] == b"avih" and head[0][2] == 56
    us, speed, _, flags, frames, initial, streams, largest, width, height = struct.unpack("<10I", r(head[0][1], 40)); assert flags & 0x10 and not initial and 1 <= streams <= 2
    strl = [list(inside(at + 4, at + n, "strl")) for name, at, n in head[1:] if name == b"LIST" and r(at, 4) == b"strl"]; assert len(strl) == streams == len(head) - 1
    v = dict(us=us, frames=frames, width=width, height=height, rate=0, samples=0, largest=largest)
    for i, s in enumerate(strl):
        assert [n for n, _, _ in s[:2]] == [b"strh", b"strf"]; h = struct.unpack("<4s4sIHHIIIIIIIIhhhh", r(s[0][1], 56)); f = r(s[1][1], s[1][2])
        if i == 0:
            assert h[:2] == (b"vids", b"MJPG") and h[8] == 0 and h[9] == frames and h[13:] == (0, 0, width, height) and abs(h[6] * 1e6 / h[7] - us) <= 0.5, h; v["largest_picture"] = h[10]
            assert struct.unpack("<IiiHH4sI", f[:24]) == (40, width, height, 1, 24, b"MJPG", width * height * 3)
        else:
            tag, channels, rate, average, block, bits = struct.unpack("<HHIIHH", f[:16]); assert (tag, channels, bits, block, average) == (1, 1, 16, 2, rate * 2)
            assert h[0] == b"auds" and h[7] / h[6] == rate and h[12] == 2; v.update(rate=rate, samples=h[9], largest_sound=h[10])
    at, n = lists[b"movi"]; movi = at; pieces = [(name, a - 8, size) for name, a, size in inside(at + 4, at + n, "movi")]; assert at + n == lists[b"idx1"][0] - 8, "the index does not follow at once"
    kinds = {b"00dc": PICTURE, b"01wb": SOUND}; assert {n for n, at, _ in pieces if at < clean} <= {b"JUNK", *kinds}; real = [p for p in pieces if p[0] in kinds]
    at, n = lists[b"idx1"]; assert n == 16 * len(real) and at + n == size, ("index", n, len(real))
    entries = list(struct.iter_unpack("<4sIII", r(at, n))); assert [(name, a + movi, size) for name, _, a, size in entries] == real, "the index does not fit"
    assert all(f == (0x10 if size else 0) for _, f, _, size in entries)
    sizes = {k: [size for name, _, size in real if kinds[name] == k] for k in (PICTURE, SOUND)}
    assert len(sizes[PICTURE]) == frames and max(sizes[PICTURE], default=0) == v["largest_picture"] and largest == max([size for _, _, size in real], default=0)
    if v["rate"]: assert sum(sizes[SOUND]) // 2 == v["samples"] and max(sizes[SOUND], default=0) == v["largest_sound"] and all(not n & 1 for name, at, n in real if at < clean and kinds[name] == SOUND)
    else: assert not sizes[SOUND]
    return v, [(kinds[name], a + 8, size) for name, a, size in real]


def heads(film):
    """the pieces of a film of ours that has not been finished, from head to head, as far as they are complete"""
    at, out = 504, []
    while at + 8 <= film.size:
        name, n = struct.unpack("<4sI", film.read(at, 8))
        if name not in (b"00dc", b"01wb", b"JUNK") or at + 8 + n > film.size: break
        if name != b"JUNK": out.append((PICTURE if name == b"00dc" else SOUND, at + 8, n))
        at += 8 + even(n)
    return out


def content(film, pieces): return [(k, film.read(at, n)) for k, at, n in pieces]
def pictures_of(pieces): return [d for k, d in pieces if k == PICTURE]
def sound_of(pieces): return b"".join(d for k, d in pieces if k == SOUND)


def jpeg(width, height, seed, quality=80):
    """a small picture with some content; every seed gives another size"""
    r = random.Random(seed); w, h = width // r.choice((4, 8, 16)), height // 8; im = Image.frombytes("L", (w, h), r.randbytes(w * h)).resize((width, height)); out = io.BytesIO()
    Image.merge("RGB", (im, im.transpose(Image.Transpose.FLIP_TOP_BOTTOM), im.transpose(Image.Transpose.FLIP_LEFT_RIGHT))).save(out, "JPEG", quality=quality); return out.getvalue()


def record(c, n, rate=22050, sync=0, ms=None, choose=None, sound=None, finish=True):
    """records n pictures with their sound. Returns what the film has to contain: the pictures and for each of them the bytes of sound before it, and the whole sound"""
    r = random; assert c.create(rate=rate, width=r.randrange(1, 2000), height=r.randrange(1, 2000)) == 0; want, all_sound = [], bytearray(); c.uneven.clear()
    for i in range(n):
        k = choose() if choose else r.randrange(len(c.pictures)); assert c.picture(k) == 0; want.append((c.pictures[k][1], len(all_sound)))
        for size in sound() if sound else [rate // 25 * 2]:
            d = r.randbytes(size); assert c.add_sound(d) == 0
            if rate: all_sound += d
        if sync and r.randrange(sync) == 0: assert c.call("sync", c.film) == 0
    if finish: assert c.finish(n * 40 if ms is None else ms) == 0; c.nothing_left()
    assert len(c.uneven) <= finish and all(at & 511 == 0 for at, _ in c.uneven), ("only the very last write may not consist of whole sectors", c.uneven); return want, bytes(all_sound)


def same(film, want, sound):
    """is this in the film, in this order?"""
    v, pieces = strict(film); at, got = 0, []
    for k, place, n in pieces:
        if k == PICTURE: got.append((film.read(place, n), at))
        else: at += n
    assert got == want and sound_of(content(film, pieces)) == sound; assert not pieces or pieces[0][1] == 512, "the first piece has to come behind the word movi at once"; return v, pieces


GALLERY = [jpeg(160, 120, i) for i in range(12)] + [random.Random(n).randbytes(n) for n in (0, 0, 1, 2, 77, 503, 504, 505, 511, 512, 4087, 4095, 4096, 4097, 4600, 5120, 16384, 33333, 65535, 100001)]


def jumps(c, pieces, us, times):
    """jumps have to lead to exactly the right picture, and the film has to go on there; an empty picture means the one before"""
    where = [i for i, (k, _) in enumerate(pieces) if k == PICTURE]
    for ms in times:
        n = min((ms * 1000 + 999) // us, len(where) - 1); m = next((i for i in range(n, -1, -1) if pieces[where[i]][1]), None); r = c.call("jump", c.film, ms)
        if m is None: m = r * 1000 // us                       # only empty ones before: any of them will do
        assert r == m * us // 1000 == c.call("time", c.film), (ms, n, m, r)
        for k, d in pieces[where[m]:where[m] + 3]: assert c.next() == (k, len(d)); assert c.take(len(d)) == d


def record_part():
    random.seed(1)
    for title, image, strict_memory, films in (("", build(), False, 60), (", every access checked", build(*CHECKS), True, 6)):          # the second one is slow, so there it gets only short pieces of sound
        c = Camera(image, strict_memory); c.load(GALLERY); pictures = worst = 0
        for i in range(films):
            rate = random.choice((0, 8000, 22050, 48000)); sizes = random.choice(([rate // 25 * 2], [0], [2], [1000, 3], [16384], [40000, 7000], None)); few = random.random() < 0.3
            n = random.choice((1, 2, 5, 30, 120)); want, sound = record(c, n, rate, random.choice((0, 0, 1, 10)), random.randrange(n, 100 * n + 2), (lambda: random.randrange(12, 23)) if few else None,
                                 lambda: [min(x, 3000 if strict_memory else x) & ~1 for x in (sizes if sizes is not None else [random.randrange(9000) for _ in range(random.randrange(4))])])
            v, pieces = same(c.films["C:/A.AVI"], want, sound); info = c.play(); pictures += len(want)
            assert (info["width"], info["height"], info["pictures"], info["rate"], info["us"]) == (v["width"], v["height"], len(want), rate, v["us"]) and info["ms"] == len(want) * v["us"] // 1000
            p = content(c.films["C:/A.AVI"], pieces); assert c.pieces() == p; assert c.next()[0] == END; jumps(c, p, v["us"], [0, info["ms"], 1 << 31] + [random.randrange(info["ms"] + 50) for _ in range(20)]); c.stop(); c.nothing_left()
        worst = c.used_stack(); assert worst <= 1024, worst
        print("%d films with %d pictures: strict reading, playing and jumping give exactly what was recorded, %d bytes of stack%s" % (films, pictures, worst, title))
    c = Camera(image); c.load([random.randbytes(n) for n in (4000, 5001, *range(0, 514, 2))])
    for before, after in (((), ("sync",)), ((), (1, "sync")), ((0, 0, 0, 0), ("sound", "sync"))):         # a sync, a large picture or, near the end of the buffer, sound comes when the last sector is full up to any place
        assert c.create(rate=8000) == 0; want, sound = [], b""
        for x in [x for k in range(2, len(c.pictures)) for x in (*before, k, *after)]:
            if x == "sync": assert c.call("sync", c.film) == 0                        # afterwards the buffer is empty
            elif x == "sound": d = random.randbytes(640); assert c.add_sound(d) == 0; sound += d
            else: assert c.picture(x) == 0; want.append((c.pictures[x][1], len(sound)))
        assert c.finish(len(want) * 40) == 0; c.nothing_left(); same(c.films["C:/A.AVI"], want, sound)
    print("the buffer can be full up to any place when a sync, a large picture or sound comes")


def large_pictures(low, high, n=40): r = random.Random(low); return [b"\xFF\xD8" + r.randbytes(r.randrange(low, high)) for _ in range(n)]


def film_of(c, seconds, rate, sync=5, limit=None):
    """a long film as the camera makes it: 25 pictures per second, each followed by its sound, a sync every few seconds. Returns the number of pictures"""
    d = c.put(random.randbytes(rate // 25 * 2)); assert c.create(rate=rate, reserve=LIMIT) == 0; c.put(random.randbytes(rate // 25 * 2)); c.clear(); n = len(c.pictures); call, film, size = c.call, c.film, rate // 25
    for i in range(seconds * 25):
        a, p = c.pictures[i * 7 % n]; r = call("add_picture", film, a, len(p)) or call("add_sound", film, d, size)
        if r: assert limit and r == FULL; return i
        c.ms += 40
        if i % (sync * 25) == sync * 25 - 1: assert call("sync", film) == 0
    return seconds * 25


def cost(c): return "%d writes, %d reads, %d seeks, %d syncs, %.1f MB" % (*(c.count[k] for k in ("write", "read", "seek", "sync")), (c.bytes_read + c.bytes_written) / 1e6)


def long_part():
    random.seed(2); c = Camera(build()); c.load(large_pictures(20000, 60000)); n = film_of(c, 1800, 22050); film = c.films["C:/A.AVI"]
    assert not c.uneven, "a write that does not consist of whole sectors"; w, k = c.count, 1800; largest = sum(n for _, _, n in c.blocks.values())
    print("30 minutes, %d pictures, %.2f GB: %.1f writes, %.1f seeks, %.1f syncs per second, %.0f KB on average; %d bytes of memory" % (n, film.size / 1e9, w["write"] / k, w["seek"] / k, w["sync"] / k, c.bytes_written / w["write"] / 1000, largest))
    assert w["write"] <= 51 * k and w["seek"] <= 0.5 * k and w["read"] == 0 and largest <= 40 * 1024
    size = c.call("size", c.film); c.clear(); assert c.finish(1800000) == 0; c.nothing_left(); print("    finishing it:", cost(c)); assert film.size <= size, (film.size, size)
    v, pieces = strict(film); assert v["frames"] == n and v["us"] == 40000 and v["samples"] == n * 882
    c.clear(); info = c.play(); print("    opening it:", cost(c)); assert info["ms"] == 1800000
    for title, ms in (("first jump to the end", 1790000), ("jump to the middle", 900000), ("jump to a place near by", 905000)): c.clear(); assert c.call("jump", c.film, ms) == ms; print("    %s: %s" % (title, cost(c))); assert c.count["read"] < 100
    c.clear(); p = c.pieces(most=500); print("    playing 10 seconds:", cost(c)); assert c.count["read"] <= 2.1 * 250
    first = 905000 // 40 * 2; assert p == content(film, pieces[first:first + 500]); c.stop(); c.nothing_left()


def gigabyte_part():
    random.seed(12); c = Camera(build()); c.load(large_pictures(90000, 120000)); film_of(c, 410, 22050); film = c.films["C:/A.AVI"]; c.off(); film.write(film.size, random.randbytes(300)); n = heads(film); assert film.size > 1 << 30
    for title, f in (("", film.copy()), (" of another camera", film.copy())):
        if title: f.write(f.read(0, 512).index(b"VPF1"), b"none")                                                        # without our own notes in it, every head has to be read
        c.films["C:/A.AVI"] = f; c.clear(); assert c.repair() == 0; c.nothing_left(); print("repairing %.2f GB%s with %d pieces after a power failure: %s" % (f.size / 1e9, title, len(n), cost(c)))
        assert strict(f)[1] == n; assert c.count["read"] <= (1.1 * len(n) if title else 600)


def repaired(c, film, expected, clean=None):
    """Repairs a film. Afterwards it has to contain exactly these pieces at their old places or, if there is no picture among them, it has to be unchanged. clean: after a power failure there can be
    more pieces behind this place, some of them damaged"""
    c.films["C:/B.AVI"] = film; before = content(film, expected); old = bytes(film); r = c.repair("C:/B.AVI"); c.nothing_left()
    if not any(k == PICTURE for k, _, _ in expected) and (r or clean is None): assert r == BAD_DATA and bytes(film) == old, r; return
    assert r == 0, r; v, pieces = strict(film, 1 << 32 if clean is None else clean); more = clean is not None
    assert pieces == expected or more and pieces[:len(expected)] == expected, (len(pieces), len(expected)); assert content(film, expected) == before
    if v["samples"]: assert abs(v["us"] * v["frames"] - v["samples"] * 1e6 / v["rate"]) <= v["frames"] / 2 + 1001, "pictures and sound do not have the same length"
    index = film.size - 16 * len(pieces) - 8; at = after = pieces[-1][1] + even(pieces[-1][2])
    while after < index: at, after = after, after + 8 + even(struct.unpack("<I", film.read(after + 4, 4))[0])          # to the last filling, which covers everything up to the index
    start = max(len(old), at + 8); assert not film.read(start, index - start).strip(b"\0"), "something from the memory has got into the film"
    c.clear(); assert c.repair("C:/B.AVI") == 0 and not c.count["write"], "it was fine already"; return v, pieces


def cut_part():
    random.seed(3); c = Camera(build(*CHECKS)); c.load(GALLERY); cuts = 0
    for finished, rate, sync, small in ((0, 22050, 3, 0), (1, 22050, 0, 0), (0, 0, 5, 1), (1, 8000, 4, 1), (0, 48000, 0, 0)):
        want, sound = record(c, 14, rate, sync, None, (lambda: random.randrange(12, 23)) if small else None, finish=finished); film = c.films["C:/A.AVI"]
        if not finished: c.off()
        pieces = heads(film); last = [at - 8 for _, at, _ in pieces[-4:]]; places = set(random.sample(range(film.size), 60)) | {n for at in last for n in range(at - 2, at + 11)}
        if finished: places |= set(range(film.size - 16 * len(pieces) - 12, film.size, 1 if small else 5))
        if cuts == 0: places |= set(range(560))
        for n in sorted(places | {film.size}):
            f = film.cut(n); expected = [p for p in pieces if p[1] + p[2] <= n]; cuts += 1
            c.films["C:/B.AVI"] = f; info = c.play("C:/B.AVI")
            if n < 504: assert info == BAD_DATA, (n, info)
            else:                                               # without repairing it: everything that is complete can be played, and jumping works, too
                p = content(f, expected); assert c.pieces() == p, n; c.stop(); info = c.play("C:/B.AVI"); there = len(pictures_of(p)); last = min(info["pictures"] or there, there) - 1          # no jump goes farther than the header says
                if any(pictures_of(p)): jumps(c, p, info["us"], [0, last * info["us"] // 1000] + [random.randrange(last * info["us"] // 1000 + 1) for _ in range(3)])
                c.stop()
            c.nothing_left(); repaired(c, f, expected)
            if n % 9 == 0 and c.films["C:/B.AVI"].size > n: c.play("C:/B.AVI"); assert c.pieces() == content(f, expected); jumps(c, content(f, expected), strict(f)[0]["us"], [0, 1 << 30, random.randrange(600)]); c.stop()
    print("%d films cut off at any byte: everything that is complete can be played, and after repairing it is all in the index" % cuts)


class Card(Camera):
    """also knows what is left of a film when the power fails: what was there at the last sync, and some of what has been written since then"""
    base, log = Film(), []
    def store(self, film, at, data, start, n): self.log.append((at, data, start, n)); super().store(film, at, data, start, n)
    def sync(self, h, *_): self.base, self.log = self.handles[h][0].copy(), []; return 0
    def begin(self, film): self.base, self.log = film.copy(), []

    def left(self, old, now):
        """old: what lay at this place of the card before; now: size of the file at this moment. The folder knows the size of the last sync or a later one"""
        f = self.base.copy(); size = f.size if random.random() < 0.6 else random.randrange(f.size, max(f.size, now) + 1); log = self.log; chance = random.random()
        if size > f.size: f.write(f.size, old.read(f.size, size - f.size).ljust(size - f.size, b"\xFF"))
        for at, data, start, n in log if chance < 0.4 else log[:random.randrange(len(log) + 1)] if chance < 0.9 else [w for w in log if random.random() < 0.5]:      # all of them, the first ones or any
            if chance > 0.4 and random.random() < 0.1: n = min(n, random.randrange(0, n + 512, 512))                                                                # and this one only in part
            if at < f.size: f.write(at, data, start, min(n, f.size - at))
        return f


def power_part():
    random.seed(4); c = Card(build(*CHECKS)); c.load(GALLERY); shots = []; done = 0
    record(c, 60, 22050); used = c.films["C:/A.AVI"]; olds = [used, Film(bytes(used.size)), Film(random.randbytes(used.size))]
    def moment(name):
        if name in ("write", "sync", "seek", "close") and random.random() < 0.5: shots.append((c.left(random.choice(olds), c.films[path].size), c.base))
    for i in range(24):
        c.begin(Film()); path = "C:/A.AVI"; c.watch = moment; record(c, random.choice((3, 30, 60)), random.choice((0, 8000, 22050)), random.choice((1, 4, 10))); c.watch = None
    for film, base in shots: done += 1; repaired(c, film, heads(base), base.size)
    print("%d power failures while recording: everything up to the last sync is there after repairing" % done)
    done = 0; shots.clear()
    for i in range(24):                                         # and the power fails while the film is being repaired
        record(c, 20, random.choice((0, 22050)), random.choice((0, 5)), finish=i % 2); c.off(); film = c.films["C:/A.AVI"]; film = film.cut(random.randrange(film.size // 3, film.size)); expected = heads(film)
        if not any(k == PICTURE for k, _, _ in expected): continue
        path = "C:/B.AVI"; c.begin(film); c.films[path] = film.copy(); c.watch = moment; assert c.repair(path) == 0; c.watch = None; pieces = strict(c.films[path])[1]; assert pieces == expected
        for f, base in shots: done += 1; repaired(c, f, expected, base.size)
        shots.clear()
    print("%d power failures while repairing: the next attempt succeeds" % done)


class Fault:
    """lets one call of a file function (or the memory) fail, or all of them from there on, as if the card had been pulled out"""
    def __init__(self, at, error, forever): self.left, self.error, self.forever, self.name = at, error, forever, None
    def __call__(self, name):
        self.left -= 1
        if self.left >= 0 or self.left < -1 and (not self.forever or name == "alloc"): return 0
        self.name = self.name or name; return self.error


def attempt(c, seed, pictures, sizes, rate, sync):
    """Always the same recording, whatever fails. Returns the pieces that were accepted, the first error (0 = none), and the result of avi_finish"""
    r = random.Random(seed); first = c.create(rate=rate, reserve=1 << 20); done = [(PICTURE, b""), (SOUND, b"")]; result = None; noise = r.randbytes(max(sizes) + 2)
    if first: return done, first, None
    def tell(e, kind, d):
        nonlocal first
        assert not first or e == first, "the first error has to stay"
        if e: first = e
        else: done.append((kind, d))
    for i in range(pictures):
        k = r.randrange(len(c.pictures)); tell(c.picture(k), PICTURE, c.pictures[k][1]); n = r.choice(sizes); d = noise[:n]; tell(c.add_sound(d), SOUND, d if rate else b"")
        if i % sync == sync - 1: tell(c.call("sync", c.film), None, b"")
    return done, first, c.finish((sum(k == PICTURE for k, _ in done) - 1) * 40)


def beginning(film, done, room):
    """a film that ended early has to contain what was recorded, up to a few pieces at the end; room: so many bytes may be missing"""
    v, pieces = strict(film); got = content(film, pieces); pics, sound = pictures_of(got), sound_of(got); all_pics, all_sound = pictures_of(done)[1:], sound_of(done)
    assert pics == all_pics[:len(pics)] and all_sound.startswith(sound), "something else than what was recorded"
    assert not pics or v["us"] == 40000, ("pictures are missing at the end, so the film has to be shorter", v["us"], len(pics), len(all_pics))
    lost = sum(map(len, all_pics[len(pics):])) + len(all_sound) - len(sound); assert lost <= room, (lost, room, len(pics), len(all_pics)); return lost


def hopeless(c, film, done):
    """is the first picture not on the card, or is there no room for an index behind it? An empty one is there as soon as something else has been written behind the first sector"""
    end = 512 + max(len(done[2][1]), 1) if len(done) > 2 else 1 << 40; return c.good < end or film.size < end + 4096 + 3 * 512 + 16


def fail_part():
    random.seed(5); c = Camera(build(*CHECKS)); tried = worst = early = 0; path = "C:/A.AVI"
    for title, gallery, pictures, sizes, rate, sync in (("large", GALLERY[:12] + GALLERY[-6:], 22, (1764, 800, 0, 20000), 22050, 6), ("tiny", [random.randbytes(n) for n in range(2, 60, 3)], 600, (2, 4, 6), 8000, 200)):
        c.pictures.clear(); c.load(gallery); c.fail = lambda name: 0; c.clear(); done, first, result = attempt(c, 7, pictures, sizes, rate, sync); assert (first, result) == (0, 0); c.nothing_left(); beginning(c.films[path], done, 0)
        calls = sum(c.count[k] for k in c.titles if k not in ("tell", "size", "free", "now")); largest = max(map(len, gallery)) + max(sizes)
        for at in range(calls):
            for error, forever in ((FULL, False), (HARDWARE, False), (NOT_THERE, True)):
                c.films.clear(); c.partly = random.random() < 0.5; c.fail = f = Fault(at, error, forever); done, first, result = attempt(c, 7, pictures, sizes, rate, sync); tried += 1
                c.fail = lambda name: 0; c.nothing_left(); film = c.films.get(path); assert f.name, "nothing has failed"
                if result is None:                              # avi_create gives up, except when there is only less room than it wanted
                    assert first == (NO_MEMORY if f.name == "alloc" else error) and (film is None or f.forever), (at, f.name, first); continue
                if forever or f.name == "close": assert result == error, (at, f.name, first, result)
                elif result: assert result == error and hopeless(c, film, done), (at, f.name, first, result)
                else: worst = max(worst, beginning(film, done, 0x4000 + 4096 + 3 * 512 + 16 * 2 * pictures + 2 * largest))
                if result: early += 1; pieces = heads(film); assert c.repair(path) == (0 if any(k == PICTURE for k, _, _ in pieces) else BAD_DATA) and (not c.repair(path) and strict(film)[1] == pieces or not pieces or all(k == SOUND for k, _, _ in pieces))
    print("%d recordings in each of which another call fails: no crash, nothing left in memory, a playable film with what was recorded (at most %d bytes less);" % (tried, worst))
    print("    %d of them with a card that was pulled out or did not even take the first picture: repairing them brings back all that is there" % early)


def full_part():
    random.seed(6); c = Camera(build(*CHECKS)); c.load(GALLERY); n = worst = tight = 0; path = "C:/A.AVI"
    for i in range(150):
        c.films.clear(); c.partly = random.random() < 0.5; c.room = random.choice((random.randrange(512, 20000), random.randrange(512, 1500000))); rate = random.choice((0, 22050, 48000))
        done, first, result = attempt(c, i, 100, (rate // 25 * 2, 0, 16384), rate, random.choice((3, 30))); c.nothing_left(); n += 1
        film = c.films[path]; assert first in (0, FULL) and film.size <= c.room, (c.room, first, film.size)
        if result: assert result == FULL and hopeless(c, film, done), (result, c.room, len(done)); tight += 1; c.room = 1 << 40; repaired(c, film, heads(film)); continue     # with room again, repairing brings back what is there
        worst = max(worst, beginning(film, done, 0x4000 + 4096 + 4 * 512 + 16 * len(done) + 2 * 100001)); assert c.repair() == (0 if strict(film)[1] else BAD_DATA)
    print("%d recordings until the card is full: a playable film with at most %d bytes less than what was recorded. %d more where not even one picture had room" % (n - tight, worst, tight))
    c = Camera(build(*CHECKS)); c.load([random.randbytes(n) for n in (20, 300, 77, 150)] + large_pictures(100000, 120000, 3)); tried = 0
    for ours in (True, False):                                  # a film that cannot be repaired must not change, however long it is: not a single byte is written before that is clear
        order = iter([0, 1, 2, 3] * 375 + [4, 5, 6] * 10); record(c, 1530, 8000, 0, None, lambda: next(order), lambda: [2], False); assert c.call("sync", c.film) == 0; c.off(); film = c.films[path]
        if not ours: film.write(film.read(0, 512).index(b"VPF1"), b"none")
        pieces = heads(film); need = 1024 + 16 * len(pieces); large = [at - 8 for _, at, n in pieces if n >= 100000]; assert len(pieces) == 3060 and film.size - large[1] > 0x180000, (len(pieces), film.size, len(large))
        for title, room, damage in (("no room", 0, 0), ("nearly no room", 5000, 0), ("too little room", need - 1, 0), ("a large damaged place", 1 << 30, 0x120000), ("enough room", need, 0)):
            c.films.clear(); c.films[path] = f = film.copy(); f.write(large[1], bytes(damage)); old = bytes(f); c.room = f.size + room; c.clear(); r = c.repair(); c.nothing_left(); tried += 1
            if title == "enough room": assert r == 0 and strict(f)[1] == pieces and f.size <= c.room; continue
            assert r == (BAD_DATA if damage else FULL) and not c.count["write"] and bytes(f) == old, (title, r, c.count["write"], f.size - len(old))
    print("%d repairs with too little room or a large damaged place: either it succeeds, or nothing at all has been written" % tried)


piece = lambda name, data: name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) & 1)
group = lambda name, *parts: piece(b"LIST", name + b"".join(parts))


def foreign(r, n, index=None):
    """A film as other cameras and programs make it; r decides about everything in which they differ. Returns the bytes, the pieces in their order, what avi_open has to say, and the places of all heads"""
    rate = r.choice((0, 8000, 11025, 44100)); channels, bits = r.choice((1, 2)), r.choice((8, 16)); block = channels * bits // 8; per = max(rate // 25, 1) * block; swap = rate and r.random() < 0.3
    v, a = (b"01", b"00") if swap else (b"00", b"01"); scale, speed = r.choice(((1, 25), (1, 30), (1001, 30000), (33333, 1000000), (100, 1500))); us = (scale * 1000000 + speed // 2) // speed
    width, height = r.randrange(1, 4000), r.randrange(1, 3000); rec, junk, late, count = r.random() < 0.3, r.random() < 0.4, r.random() < 0.3, r.random() < 0.8; index = r.choice((None, "movi", "file")) if index is None else index
    strange = lambda: r.choice((piece(b"JUNK", r.randbytes(r.randrange(700))), piece(b"abcd", r.randbytes(r.randrange(40))), piece(b"JUNK", b""), group(b"what", piece(b"ever", b"123")), piece(b"ix00", bytes(24))))
    entries, pieces, movi, places = [], [], bytearray(b"movi"), []
    def add(name, data): entries.append((name, 16, len(movi), len(data))); places.append(len(movi)); movi.extend(piece(name, data)); pieces.append((PICTURE if name[:2] == v else SOUND, data))
    for i in range(n):
        if junk and r.random() < 0.3: places.append(len(movi)); movi.extend(strange())
        if rec: start = len(movi); entries.append((b"rec ", 1, start, 0)); places.append(start); movi.extend(b"LIST\0\0\0\0rec ")
        if rate and late: add(a + b"wb", r.randbytes(per))
        add(v + (b"dc" if r.random() < 0.9 else b"db"), r.choice(GALLERY[:14]))
        if rate and not late and (i % 5 == 0 or r.random() < 0.8): add(a + b"wb", r.randbytes(per * r.randrange(1, 3)))
        if rec: movi[start + 4:start + 8] = struct.pack("<I", len(movi) - start - 8); entries[-1 - sum(e[2] > start for e in entries)] = b"rec ", 1, start, len(movi) - start - 8
    pictures = sum(k == PICTURE for k, _ in pieces); samples = sum(len(d) for k, d in pieces if k == SOUND) // block; size = r.choice((56, 48))
    avih = piece(b"avih", struct.pack("<14I", r.choice((us, 0)), 1000000, 0, 0x110 if index else 0, pictures if count or r.random() < 0.5 else 0, 0, 2 if rate else 1, 200000, width, height, 0, 0, 0, 0))
    strh = lambda kind, handler, *x: piece(b"strh", struct.pack("<4s4s12I", kind, handler, 0, 0, 0, *x, 0, 0)[:size].ljust(size, b"\0"))
    more = lambda: b"".join(x for x in (piece(b"strn", b"Video\0" + r.randbytes(r.randrange(9))), piece(b"strd", r.randbytes(r.randrange(60))), piece(b"JUNK", bytes(r.randrange(200)))) if r.random() < 0.3)
    jpg = r.choice((b"MJPG", b"mjpg", b"JPEG")); video = struct.pack("<IiiHH4sIIIII", 40, width, r.choice((1, 1, -1)) * height, 1, 24, r.choice((jpg, b"MJPG")), width * height * 3, 0, 0, 0, 0) + bytes(r.choice((0, 0, 4, 1030)))
    streams = [group(b"strl", strh(b"vids", jpg, scale, speed, 0, pictures if count else 0, 200000, 0xFFFFFFFF, 0), piece(b"strf", video), more())]
    if rate: streams.insert(0 if swap else 1, group(b"strl", strh(b"auds", r.choice((bytes(4), b"\1\0\0\0")), 1, rate, 0, samples, per, 0, block), piece(b"strf", struct.pack("<HHIIHH", 1, channels, rate, rate * block, block, bits) + bytes(r.choice((0, 2, 4)))), more()))
    head = b"RIFF\0\0\0\0AVI " + group(b"hdrl", avih, *streams, *([group(b"odml", piece(b"dmlh", struct.pack("<I", pictures) + bytes(244)))] if r.random() < 0.2 else []))
    if r.random() < 0.3: head += group(b"INFO", piece(b"ISFT", b"some camera"))
    if r.random() < 0.5: head += piece(b"JUNK", bytes((-len(head) - 20) % r.choice((512, 2048))))
    start = len(head) + 8; film = bytearray(head + b"LIST" + struct.pack("<I", len(movi)) + movi); end = len(film)
    if index: film += (group(b"INFO", piece(b"ICMT", b"hello")) if r.random() < 0.1 else b"") + piece(b"idx1", b"".join(struct.pack("<4sIII", name, f, at + (start if index == "file" else 0), n) for name, f, at, n in entries))
    film[4:8] = struct.pack("<I", len(film) - 8); known = pictures if count else struct.unpack("<I", avih[24:28])[0]
    if r.random() < 0.2: film += r.randbytes(r.randrange(600))
    info = dict(width=width, height=height, pictures=known, ms=known * us // 1000, us=us, rate=rate, channels=channels if rate else 0, bits=bits if rate else 0); return bytes(film), pieces, info, [start + p for p in places], start, end


def loose(film):
    """checks the structure of a repaired film of any kind, also lists inside of lists. Returns the names, places and sizes of all pieces"""
    r = film.read; out = []; movi = 0
    def go(at, end, deep):
        nonlocal movi
        while at < end:
            name, n = struct.unpack("<4sI", r(at, 8)); assert at + 8 + n <= end, "%s at %d is too long" % (name, at)
            if name == b"LIST" and r(at + 8, 4) in (b"hdrl", b"strl", b"movi", b"rec "):
                if r(at + 8, 4) == b"movi": movi = at + 8
                go(at + 12, at + 8 + n, deep + 1)
            else: out.append((name, at, n))
            at += 8 + even(n)
    assert struct.unpack("<I", r(4, 4))[0] == film.size - 8; go(12, film.size, 0); index = [(at, n) for name, at, n in out if name == b"idx1"]; assert len(index) == 1 and out[-1][0] == b"idx1"
    streams = [(struct.unpack("<4s11I", r(at + 8, 48)), r(at + even(n) + 16, 24)) for name, at, n in out if name == b"strh"]; names = [b"%02d" % i + x for i, (h, _) in enumerate(streams) for x in ((b"wb",) if h[0] == b"auds" else (b"dc", b"db"))]
    at, n = index[0]; entries = [(name, a + movi, size) for name, _, a, size in struct.iter_unpack("<4sIII", r(at + 8, n))]; real = [p for p in out if p[1] > movi and p[0] in names]; assert entries == real, "the index does not fit"
    sizes = {kind: [n for name, _, n in real if (name[2:] == b"wb") == (kind == b"auds")] for kind in (b"vids", b"auds")}
    for h, f in streams: assert h[8] == (len(sizes[h[0]]) if h[0] == b"vids" else sum(sizes[h[0]]) // struct.unpack("<H", f[12:14])[0]) and h[9] == max(sizes[h[0]], default=0), ("numbers of a stream", h)
    avih = struct.unpack("<10I", r(next(at for name, at, n in out if name == b"avih") + 8, 40)); assert avih[3] & 16 and avih[4] == len(sizes[b"vids"]) and avih[7] == max(n for _, _, n in real)
    scale, speed = next(h[5:7] for h, _ in streams if h[0] == b"vids"); assert speed and abs(scale * 1e6 / speed - avih[0]) <= 0.5, ("two different rates", scale, speed, avih[0]); return real


def chain(film, movi):
    """Goes from head to head through a repaired film of any kind and into every list, up to the index: that has to name exactly the pieces which are found like this. Returns their content.
    Where no head follows, the next one has to be less than 8 bytes away: such a gap has no room for a head of its own, every larger one must have been covered. If damage has moved a piece to
    an odd place, the last filling ends one byte behind the index"""
    r = film.read; index = movi + struct.unpack("<I", r(movi - 4, 4))[0]; name, n = struct.unpack("<4sI", r(index, 8)); assert name == b"idx1"
    entries = [(movi + at, n) for _, _, at, n in struct.iter_unpack("<4sIII", r(index + 8, n))]; places = [at for at, _ in entries]; found, listed, at = [], set(places), movi + 4
    while at < index:
        name, n = struct.unpack("<4sI", r(at, 8))
        if name == b"LIST": at += 12; continue
        if not all(32 <= x < 127 for x in name) or at + 8 + n > index: k = bisect.bisect_left(places, at - 1); to = places[k] if k < len(places) else index; assert to - at < 8, ("nobody gets on here", at, to); at = to; continue
        if at in listed: found.append((at, n))
        at += 8 + even(n)
    assert at - index in (0, 1) and found == entries, "the index does not fit"; return [r(at + 8, n) for at, n in found]


def foreign_part():
    random.seed(7); c = Camera(build(*CHECKS)); path = "C:/F.AVI"; kinds, fixed = 0, 0
    for i in range(260):
        r = random.Random(i); data, pieces, info, places, start, end = foreign(r, r.choice((1, 3, 20, 60))); c.films[path] = film = Film(data); got = c.play(path); assert got == info, (i, got, info)
        got = c.pieces(); assert got == pieces, (i, len(got), len(pieces)); jumps(c, pieces, info["us"], [0, 1 << 31] + [random.randrange(len(pieces) * 40) for _ in range(12)]); c.stop(); c.nothing_left(); kinds += 1
        if data[end:end + 4] == b"idx1" or b"idx1" in data[end:]: old = data; assert c.repair(path) == 0 and bytes(film) == old; continue        # it is fine, so nothing is changed
        for cut in (None, random.randrange(start + 4, end)):
            n = len(data) if cut is None else cut; f = Film(data).cut(n); whole = [p for p, at in zip(pieces, [x for x in places if data[x + 2:x + 4] in (b"dc", b"db", b"wb")]) if at + 8 + len(p[1]) <= n]; c.films[path] = f; result = c.repair(path); c.nothing_left()
            if not any(k == PICTURE for k, _ in whole): assert result == BAD_DATA and bytes(f) == data[:n]; continue
            assert result == 0, (i, result); real = loose(f); assert [f.read(at + 8, n) for _, at, n in real] == [d for _, d in whole]; c.play(path); assert c.pieces() == whole; jumps(c, whole, info["us"], [0, 1 << 31, 333]); c.stop(); fixed += 1
    for i in range(40):                                         # longer ones: whatever repeats in the index in whatever rhythm, it has to be found
        data, pieces, info, _, _, _ = foreign(random.Random(i), 60 + 9 * i, ("movi", "file")[i % 2]); c.films[path] = Film(data); assert c.play(path) == info; c.clear(); jumps(c, pieces, info["us"], [1 << 31, 2000]); c.stop(); kinds += 1
        assert c.count["read"] <= 24, "the index has not been used"
    print("%d films of other cameras: played completely, every jump leads to the right picture; %d of them without an index repaired" % (kinds, fixed))
    data, pieces, info, places, start, end = foreign(random.Random(35), 60, "movi"); head = data[:start]; pics = [jpeg(80, 60, i) for i in range(60)]; assert sum(len(p) & 1 for p in pics) > 20       # odd pictures without the filling byte
    movi, entries, name = b"movi", b"", next(data[at:at + 2] for at in places if data[at + 2:at + 4] in (b"dc", b"db")) + b"dc"
    for p in pics: entries += struct.pack("<4sIII", name, 16, len(movi), len(p)); movi += entries[-16:-12] + struct.pack("<I", len(p)) + p
    for title, tail in (("with", piece(b"idx1", entries)), ("without", b"")):
        c.films[path] = Film(head[:-4] + struct.pack("<I", len(movi)) + movi + tail); c.play(path); got = c.pieces(); assert got == [(PICTURE, p) for p in pics], (title, len(got)); jumps(c, got, info["us"], [0, 1 << 31, 1000, 333]); c.stop()
    many = head[:-4] + struct.pack("<I", 0x7FFFFF) + movi[:4] + b"".join(piece(name, p) for p in pics[:9]) + piece(b"JUNK", b"") * 5000 + piece(name, pics[9])
    c.films[path] = f = Film(many); c.play(path); assert c.pieces() == [(PICTURE, p) for p in pics[:9]]; c.stop(); assert c.repair(path) == BAD_DATA and bytes(f) == many; c.nothing_left()
    print("films without filling bytes can be played, too; a film with thousands of unknown pieces in a row is left alone")
    for i in range(40):                                         # the header does not know how quickly the pictures follow each other, or only one half of it does
        data, pieces, info, _, start, _ = foreign(random.Random(i), 9, ""); d = bytearray(data); at = data.index(b"vids") + 20; main = data.index(b"avih") + 8; scale, speed = random.choice(((0, 0), (0, 25), (1, 0), (1, 1000000), (0xFFFFFFFF, 1)))
        d[at:at + 8] = struct.pack("<2I", scale, speed); us = random.choice((0, 50000, 7)); d[main:main + 4] = struct.pack("<I", us); us = us if us == 50000 else 40000; c.films[path] = f = Film(bytes(d))
        assert c.play(path)["us"] == us and c.pieces() == pieces; c.stop(); assert c.repair(path) == 0 and len(loose(f)) == len(pieces) and c.play(path)["us"] == us; c.stop()
    print("films that do not know their own speed: 25 pictures per second, and after repairing them both headers say so")


def replay_part():
    """every call fails once or from there on, while a film is played and while it is repaired"""
    random.seed(9); c = Camera(build(*CHECKS)); c.load(GALLERY[:14]); record(c, 12, 22050, 5); ours = bytes(c.films["C:/A.AVI"]); path = "C:/A.AVI"; tried = 0
    films = [ours, bytes(Film(ours).cut(len(ours) - 9000))] + [foreign(random.Random(i), 12, index)[0] for i, index in ((3, ""), (4, "movi"), (11, ""))]
    def kept(film):
        """can everything still be played? The bytes are compared here and not by the service, that is quicker"""
        c.play(path); got = c.pieces(False); c.stop(); assert got[:len(sizes)] == sizes and film.read(start, end - start) == data[start:end], "something is lost"
    for data in films:
        def play():
            r = c.play(path)
            if isinstance(r, int): return r
            errors, us, hit = [], r["us"], [1] if f.name else []
            for step in (0, 400, 100, 900):
                r = c.call("jump", c.film, step); errors.append(min(r, 0)); assert r < 0 or c.call("time", c.film) == r
                if f.name and not hit: hit.append(1); assert r < 0, "the error was not reported"
                for _ in range(4):
                    k, n = c.next(); d = c.take(n); errors.append(d if isinstance(d, int) else 0)                  # after AVI_END, too: then avi_take says whether it was the end or an error
                    if f.name and not hit: hit.append(1); assert errors[-1] or f.name == "alloc", "the error was not reported"
            c.fail = lambda name: 0; r = c.call("jump", c.film, 0); assert r >= 0; got = c.pieces(); c.stop(); assert got == all_of_it[first:], "it does not recover"; return min(errors)
        f = Fault(1 << 30, HARDWARE, False); c.films[path] = Film(data); c.play(path); all_of_it = c.pieces(); c.stop(); first = next(i for i, (k, _) in enumerate(all_of_it) if k == PICTURE)          # sound can come before it
        c.clear(); assert play() == 0; c.nothing_left(); calls = sum(c.count[k] for k in ("open", "read", "seek", "alloc"))
        sizes = [(k, len(d)) for k, d in all_of_it]; start = data.index(b"movi") + 4; end = data.rindex(all_of_it[-1][1]) + sizes[-1][1]
        for at in range(calls):
            error, forever = random.choice((HARDWARE, NOT_THERE)), random.random() < 0.5; c.fail = f = Fault(at, error, forever); r = play(); c.fail = lambda name: 0; c.nothing_left(); tried += 1
            if f.name: assert r in (error, NO_MEMORY if f.name == "alloc" else error) or r == 0 and f.name in ("read", "seek"), (at, f.name, r)
        c.films[path] = Film(data); c.clear(); assert c.repair() == 0; good = bytes(c.films[path]); calls = sum(c.count[k] for k in c.titles if k not in ("tell", "size", "free", "now"))
        for at in range(calls):
            for error, forever in ((HARDWARE, False), (NOT_THERE, True), (FULL, True)):
                c.films[path] = film = Film(data); c.partly = random.random() < 0.5; c.fail = f = Fault(at, error, forever); r = c.repair(); c.fail = lambda name: 0; c.nothing_left(); tried += 1
                assert r == (NO_MEMORY if f.name == "alloc" else error) or f.name == "close" and r == 0, (at, f.name, r)       # closing a film that was only read cannot do any harm
                kept(film); assert c.repair() == 0; kept(film)
    print("%d times another call fails while a film is played or repaired: the error is reported, nothing is lost, and then it goes on" % tried)
    c.load(GALLERY); worn = opened = 0
    for i in range(150):                                        # a card with places that cannot be read any more
        if i % 3: data = foreign(random.Random(i), 60, ("movi", "file", "")[i // 3 % 3])[0]
        else: record(c, 60, 22050, 20, finish=i % 2); c.off(); data = bytes(c.films[path])
        movi = data.index(b"movi"); at = random.choice((0, movi, movi + 4096, random.randrange(len(data)), len(data) - 512)) // 512 * 512; c.films[path] = film = Film(data); c.bad = at, at + random.choice((512, 4096, 65536)); worn += 1; r = c.play(path)
        if r != HARDWARE:
            for j in range(1000):
                k, n = c.next(); d = c.take(n)
                if not k: break
            for ms in (0, 1200, 2000, 1 << 30): c.call("jump", c.film, ms); c.next()
            assert not k; c.stop(); opened += 1
        r = c.repair(); c.bad = 0, 0; c.nothing_left(); assert r == 0 or bytes(film) == data, (i, r); assert not isinstance(c.play(path), int); c.stop()
    print("%d films with a place that the card cannot read any more: %d of them can be opened, nobody waits long for the others" % (worn, opened))


def damage_part():
    random.seed(10); c = Camera(build(*CHECKS)); c.load(GALLERY); c.most = 5000; path = "C:/D.AVI"; films = []; tried = opened = whole = 0
    for i in range(12):
        n = random.choice((5, 40)); record(c, n, random.choice((0, 22050)), random.choice((0, 4)), finish=i % 3); c.off(); film = c.films["C:/A.AVI"]; films.append((bytes(film), [at - 8 for _, at, _ in heads(film)], 512, i % 3 > 0))
        data, _, _, places, start, _ = foreign(random.Random(i), n); films.append((data, places, start, True))
    values = [0, 1, 7, 8, 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFF8, 0x7FFFFFFF, 0x80000000, 0x30303030, 0x3FFFFFFF, 0x40000000]
    for i in range(900):
        data, places, start, _ = random.choice(films); d = bytearray(data); kind = random.randrange(6)
        for _ in range(random.choice((1, 1, 3))):
            if kind == 0: at = random.randrange(start); d[at] ^= 1 << random.randrange(8)                                                                   # the header
            elif kind == 1: at = random.choice(places) + random.randrange(8); d[at] ^= 1 << random.randrange(8)                                             # the head of a piece
            elif kind == 2: at = random.randrange(len(d)); n = min(random.choice((1, 8, 600, 30000)), len(d) - at); d[at:at + n] = random.randbytes(n)        # any place
            elif kind == 3: at = random.choice((random.randrange(0, start, 4), random.choice(places), random.choice(places) + 4)); d[at:at + 4] = struct.pack("<I", random.choice(values) + random.choice((0, 0, len(d))) & 0xFFFFFFFF)
            elif kind == 4: at = random.randrange(max(len(d) - 700, 0), len(d)); d[at:at + 4] = random.choice((random.randbytes(4), struct.pack("<I", random.choice(values))))[:len(d) - at]          # the index
            else: at, to, n = random.randrange(len(d)), random.randrange(len(d)), random.randrange(3000); d[at:at + n] = d[to:to + n]                          # pieces at wrong places
        c.films[path] = film = Film(bytes(d)); info = c.play(path); tried += 1
        if isinstance(info, int): assert info == BAD_DATA; assert c.repair(path) == BAD_DATA and bytes(film) == d; c.nothing_left(); continue
        opened += 1; full = i % 3 == 0; before = c.pieces(full); assert c.next()[0] == END                          # comparing the whole content takes long, for the others the sizes have to do
        for _ in range(12):
            r = c.call("jump", c.film, random.choice((0, 1 << 31, 0xFFFFFFFF, random.randrange(info["ms"] + 1), random.randrange(3000)))); assert r >= 0 and c.call("time", c.film) == r or r == BAD_DATA and not pictures_of(before), r
            if r >= 0: k, n = c.next(); assert k == PICTURE and c.call("time", c.film) == r
            for _ in range(random.randrange(4)):
                k, n = c.next()
                while k and n and random.random() < 0.7: m = random.choice((1, 3, 511, 4096, n)); m = min(m, n); assert len(c.take(m)) == m; n -= m
        c.stop(); c.nothing_left(); r = c.repair(path); c.nothing_left(); assert r in (0, BAD_DATA)
        if bytes(film) == d: continue                           # nothing has been changed, so nothing can be lost
        assert r == 0; c.play(path); after = c.pieces(full); c.stop(); assert after[:len(before)] == before, ("something is lost", i, kind, r, len(before), len(after))
        if d[:start - 8] == data[:start - 8]: assert [x if full else len(x) for x in chain(film, data.index(b"movi"))] == [x for _, x in after]; whole += 1             # now everybody gets from head to head
    assert opened > tried // 2; print("%d damaged films, %d of them can be opened: no crash, it always ends, and repairing never takes anything away; %d without an index are correct again" % (tried, opened, whole))
    tried = 0
    for i in range(300):                                        # a size that is a little too large for the film. The index makes the file longer, but even then this piece must not swallow all the others
        if i % 3: data, _, _, places, start, _ = foreign(random.Random(i), 12, "")
        else: record(c, 12, 22050, 4, finish=False); c.off(); data = bytes(c.films["C:/A.AVI"]); places = [at - 8 for _, at, _ in heads(c.films["C:/A.AVI"])]
        d = bytearray(data); at = random.choice(places); d[at + 4:at + 8] = struct.pack("<I", len(data) - at - 8 + random.randrange(1, 1500)); c.films[path] = film = Film(bytes(d)); r = c.play(path); before = c.pieces(False); c.stop()
        if c.repair(path): assert bytes(film) == d and not pictures_of(before); continue
        c.play(path); after = c.pieces(False); c.stop(); assert after == before, ("something is lost", i, len(before), len(after)); tried += 1
        assert [len(x) for x in chain(film, data.index(b"movi"))] == [n for _, n in after]
    print("    %d films in which the size of a piece was a little too large: repairing them takes nothing away" % tried)
    for i in range(12):                                         # a large part at the beginning is destroyed. The index is still good: it has to be found, and nobody may append a second one
        if i % 3: data, pieces, info, _, start, end = foreign(random.Random(i), 60, ("movi", "file")[i % 2]); us = info["us"]; start += 4
        else: record(c, 60, 22050); data = bytes(c.films["C:/A.AVI"]); v, p = strict(c.films["C:/A.AVI"]); pieces, us, start, end = content(c.films["C:/A.AVI"], p), v["us"], 512, p[-1][1]
        d = bytearray(data); half = (start + end) // 2; d[start:half] = random.randbytes(half - start); c.films[path] = film = Film(bytes(d)); assert c.play(path)["us"] == us; jumps(c, pieces, us, [1 << 31, 59 * us // 1000, 55 * us // 1000]); c.stop()
        assert c.repair(path) == 0 and bytes(film) == d; c.nothing_left()
    print("    if the first half of a film is destroyed, its index is still used and stays the only one")
    lost = []
    for data, places, _, known in films:                        # one head is lost: only this piece may be missing. But where the header does not say that there is anything (not known), nobody looks for more
        if not known: continue
        c.films[path] = Film(data); c.play(path); all_of_it = c.pieces(False); c.stop()
        for at in random.sample(places[1:], min(len(places) - 1, 12)):
            d = bytearray(data); d[at:at + 8] = random.randbytes(8); c.films[path] = Film(bytes(d)); c.play(path); lost.append(len(all_of_it) - len(c.pieces(False))); c.stop()
    print("    if the head of one piece is destroyed, %.2f pieces are missing on average, at most %d (%d tries)" % (sum(lost) / len(lost), max(lost), len(lost))); assert sum(lost) <= 1.1 * len(lost)


def limit_part():
    random.seed(11); path = "C:/A.AVI"; tiny = [random.randbytes(n) for n in range(2, 30, 3)]; c = Camera(build(*CHECKS)); c.load(GALLERY[:2])
    assert c.create(rate=8000) == 0 and c.picture(0) == 0 and [c.call("add_picture", c.film, c.DATA, n) for n in (1 << 30, 0x7FFFFFFF, 0xFFFFFFFF)] == [FULL] * 3 and c.add_sound(bytes(16000) * 30) == 0 and c.picture(1) == 0       # too large: not taken, but it goes on
    assert c.finish(60000) == 0; same(c.films[path], [(GALLERY[0], 0), (GALLERY[1], 480000)], bytes(480000)); info = c.play(path); assert (info["us"], info["ms"]) == (30000000, 60000); assert c.call("jump", c.film, 30000) == 30000 == c.call("jump", c.film, 1 << 31); c.stop()
    def until_full(c, sound=b""):
        want, i = [], 0; assert c.create(rate=8000) == 0; heard = b""
        while True:
            k = i % len(c.pictures); r = c.picture(k)
            if r: break
            want.append((c.pictures[k][1], len(heard))); i += 1; assert c.films[path].size <= LIMIT and i < 4000, "nobody stops the recording"
            if sound and c.add_sound(sound) == 0: heard += sound
        assert r == FULL; size = c.call("size", c.film); assert c.finish(i * 40) == 0; c.nothing_left(); film = c.films[path]; assert film.size <= size and film.size <= LIMIT; return film, want, heard
    c = Camera(build(PARTS=3)); c.load(tiny); film, want, heard = until_full(c, b"ab"); assert len(want) * 2 - 1 == 3 * 1013, len(want); same(film, want, heard)
    c = Camera(build()); c.load(large_pictures(900000, 1000000, 9)); film, want, heard = until_full(c); same(film, want, heard); assert film.size > LIMIT - 1100000
    print("a film as large as possible: %d bytes, limit %d; a film with as many pieces as possible: everything that was accepted is in it" % (film.size, LIMIT))
    c.pictures.clear(); c.load(tiny); want, heard = record(c, 5000, 8000, 0, None, None, lambda: [4]); film = c.films[path]; p = content(film, strict(film)[1])
    for title, f in (("with", film), ("without", film.cut(film.size - 20))):       # more pictures than the tables for jumping can hold
        c = Camera(build(PARTS=3)); c.films[path] = f; info = c.play(path); jumps(c, p, 40000, [199000, 100, 100000, 1 << 31, 3000, 150000] + [random.randrange(200000) for _ in range(12)]); c.stop()
    print("jumping in films that are too long for its tables works, too")
    c.films[path] = f = c.films[path].cut(504); big = b"00dc" + struct.pack("<I", (1 << 20) - 8) + b"\xFF\xD8" + bytes((1 << 20) - 10); f.write(504, big)
    while f.size + len(big) < 1 << 32: f.write(f.size, big)
    n = (f.size - 504) // len(big); f.write(f.size, big, 0, (1 << 32) - 1 - f.size); f.write(f.read(0, 512).index(b"VPF1"), b"none")
    for size in (0, 0xFFFFFFFF):                                # what other programs write there when a film becomes too large
        f.write(496, struct.pack("<I", size)); f.write(4, struct.pack("<I", size)); old = f.copy(); info = c.play(path); p = c.pieces(False); assert p == [(PICTURE, len(big) - 8)] * n, (len(p), n)
        r = c.call("jump", c.film, 1 << 31); assert c.next() == (PICTURE, len(big) - 8) and c.next()[0] == END; c.stop(); assert c.repair() == FULL and f.size == old.size and f.read(0, 1024) == old.read(0, 1024); c.nothing_left()
    print("a file of 4 GB with %d pictures: played to its end, not repaired, because there is no room for an index" % n)


PARTS = {"long": long_part, "damage": damage_part, "cut": cut_part, "replay": replay_part, "fail": fail_part, "power": power_part, "foreign": foreign_part, "limit": limit_part, "record": record_part,
         "gigabyte": gigabyte_part, "full": full_part}          # the long ones first, so that all processes are ready at about the same time


def main():
    """all parts, some of them at the same time. The limit is only there for something that hangs, a busy computer needs a multiple of the usual minute"""
    waiting, running, bad, end, most = list(PARTS), {}, 0, time.time() + 1200, int(os.environ.get("VP_JOBS", 2))
    while waiting or running:
        while waiting and len(running) < most: name = waiting.pop(0); running[name] = subprocess.Popen([sys.executable, os.path.abspath(__file__), name])
        for name, p in list(running.items()):
            if p.poll() is None and time.time() > end: p.kill(); p.wait(); waiting.clear(); print("%s does not end" % name)
            if p.poll() is not None: bad |= p.returncode != 0; del running[name]
        time.sleep(0.05)
    return bad


if __name__ == "__main__":
    for name in sys.argv[1:]: PARTS[name]()
    if len(sys.argv) == 1: sys.exit(main())
