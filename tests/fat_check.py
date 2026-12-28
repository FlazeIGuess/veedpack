"""An independent look at FAT16 and FAT32 file systems, written from the specification and not from src/files/.

    Image          a disk in memory, only the parts that were written take room
    check(image)   verifies everything and returns a Report: what is wrong, what is lost, which files exist

    python fat_check.py card.img [offset of the first sector]        shows the report for a file
"""
import array, random, struct, sys

CHUNK = 128                                     # sectors
LONG, FOLDER, LABEL, READ_ONLY, ARCHIVE = 0x0F, 0x10, 0x08, 0x01, 0x20


class Image:
    def __init__(self, sectors):
        self.sectors, self.parts = sectors, {}

    def read(self, sector, count=1):
        assert 0 <= sector and sector + count <= self.sectors, "read outside of the disk: %d + %d" % (sector, count)
        out = []
        while count:
            k, at = divmod(sector, CHUNK); n = min(count, CHUNK - at); p = self.parts.get(k)
            out.append(bytes(p[at * 512:(at + n) * 512]) if p is not None else bytes(n * 512)); sector += n; count -= n
        return out[0] if len(out) == 1 else b"".join(out)

    def write(self, sector, data):
        assert len(data) % 512 == 0 and 0 <= sector and sector + len(data) // 512 <= self.sectors, "write outside of the disk: %d + %d" % (sector, len(data) // 512)
        done = 0
        while done < len(data):
            k, at = divmod(sector + done // 512, CHUNK); n = min(len(data) - done, (CHUNK - at) * 512); p = self.parts.get(k)
            if p is None:
                if data.count(0, done, done + n) == n: done += n; continue
                p = self.parts[k] = bytearray(CHUNK * 512)
            p[at * 512:at * 512 + n] = data[done:done + n]; done += n

    def copy(self):
        c = Image(self.sectors); c.parts = {k: bytearray(p) for k, p in self.parts.items()}; return c


class Item:
    """a file or folder that was found"""
    def __init__(self, path, size, attributes, clusters, changed, short, folder):
        self.path, self.size, self.attributes, self.clusters, self.changed, self.short, self.folder = path, size, attributes, clusters, changed, short, folder


class Report:
    def __init__(self):
        self.damage = []                        # must never happen
        self.orphans = []                       # parts of long names that belong to nothing: harmless
        self.surplus = []                       # files with more clusters than they need: harmless
        self.lost = 0                           # clusters that are in use without an owner
        self.info = None                        # text if the numbers in FSInfo are wrong
        self.copies = 0                         # sectors in which the copies of the FAT differ
        self.items, self.label, self.free, self.kind = {}, None, 0, 0
        self.root_gap = 99                      # FAT16: the largest number of free entries side by side in one sector of the main folder

    def clean(self): return not (self.damage or self.orphans or self.surplus or self.lost or self.info or self.copies)

    def __str__(self):
        l = ["FAT%d, %d clusters of %d bytes, %d free" % (self.kind, self.clusters, self.cluster_bytes, self.free)] if self.kind else []
        l += ["DAMAGE " + d for d in self.damage[:20]] + ["orphan " + d for d in self.orphans[:5]] + ["surplus " + d for d in self.surplus[:5]]
        if self.lost: l.append("%d lost clusters" % self.lost)
        if self.copies: l.append("the copies of the FAT differ in %d sectors" % self.copies)
        if self.info: l.append("FSInfo: " + self.info)
        return "\n".join(l)

    def data(self, img, path):
        it = self.items[path]; out = []
        for a, n in runs(it.clusters): out.append(img.read(self.sector(a), n * self.per_cluster))
        return b"".join(out)[:it.size]


def runs(clusters):
    """[5, 6, 7, 10] -> (5, 3), (10, 1)"""
    i = 0
    while i < len(clusters):
        j = i + 1
        while j < len(clusters) and clusters[j] == clusters[j - 1] + 1: j += 1
        yield clusters[i], j - i; i = j


def fold(name):
    """upper case, one letter for one letter as Windows does it"""
    return "".join(c.upper() if len(c.upper()) == 1 else c for c in name)


def checksum(short):
    s = 0
    for b in short: s = ((s >> 1) | ((s & 1) << 7)) + b & 0xFF
    return s


SHORT_OK = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789$%'-_@~`!(){}^#& ") | set(range(128, 256))


def check(img, start=None, copy=0):
    """copy: which copy of the FAT is believed"""
    r = Report(); bad = r.damage.append
    if start is None:
        s = img.read(0); start = 0
        if s[510:] != b"\x55\xAA": bad("sector 0 has no signature"); return r
        if not (s[0] in (0xEB, 0xE9) and s[11:13] == b"\x00\x02"):                      # a partition table
            entries = [struct.unpack_from("<B3sB3sII", s, 446 + 16 * i) for i in range(4)]
            used = [e for e in entries if e[2] in (1, 4, 6, 11, 12, 14)]
            if not used: bad("no partition with FAT"); return r
            kind, start, size = used[0][2], used[0][4], used[0][5]
            if used[0][0] not in (0, 0x80): bad("partition flag %02X" % used[0][0])
            if start + size > img.sectors: bad("the partition ends behind the disk")
            r.partition = kind, start, size
    b = img.read(start)
    per, reserved, copies, roots, total16, media, fat16, _, _, hidden, total32 = struct.unpack_from("<BHBHHBHHHII", b, 13)
    if b[510:] != b"\x55\xAA": bad("boot sector without signature"); return r
    if b[0] not in (0xEB, 0xE9): bad("boot sector without a jump")
    if struct.unpack_from("<H", b, 11)[0] != 512: bad("sector size"); return r
    if per not in (1, 2, 4, 8, 16, 32, 64, 128): bad("cluster size %d" % per); return r
    if not reserved or copies not in (1, 2): bad("reserved %d, copies %d" % (reserved, copies)); return r
    if media != 0xF0 and media < 0xF8: bad("media %02X" % media)
    if total16 and total32: bad("two sizes")
    total = total16 or total32; fat_size = fat16 or struct.unpack_from("<I", b, 36)[0]
    if getattr(r, "partition", None):
        if hidden != start: bad("hidden sectors %d, partition starts at %d" % (hidden, start))
        if total > r.partition[2]: bad("larger than its partition")
    first = reserved + copies * fat_size + (roots * 32 + 511) // 512; clusters = (total - first) // per
    kind = 12 if clusters < 4085 else 16 if clusters < 65525 else 32
    if kind == 12: bad("FAT12 (%d clusters)" % clusters); return r
    if (kind == 16) != bool(fat16): bad("%d clusters do not fit to the kind of FAT" % clusters); return r
    if start + total > img.sectors: bad("larger than the disk"); return r
    r.kind, r.clusters, r.per_cluster, r.cluster_bytes = kind, clusters, per, per * 512
    r.start, r.fat_start, r.fat_size, r.data_start = start, start + reserved, fat_size, start + first
    r.sector = lambda c: r.data_start + (c - 2) * per; r.root_start = r.data_start - (roots * 32 + 511) // 512
    if fat_size * 512 < (clusters + 2) * kind // 8: bad("the FAT is too small"); return r
    if b[(38 if kind == 16 else 66)] != 0x29: bad("no extended boot signature")
    if b[(54 if kind == 16 else 82):][:8] != (b"FAT16   " if kind == 16 else b"FAT32   "): bad("name of the kind")
    fats = [img.read(r.fat_start + i * fat_size, fat_size) for i in range(copies)]
    if copies == 2 and fats[0] != fats[1]: r.copies = sum(fats[0][i:i + 512] != fats[1][i:i + 512] for i in range(0, len(fats[0]), 512))
    fat = array.array("H" if kind == 16 else "I", fats[min(copy, copies - 1)])[:clusters + 2]
    if kind == 32:
        fat = array.array("I", [x & 0x0FFFFFFF for x in fat]) if max(fat) > 0x0FFFFFFF else fat
        info, backup = struct.unpack_from("<HH", b, 48)
        if struct.unpack_from("<HH", b, 40) != (0, 0): bad("flags or version")
        if backup and img.read(start + backup) != b: bad("the copy of the boot sector is different")
    end_mark = 0xFFF8 if kind == 16 else 0x0FFFFFF8; bad_mark = end_mark - 1; limit = clusters + 2
    if fat[0] & 0xFF != media: bad("first entry of the FAT %X" % fat[0])
    if fat[1] < end_mark and fat[1] & 0x3FFF != 0x3FFF & end_mark | 7 and kind == 16: bad("second entry of the FAT %X" % fat[1])
    owner = {}

    def chain(c, who):
        l = []
        while True:
            if not 2 <= c < limit: bad("%s: points to cluster %X" % (who, c)); return l
            if c in owner: bad("%s: cluster %d belongs to %s, too" % (who, c, owner[c])); return l
            n = fat[c]
            if n == 0: bad("%s: cluster %d is free" % (who, c)); return l             # not in owner: it does not count as in use
            if n == bad_mark: bad("%s: cluster %d is marked as bad" % (who, c)); return l
            owner[c] = who; l.append(c)
            if n >= end_mark: return l
            c = n

    def folder(path, raw, me, parent, depth):
        names, parts, first_label = {}, [], None
        ended = False

        def orphan():
            if parts: r.orphans.append("%s entry %d" % (path or "/", parts[0][0])); parts.clear()
        for i in range(0, len(raw), 32):
            e = raw[i:i + 32]; n = i // 32
            if ended:
                if e[0]: r.behind = getattr(r, "behind", 0) + 1
                continue
            if e[0] == 0: ended = True; orphan(); continue
            if me is not None and n < 2:
                want = me if n == 0 else parent
                if e[:11] != (b".          " if n == 0 else b"..         ") or not e[11] & FOLDER: bad("%s: entry %d is not a dot entry" % (path, n))
                elif cluster_of(e) != want: bad("%s: %s points to %d instead of %d" % (path, "." * (n + 1), cluster_of(e), want))
                continue
            if e[0] == 0xE5: orphan(); continue
            if e[11] & 0xC0: bad("%s: entry %d has attributes %02X" % (path, n, e[11]))
            if e[11] & 0x3F == LONG:
                if e[0] & 0x40: orphan()
                parts.append((n, e)); continue
            if e[11] & LABEL:
                orphan()
                if me is not None or r.label is not None: bad("%s: label at a wrong place" % path)
                r.label = e[:11].decode("cp437").rstrip(); continue
            short = e[:11]
            if short[0] == 0x20 or any(x not in SHORT_OK for x in short): bad("%s: short name %r" % (path, short))
            base, ext = short[:8].decode("cp437").rstrip(), short[8:].decode("cp437").rstrip()
            shown = (base.lower() if e[12] & 8 else base) + ("." + (ext.lower() if e[12] & 16 else ext) if ext else "")
            alias, name = base + ("." + ext if ext else ""), shown
            if parts:
                long = assemble(parts, checksum(short))
                if long is None: orphan()
                else: name = long; parts.clear()
            for x in {fold(name), fold(alias)}:
                if x in names: bad("%s: two entries are called %s" % (path, x))
                names[x] = 1
            full = path + "/" + name; c = cluster_of(e); size = struct.unpack_from("<I", e, 28)[0]
            t, d = struct.unpack_from("<HH", e, 22)
            if not (1 <= d >> 5 & 15 <= 12 and 1 <= d & 31 <= 31 and t >> 11 < 24 and t >> 5 & 63 < 60 and t & 31 < 30): bad("%s: date %04X %04X" % (full, d, t))
            changed = (1980 + (d >> 9), d >> 5 & 15, d & 31, t >> 11, t >> 5 & 63, (t & 31) * 2)
            if e[11] & FOLDER:
                if size: bad("%s: folder with a size" % full)
                l = chain(c, full); r.items[full] = Item(full, 0, e[11], l, changed, alias, True)
                if depth > 60: bad("too deep"); continue
                folder(full, b"".join(img.read(r.sector(a), k * per) for a, k in runs(l)), c, 0 if me is None else me, depth + 1)
            else:
                l = chain(c, full) if c or size else []; need = -(-size // r.cluster_bytes)
                if len(l) < need: bad("%s: %d bytes in %d clusters" % (full, size, len(l)))
                if len(l) > need: r.surplus.append("%s: %d bytes in %d clusters" % (full, size, len(l)))
                r.items[full] = Item(full, size, e[11], l, changed, alias, False)
        orphan()

    def cluster_of(e):
        lo, hi = struct.unpack_from("<H", e, 26)[0], struct.unpack_from("<H", e, 20)[0]; return lo | hi << 16 if kind == 32 else lo

    if kind == 16:
        raw = img.read(start + first - (roots * 32 + 511) // 512, (roots * 32 + 511) // 512)[:roots * 32]; folder("", raw, None, 0, 0); gap = r.root_gap = 0
        behind = False
        for i in range(0, len(raw), 32): behind |= not raw[i]; gap = (gap if i % 512 else 0) + 1 if behind or raw[i] == 0xE5 else 0; r.root_gap = max(r.root_gap, gap)
    else:
        l = r.root_clusters = chain(struct.unpack_from("<I", b, 44)[0], "the main folder")
        folder("", b"".join(img.read(r.sector(a), k * per) for a, k in runs(l)), None, 0, 0)
    r.free = fat.count(0) - (not fat[0]) - (not fat[1]); r.lost = clusters - r.free - fat.count(bad_mark) - len(owner)
    if kind == 32 and info:
        s = img.read(start + info); free, after = struct.unpack_from("<II", s, 488)
        if s[:4] != b"RRaA" or s[484:488] != b"rrAa" or s[508:] != b"\0\0\x55\xAA": bad("FSInfo sector")
        elif free != 0xFFFFFFFF and free != r.free: r.info = "%d free, really %d" % (free, r.free)
        elif after != 0xFFFFFFFF and not 2 <= after < limit: r.info = "next cluster %d" % after
        r.info_free = free
    return r


def assemble(parts, sum_):
    """the entries of a long name -> text, None if they do not fit together"""
    if [e[0] for _, e in parts] != [len(parts) | 0x40] + list(range(len(parts) - 1, 0, -1)): return None
    if any(e[13] != sum_ or e[12] or e[26:28] != b"\0\0" for _, e in parts): return None
    raw = b"".join(e[1:11] + e[14:26] + e[28:32] for _, e in reversed(parts)); units = struct.unpack("<%dH" % (len(raw) // 2), raw)
    if 0 in units:
        n = units.index(0)
        if any(u != 0xFFFF for u in units[n + 1:]) or n <= len(units) - 13: return None         # wrong filling, or a part that is not needed
        units = units[:n]
    if not units or len(units) > 255: return None
    return struct.pack("<%dH" % len(units), *units).decode("utf-16-le", "surrogatepass")


if __name__ == "__main__":
    d = open(sys.argv[1], "rb").read(); im = Image(len(d) // 512); im.write(0, d[:len(d) // 512 * 512])
    rep = check(im, int(sys.argv[2], 0) if len(sys.argv) > 2 else None); print(rep)
    for q, x in rep.items.items(): print("%10s  %04d-%02d-%02d %02d:%02d:%02d  %s" % (("folder" if x.folder else x.size,) + x.changed + (q,)))
