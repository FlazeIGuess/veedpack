"""Makes FAT16 and FAT32 file systems with a known content, so that reading is tested against something that our own code has not written.
They look like the ones of other systems: names across two sectors, capital letter flags, remains of removed files, clusters all over the disk.

    b = Build(random.Random(1), kind=32, per=8, clusters=70000, tree={"DCIM": {"Holiday in July.jpg": b"..."}})
    b.img, b.tree
"""
import random, struct
from fat_check import Image, checksum


class Sparse:
    """a content of n zeros that needs no memory"""
    def __init__(self, n): self.n = n
    def __len__(self): return self.n


class Build:
    def __init__(self, rng, kind=16, per=4, clusters=5000, tree=None, table=True, copies=2, scatter=0.3, roots=512, rubbish=True, label="PYTHON",
                 info="right", first=None):
        """scatter: how often a file does not go on in the next cluster
        rubbish: behind the end mark of folders
        info: right, unknown, wrong (and the FAT says that it may be wrong)"""
        self.rng, self.kind, self.per, self.clusters, self.tree, self.scatter, self.rubbish, self.info = rng, kind, per, clusters, tree or {}, scatter, rubbish, info
        fat_size = -(-(clusters + 2) * (kind // 8) // 512) + rng.randrange(3); reserved = rng.randrange(1, 9) if kind == 16 else 32
        self.roots = roots = roots if kind == 16 else 0
        self.first = first if first is not None else rng.choice([1, 63, 2048]) if table else 0
        root_sectors = -(-roots // 16); data = reserved + copies * fat_size + root_sectors; total = data + clusters * per + rng.randrange(per)
        self.img = Image(self.first + total + rng.randrange(100)); self.data = self.first + data
        self.fat = [0] * (clusters + 2); self.fat[0], self.fat[1] = (0xFFF8, 0xFFFF) if kind == 16 else (0x0FFFFFF8, 0x0FFFFFFF)
        self.next = 2 if not scatter else rng.randrange(2, clusters + 2); self.taken = 0
        serial = rng.getrandbits(32); self.serial = serial
        boot = bytearray(512); boot[:3] = b"\xEB\x3C\x90" if kind == 16 else b"\xEB\x58\x90"; boot[3:11] = b"MSDOS5.0"
        short = kind == 16 and total < 65536; size16 = fat_size if kind == 16 else 0
        struct.pack_into("<HBHBHHBHHHII", boot, 11, 512, per, reserved, copies, roots, total if short else 0, 0xF8, size16, 63, 255, self.first,
                         0 if short else total)
        root = 0
        if kind == 32:
            root = self.take(1)[0]; self.fat[root] = 0x0FFFFFFF
            struct.pack_into("<IHHIHH", boot, 36, fat_size, 0, 0, root, 1, 6)
        struct.pack_into("<BBBI11s8s", boot, 36 if kind == 16 else 64, 0x80, 0, 0x29, serial, b"NO NAME    ", b"FAT%d   " % kind); boot[510:] = b"\x55\xAA"
        raw = self.folder(self.tree, None, 0, label)
        if kind == 16:
            assert len(raw) <= roots * 32, "main folder too full"; self.img.write(self.data - root_sectors, raw + bytes(root_sectors * 512 - len(raw)))
        else: self.put(raw, [root] + (self.take(-(-len(raw) // (per * 512)) - 1)), True)
        high = [rng.getrandbits(4) << 28 for _ in range(64)] if kind == 32 else [0] * 64
        self.raw_fat = struct.pack("<%d%s" % (len(self.fat), "H" if kind == 16 else "I"), *[x | (high[i % 64] if i > 1 else 0) for i, x in enumerate(self.fat)])
        self.raw_fat += bytes(fat_size * 512 - len(self.raw_fat))
        if info == "wrong" and kind == 32: self.raw_fat = self.raw_fat[:4] + struct.pack("<I", 0x07FFFFFF) + self.raw_fat[8:]       # was not taken out properly
        for i in range(copies): self.img.write(self.first + reserved + i * fat_size, self.raw_fat)
        self.img.write(self.first, boot); self.free = clusters - self.taken
        if kind == 32:
            s = bytearray(512); s[:4], s[484:488], s[510:] = b"RRaA", b"rrAa", b"\x55\xAA"
            number = {"right": self.free, "unknown": 0xFFFFFFFF, "wrong": min(clusters, self.free + 1234)}[info]
            struct.pack_into("<II", s, 488, number, rng.choice([0xFFFFFFFF, 2, clusters // 2]))
            self.img.write(self.first + 1, bytes(s)); self.img.write(self.first + 6, bytes(boot)); self.img.write(self.first + 7, bytes(s))
        if table:
            t = bytearray(512); at = rng.randrange(4)                    # in front of it there may be a partition that is not FAT
            if at: struct.pack_into("<B3sB3sII", t, 446, 0, b"\0" * 3, 0x83, b"\0" * 3, self.first + total, 50)
            what = 12 if kind == 32 else 6 if total >= 65536 else 4
            struct.pack_into("<B3sB3sII", t, 446 + 16 * at, 0, b"\xFE\xFF\xFF", what, b"\xFE\xFF\xFF", self.first, total)
            t[510:] = b"\x55\xAA"; self.img.write(0, bytes(t))

    def take(self, n):
        out = []
        for _ in range(n):
            if self.scatter and self.rng.random() < self.scatter: self.next = self.rng.randrange(2, self.clusters + 2)
            for _ in range(self.clusters + 1):
                if self.next >= self.clusters + 2: self.next = 2
                if not self.fat[self.next]: break
                self.next += 1
            else: raise ValueError("full")
            out.append(self.next); self.fat[self.next] = 1; self.next += 1
        self.taken += n; return out

    def put(self, raw, clusters, folder=False):
        size = self.per * 512
        for i, c in enumerate(clusters):
            self.fat[c] = clusters[i + 1] if i + 1 < len(clusters) else (0xFFFF if self.kind == 16 else self.rng.choice([0x0FFFFFFF, 0x0FFFFFF8]))
            if isinstance(raw, Sparse): continue
            piece = raw[i * size:(i + 1) * size]; rest = size - len(piece)
            self.img.write(self.data + (c - 2) * self.per, piece + (bytes(rest) if folder else self.rng.randbytes(rest)))
        return clusters[0] if clusters else 0

    def folder(self, tree, parent, me, label=None):
        """the entries of a folder; writes everything below it"""
        rng, out, used = self.rng, [], set(); items = list(tree.items()); rng.shuffle(items)
        if me: out = [self.entry(b".          ", 0x10, me, 0), self.entry(b"..         ", 0x10, parent or 0, 0)]
        for k, (name, what) in enumerate(items):
            if label and k == len(items) // 3: out.append(self.entry(label.encode().ljust(11), 0x08, 0, 0)); label = None
            while rng.random() < 0.2: out.append(b"\xE5" + rng.randbytes(31))
            short, flags, parts = self.names(name, used)
            if isinstance(what, dict):
                n = sum(3 + len(x) // 13 for x in what) * 3 // 2 + 40                    # more room than needed is a normal thing
                c = self.take(-(-n * 32 // (self.per * 512)))
                raw = self.folder(what, me, c[0]); need = -(-len(raw) // (self.per * 512))
                while len(c) < need: c += self.take(1)
                self.put(raw, c, True); e = self.entry(short, 0x10, c[0], 0, flags)
            else: e = self.entry(short, 0x20, self.put(what, self.take(-(-len(what) // (self.per * 512)))), len(what), flags)
            out += parts + [e]
        if label: out.append(self.entry(label.encode().ljust(11), 0x08, 0, 0))
        if self.rubbish and rng.random() < 0.7: out.append(b"\0" + rng.randbytes(31 + 32 * rng.randrange(9))[:31 + 32 * 8])
        raw = b"".join(out); limit = self.roots * 32
        return raw[:limit] if limit and not me else raw

    def entry(self, short, attributes, cluster, size, flags=0):
        r = self.rng; day = r.randrange(0, 120) << 9 | r.randrange(1, 13) << 5 | r.randrange(1, 29)
        time = r.randrange(24) << 11 | r.randrange(60) << 5 | r.randrange(30)
        return struct.pack("<11sBBBHHHHHHHI", short, attributes, flags, r.randrange(200), time, day, day, cluster >> 16, time, day, cluster & 0xFFFF, size)

    def names(self, name, used):
        """8.3 name, flags for small letters, long entries"""
        ok = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789$%'-_@~`!(){}^#&"); base, dot, ext = name.rpartition(".")
        if not dot: base, ext = name, ""
        fits = name.isascii() and 0 < len(base) <= 8 and len(ext) <= 3 and set((base + ext).upper()) <= ok
        if fits:
            short = base.upper().encode().ljust(8) + ext.upper().encode().ljust(3); flags = (8 if base != base.upper() else 0) | (16 if ext != ext.upper() else 0)
            plain = base in (base.lower(), base.upper()) and ext in (ext.lower(), ext.upper())
            if plain and short not in used and self.rng.random() < 0.8: used.add(short); return short, flags, []
        letters = "".join(c for c in base.upper() if c in ok)[:6] or "X"; tail = "".join(c for c in ext.upper() if c in ok)[:3]
        for n in range(1, 100000):
            t = "~%d" % n; short = (letters[:8 - len(t)] + t).encode().ljust(8) + tail.encode().ljust(3)
            if short not in used: break
        used.add(short); units = name.encode("utf-16-le", "surrogatepass"); count = -(-len(units) // 26)
        padded = units + b"\0\0" if len(units) % 26 else units; padded += b"\xFF" * (count * 26 - len(padded))
        parts = []
        for i in range(count, 0, -1):
            u = padded[(i - 1) * 26:i * 26]
            parts.append(bytes([i | (0x40 if i == count else 0)]) + u[:10] + bytes([15, 0, checksum(short)]) + u[10:22] + b"\0\0" + u[22:])
        return short, 0, parts


LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_().+,;=[]äöüÄÖÜßéèñçÅøæ日本語Жλ😀"


def random_name(rng, taken=(), longest=60):
    """a name that is allowed and differs from the taken ones also without regard to upper and lower case; taken: folded names"""
    from fat_check import fold
    while True:
        kind = rng.random()
        if kind < 0.35: n = "VP%06d.%s" % (rng.randrange(1000000), rng.choice(["JPG", "AVI", "WAV"]))
        elif kind < 0.5: n = "".join(rng.choice("abcdefXYZ019_") for _ in range(rng.randrange(1, 9))) + rng.choice(["", ".txt", ".Jpg", ".c"])
        else: n = "".join(rng.choice(LETTERS) for _ in range(rng.randrange(1, longest))).strip(" ") + rng.choice(["", ".jpg", ".jpeg", ".x"])
        n = n.rstrip(". ")
        if n and n.strip(".") and len(n.encode("utf-16-le")) <= 510 and len(n.encode()) <= 255 and fold(n) not in taken: return n


def random_tree(rng, files=60, largest=40000, depth=3, wide=0):
    """wide: number of additional small files in one folder"""
    from fat_check import fold

    def level(n, d):
        t, taken = {}, set()
        for _ in range(n):
            name = random_name(rng, taken); taken.add(fold(name))
            if d and rng.random() < 0.25: t[name] = level(rng.randrange(0, n), d - 1)
            else: t[name] = rng.randbytes(rng.choice([0, 1, 511, 512, 513, rng.randrange(largest), rng.randrange(largest)]))
        return t
    t = level(max(3, files // 5), depth)
    if wide: t["Many files"] = {"Picture number %d.jpg" % i: rng.randbytes(rng.randrange(20)) for i in range(wide)}
    return t


def flat(tree, path=""):
    """nested -> {path: content, None = folder}"""
    out = {}
    for n, x in tree.items():
        p = path + "/" + n
        if isinstance(x, dict): out[p] = None; out.update(flat(x, p))
        else: out[p] = x
    return out
