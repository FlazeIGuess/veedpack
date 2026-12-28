"""Tests of src/files/: the ARM code runs in an emulator (fat_arm.py), its disks are checked by a program that shares nothing with it (fat_check.py)
and compared with a model (fat_model.py) or with file systems from another source (fat_build.py).

    python tests/test_files.py [part of a name] [first seed] [number of seeds]            VP_JOBS = number of processes, default 4
"""
import array, concurrent.futures, contextlib, datetime, os, random, struct, sys, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fat_model
from fat_arm import *
from fat_arm import Threads
from fat_build import Build, Sparse, flat as flat_tree, random_tree
from fat_check import Image, check, checksum, fold
from fat_model import Player, durable, from_tree

STORE = 8176                                    # sectors of the internal store; the flash chip is written in blocks of 8
GB = 1 << 21                                    # in sectors


def fresh(sectors, drive=0, label=None):
    """an empty disk made by drive_format, mounted"""
    a = Arm(); d = Disk(Image(sectors)); assert a.format(drive, d, label) == 0; assert a.mount(drive, d) == 0; return a, d


def built(rng, tree, kind=None, **more):
    """a disk that our code has not made, mounted"""
    kind = kind or rng.choice([16, 16, 32])
    o = dict(per=rng.choice([1, 2, 8, 64]), clusters=rng.randrange(4085, 9000) if kind == 16 else rng.randrange(65525, 70000), table=rng.random() < 0.7)
    o.update(copies=rng.choice([1, 2, 2]), scatter=rng.choice([0, 0.3, 1]), info=rng.choice(["right", "unknown", "wrong"]))
    o.update(more)
    b = Build(rng, kind, tree=tree, **o); a = Arm(); d = Disk(b.img); r = a.mount(0, d); assert r == 0, "mount: %d" % r; return a, d, b


def crowded(rng, tree, more):
    """almost full: `more` free clusters in many small gaps"""
    need = sum(-(-len(x) // 512) + 1 for x in flat_tree(tree).values() if x is not None)
    return built(rng, tree, 16, per=1, clusters=max(4085, need + more), scatter=1, copies=2)


def clean(d):
    r = check(d.img); assert r.clean(), str(r); return r


# ---------------------------------------------------------------- formatting

SIZES = [0, 4200, 6700, STORE, 8192, 16383, 16384, 32768, 65535, 65600, 131072, 262144, 500000, 1 << 19, 1000000, GB, GB + 1, 2 * GB, 2 * GB + 1, 4 * GB,
         8 * GB + 12345, 32 * GB, 32 * GB + 1, 64 * GB - 8192]


def test_format(seed):
    """every size gives a file system that is right and has the values that the SD standard recommends"""
    if not seed:                                # where does it become possible?
        a = Arm(); l = [a.format(0, Disk(Image(n))) for n in range(4080, 4200)]; assert l == sorted(l) and l[0] == E_BAD_DATA and l[-1] == 0
        return "from %d sectors on" % (4080 + l.index(0))
    size = SIZES[seed]
    a = Arm(); d = Disk(Image(size)); d.log = []; assert a.format(0, d, "Camera?") == 0; log = list(d.log); r = clean(d); kind, start, sectors = r.partition
    assert r.label == "CAMERA_" and start + sectors == size and r.kind == (32 if size > 2 * GB else 16)
    assert kind == (12 if size > 2 * GB else 6 if sectors >= 65536 else 4)
    if size >= 1 << 19: assert start == 8192 and r.data_start % 8192 == 0, "not aligned"
    if size > 2 * GB: assert r.per_cluster == (128 if size > 32 * GB else 64 if size > 2 * GB + 1 else 32)                      # FAT32 needs 65525 clusters
    elif size >= 1 << 19: assert r.per_cluster == (32 if size <= GB else 64)
    if size < 16384: assert r.cluster_bytes == (512 if size < 8300 else 1024) and start == 8 and r.data_start % 8 == 0 and r.data_start - r.root_start == 7
    assert d.img.read(start)[16] == (1 if size < 16384 else 2), "copies of the FAT"
    assert a.format(1, Disk(Image(4095)), "") == E_BAD_DATA and a.mount(0, d) == 0 and a.format(0, d, "") == E_BUSY
    i = a.drive_info(0); assert (i["total_kb"], i["label"]) == (r.clusters * r.per_cluster // 2, "CAMERA_"); assert a.put("C:/A.TXT", b"x" * 100000) == 0
    a.unmount(0); clean(d)
    old = b"\xEB\x3C\x90" + b"\xAA" * 509; d = Disk(Image(size)); d.img.write(0, old * 63)          # interrupted anywhere: no file system or a perfect one
    for n, step in enumerate(log):
        if step: d.img.write(*step)
        e = a.mount(0, d); assert e == (0 if n >= len(log) - 2 else E_BAD_DATA), (n, e); assert e or a.list("C:/") == []; a.unmount(0)
    return "%d MB: FAT%d, clusters of %d bytes, %d sectors written" % (size >> 11, r.kind, r.cluster_bytes, sum(len(x[1]) // 512 for x in log if x))


def test_huge(seed):
    """2 TB, the most that a partition table can describe: too large for the checker, so only a look at the numbers"""
    size = [128 * GB, 1024 * GB - 1, 0xFFFFFFFF][seed]; a, d = fresh(size); i = a.drive_info(0)
    assert i["cluster_bytes"] == 65536 and size // 2 - i["total_kb"] < 300000 + size // 2000
    assert a.put("C:/A.TXT", b"x" * 100000) == 0 and a.get("C:/A.TXT") == b"x" * 100000; a.unmount(0)
    return "%d GB: %d MB usable" % (size >> 21, i["total_kb"] >> 10)


def test_refused(seed):
    """other file systems and other nonsense"""
    a = Arm()
    def mount(img): e = a.mount(0, Disk(img)); assert a.mem_used() == (0 if e else a.mem_used()); a.unmount(0); assert a.mem_used() == 0; return e
    b = Build(random.Random(1), 16, 1, 4085, {}, table=False).img; assert mount(b) == 0
    fat12 = Build(random.Random(1), 16, 1, 4085, {}, table=False).img; s = bytearray(fat12.read(0))
    struct.pack_into("<H", s, 19, struct.unpack_from("<H", s, 19)[0] - 1); s[13] = 1; fat12.write(0, bytes(s))
    n = struct.unpack_from("<H", s, 19)[0]; assert mount(fat12) in (0, E_BAD_DATA); struct.pack_into("<H", s, 19, n - 100); fat12.write(0, bytes(s))
    assert mount(fat12) == E_BAD_DATA, "FAT12"
    ex = Image(100000); s = bytearray(512); s[:11] = b"\xEB\x76\x90EXFAT   "
    struct.pack_into("<QQIIIIIIHHBBB", s, 64, 0, 100000, 128, 128, 256, 1500, 4, 1234, 0x100, 0, 9, 3, 1); s[510:] = b"\x55\xAA"; ex.write(0, bytes(s))
    assert mount(ex) == E_BAD_DATA
    t = bytearray(512); struct.pack_into("<B3sB3sII", t, 446, 0, b"", 7, b"", 1, 99999); t[510:] = b"\x55\xAA"; ex.write(0, bytes(t)); ex.write(1, bytes(s))
    assert mount(ex) == E_BAD_DATA
    assert mount(Image(100000)) == E_BAD_DATA and mount(Image(1)) == E_BAD_DATA
    assert mount(Build(random.Random(1), 16, 1, 4200, {}, roots=100).img) == E_BAD_DATA, "a main folder that ends inside of a sector"
    t[450] = 0xEE; ex.write(0, bytes(t)); ex.write(1, b"EFI PART" + bytes(504)); assert mount(ex) == E_BAD_DATA
    for p in ("X:/A", "C", "", "C:A", "/A", "E:/A"): assert a.open(p, READ) == E_NOT_THERE and a.info(p) == E_NOT_THERE and a.make(p) == E_NOT_THERE, p
    assert a.sync_drive(0) == E_NOT_THERE and a.drive_info(1) == E_NOT_THERE and a.list("C:/") == E_NOT_THERE; return "exFAT, FAT12, GPT, NTFS mark, empty"


# ---------------------------------------------------------------- reading

def test_read(seed):
    """everything that another system has written, and not one write while doing so"""
    rng = random.Random(seed); t = random_tree(rng, files=80, depth=5, wide=rng.choice([0, 0, 150])); a, d, b = built(rng, t); writes = []
    d.guard = lambda s, data: writes.append(s)
    assert a.tree() == flat_tree(t); r = check(d.img); i = a.drive_info(0)
    assert i["free_kb"] == b.free * b.per // 2 and i["label"] == "PYTHON" and i["serial"] == b.serial
    for p, x in r.items.items():
        name, size, folder, ro, when, weekday = a.info("C:" + p); assert (name, size, folder, when) == (p.rsplit("/", 1)[1], x.size, x.folder, x.changed), p
        assert weekday == datetime.date(*when[:3]).weekday(), (when, weekday)
        if rng.random() < 0.3: assert a.info("C:" + p.rsplit("/", 1)[0] + "/" + x.short)[0] == name, "short name"
    a.sync_drive(0); a.unmount(0); assert not a.mem_used() and not writes and not r.damage, writes
    return "%d files and folders" % len(r.items)


def test_unusual(seed):
    """rare, but allowed"""
    t = random_tree(random.Random(7), files=20, depth=2); want = flat_tree(t); out = []

    def make(kind, **more): return Build(random.Random(len(out)), kind, 2, 4200 if kind == 16 else 65700, t, info="right", rubbish=False, **more)

    def boot(b, at, value): s = bytearray(b.img.read(b.first)); struct.pack_into("<H", s, at, value); b.img.write(b.first, bytes(s))

    def works(b, name, fail=None):
        """reading, writing and the free space are right"""
        a = Arm(); d = Disk(b.img); d.fail = fail; assert a.mount(0, d) == 0, name
        assert a.tree() == want and a.drive_info(0)["free_kb"] == b.free * b.per // 2, name
        assert a.put("C:/New.bin", b"n" * 20000) == 0 and a.get("C:/New.bin") == b"n" * 20000; a.unmount(0); assert not a.mem_used(); out.append(name)
    for roots in (112, 2048): b = make(16, roots=roots); works(b, "%d entries in the main folder" % roots); clean(Disk(b.img))
    for kind in (16, 32):
        b = make(kind, copies=2); r = check(b.img)
        works(b, "FAT%d, first copy cannot be read" % kind, lambda k, s, n: k == "r" and s < r.fat_start + r.fat_size and s + n > r.fat_start)
    for at, name in ((0, "no FSInfo"), (0xFFFF, "FSInfo at an impossible place")): b = make(32); boot(b, 48, at); works(b, name)
    b = make(32, copies=2); r = check(b.img); b.img.write(r.fat_start, b"\x55" * 512 * r.fat_size); boot(b, 40, 0x81); works(b, "only the second FAT is in use")
    assert b.img.read(r.fat_start, r.fat_size) == b"\x55" * 512 * r.fat_size, "written into the FAT that is not in use"; boot(b, 40, 0)
    assert check(b.img, copy=1).items["/New.bin"].size == 20000
    return ", ".join(out)


def test_dates(seed):
    """time stamps: made, changed; clocks that are wrong"""
    a, d = fresh(STORE)
    e = lambda name: next(raw[i:i + 32] for raw in [d.img.read(check(d.img).root_start, 7)] for i in range(0, len(raw), 32) if raw[i:i + 11] == name)
    stamp = lambda y, m, day, h, mi, s: (h << 11 | mi << 5 | s // 2, (y - 1980) << 9 | m << 5 | day)
    a.date(2027, 2, 28, 23, 59, 59); assert a.put("C:/A.TXT", b"1") == 0 and a.make("C:/D") == 0; x = e(b"A       TXT"); made = stamp(2027, 2, 28, 23, 59, 59)
    assert struct.unpack_from("<HH", x, 14) == struct.unpack_from("<HH", x, 22) == made and struct.unpack_from("<H", x, 18)[0] == made[1]
    a.date(2030, 12, 31, 1, 2, 3); f = a.open("C:/A.TXT", WRITE | APPEND); a.write(f, b"2"); a.close(f); x = e(b"A       TXT")
    assert struct.unpack_from("<HH", x, 14) == made and struct.unpack_from("<HH", x, 22) == stamp(2030, 12, 31, 1, 2, 3)
    assert a.info("C:/A.TXT")[4:] == ((2030, 12, 31, 1, 2, 2), 1)
    a.rename("C:/A.TXT", "C:/B.TXT"); x = e(b"B       TXT")
    assert struct.unpack_from("<HH", x, 14) == made and struct.unpack_from("<HH", x, 22) == stamp(2030, 12, 31, 1, 2, 3); a.date(1970, 1, 1, 0, 0, 0)
    a.put("C:/OLD", b""); a.date(2200, 1, 1, 0, 0, 0); a.put("C:/LATE", b""); a.date(2107, 12, 31, 23, 59, 58); a.put("C:/LAST", b"")
    assert a.info("C:/OLD")[4] == a.info("C:/LATE")[4] == (1980, 1, 1, 0, 0, 0) and a.info("C:/LAST")[4] == (2107, 12, 31, 23, 59, 58); a.unmount(0); clean(d)
    return "ok"


def test_names(seed):
    """short names as Windows makes them, strange long ones, what is refused"""
    a, d = fresh(100000)
    want = [("Vacation photo.jpg", "VACATI~1.JPG"), ("Vacation photo 2.jpg", "VACATI~2.JPG"), ("README", "README"), ("readme2.txt", "README2.TXT"),
            (".hidden", "HIDDEN~1"), ("a.b.c.txt", "ABC~1.TXT"), ("foo+bar.txt", "FOO_BA~1.TXT"), ("ABCDEFGHI.TXT", "ABCDEF~1.TXT"), ("A.JPEG", "A~1.JPE"),
            ("\u00e4.txt", "_~1.TXT"), ("\u65e5\u672c.txt", "__~1.TXT"), ("VP000001.JPG", "VP000001.JPG"), ("no space .txt", "NOSPAC~1.TXT"),
            ("x" * 255, "XXXXXX~1"), ("\U0001f600" * 60, "______~1"), ("Name.With.Dots", "NAMEWI~1.DOT")]
    for n, s in want: assert a.put("C:/" + n, n.encode()) == 0, n
    r = clean(d); assert {x.path[1:]: x.short for x in r.items.values()} == dict(want), {x.path[1:]: x.short for x in r.items.values()}
    for n, s in want: assert a.get("C:/" + n) == a.get("C:/" + s) == a.get("c:\\" + n.lower()) == n.encode(), n
    assert sum(bool(x) for x in (a.info("C:/readme"), a.info("C:/ReadMe"))) == 2 and a.info("C:/README ") == E_NOT_THERE
    for n in ("a*b", "a?b", "a:b", "a<b", "a|b", 'a"b', "a\x01b", "end.", "end ", ".", "..", "x" * 256, " ", "..."):
        assert a.put("C:/" + n, b"") == E_BAD_DATA and a.make("C:/" + n) == E_BAD_DATA, n
    assert a.open(b"C:/\xff\xfe", READ) == E_BAD_DATA and a.open(b"C:/\xc0\xaf", READ) == E_BAD_DATA and a.open("C:/", READ) == E_BAD_DATA
    assert a.remove("C:/") == E_BAD_DATA and a.rename("C:/", "C:/x") == E_BAD_DATA
    assert a.make("C:/P") == 0
    for i in range(258): assert a.put("C:/P/picture number %03d.jpg" % i, b"%d" % i) == 0           # more numbers than one map has
    assert a.make("C:/README/x") == E_NOT_THERE and a.make("C:/README") == E_BAD_DATA and a.put("C:/nothing/x", b"") == E_NOT_THERE; r = clean(d)
    s = [x.short for x in r.items.values() if x.path.startswith("/P/")]; assert len(set(s)) == len(s) == 258
    assert "PICTUR~1.JPG" in s and "PICT~257.JPG" in s and all(a.get("C:/P/picture number %03d.jpg" % i) == b"%d" % i for i in range(0, 258, 9))
    # too long for struct entry
    long = "\u20ac" * 90 + ".txt"; assert len(long.encode()) > 255; assert a.put("C:/" + long, b"long") == 0; l = a.list("C:/")
    assert "______~1.TXT" in [x[0] for x in l] and a.get("C:/" + long) == a.get("C:/______~1.TXT") == b"long"
    a.unmount(0); clean(d); return "%d names" % len(l)


# ---------------------------------------------------------------- limits

def test_full(seed):
    """a disk without room: E_FULL at the right moment and nothing breaks"""
    rng = random.Random(seed); a, d = fresh([STORE, 6700, 20000][seed % 3]); size = a.drive_info(0)["cluster_bytes"]; free = a.drive_info(0)["free_kb"] * 1024
    n = files = 0
    assert a.make("C:/F") == 0; free -= size
    while True:                                 # small files in a folder that grows with them
        r = a.put("C:/F/%d.BIN" % files, rng.randbytes(n)); before = check(d.img)
        if r: break
        files += 1; n = rng.randrange(1, 60000)
    assert r == E_FULL and before.free * size < n + 2 * size, "%d free, %d wanted" % (before.free * size, n)
    f = a.open("C:/F/REST.BIN", READ | WRITE | CREATE); got = 0
    while a.write(f, b"\1" * size) == size: got += 1
    assert a.write(f, b"\1") == E_FULL and a.size(f) == got * size == a.tell(f) and a.seek(f, 3 * got * size) == 0 and a.write(f, b"\1") == E_FULL
    assert a.size(f) == got * size
    assert a.reserve(f, 1) == E_FULL and a.drive_info(0)["free_kb"] == 0 and a.close(f) == 0; r = clean(d)
    assert r.free == 0 and r.items["/F/REST.BIN"].size == got * size
    assert a.make("C:/G") == E_FULL and a.put("C:/EMPTY", b"") == 0 and a.put("C:/X", b"1") == E_FULL
    for i in range(files + 1): assert a.remove("C:/F/%d.BIN" % i) == 0             # the last one is empty
    assert a.remove("C:/F") == E_BUSY and a.remove("C:/F/REST.BIN") == 0 and a.remove("C:/F") == 0 and a.remove("C:/X") == 0 and a.remove("C:/EMPTY") == 0
    a.unmount(0); r = clean(d); assert not r.items and r.free == r.clusters
    return "%d clusters" % r.clusters


def test_root(seed):
    """the main folder of FAT16 cannot grow"""
    a, d = fresh([STORE, 40000][seed]); most = [112, 512][seed]; n = 0
    while a.put("C:/%d.TXT" % n, b"%d" % n) == 0: n += 1
    assert n == most and a.put("C:/X.TXT", b"") == a.make("C:/X") == E_FULL and len(a.list("C:/")) == most; clean(d)
    for i in range(0, 48): assert a.remove("C:/%d.TXT" % i) == 0
    # 17 entries need two whole sectors
    assert a.make("C:/A folder with a long name") == 0 and a.put("C:/A folder with a long name/%s.txt" % ("y" * 200), b"y") == 0
    assert a.put("C:/%s.txt" % ("x" * 180), b"x") == 0 and a.put("C:/%s.txt" % ("z" * 200), b"z") == E_FULL
    assert a.rename("C:/60.TXT", "C:/A folder with a long name/60.TXT") == 0 and a.get("C:/A folder with a long name/60.TXT") == b"60"
    assert a.info("C:/60.TXT") == E_NOT_THERE; a.unmount(0); clean(d); return "%d entries" % n


def test_large_folder(seed):
    """a folder with thousands of entries, up to the limit of the format"""
    a, d = fresh(200000); assert a.make("C:/D") == 0; n = [260, 65536 - 2][seed]
    if seed:                                    # filled by Python: 65534 files without content
        r = check(d.img); c = r.items["/D"].clusters[0]; e = bytes(d.img.read(r.sector(c), r.per_cluster))[:64]
        raw = e + b"".join(struct.pack("<11sBBBHHHHHHHI", b"F%07dBIN" % i, 32, 0, 0, 0, 33, 33, 0, 0, 33, 0, 0) for i in range(n - 1))
        raw += bytes(-len(raw) % r.cluster_bytes)
        a.unmount(0); l = [c] + list(range(1000, 1000 + len(raw) // r.cluster_bytes - 1)); fat = bytearray(d.img.read(r.fat_start, r.fat_size))
        for i, x in enumerate(l):
            struct.pack_into("<H", fat, 2 * x, l[i + 1] if i + 1 < len(l) else 0xFFFF)
            d.img.write(r.sector(x), raw[i * r.cluster_bytes:(i + 1) * r.cluster_bytes])
        for i in range(2): d.img.write(r.fat_start + i * r.fat_size, bytes(fat))
        clean(d); assert a.mount(0, d) == 0 and a.put("C:/D/LAST.TXT", b"!") == 0 and a.put("C:/D/ONE.TXT", b"") == E_FULL and a.get("C:/D/LAST.TXT") == b"!"
        assert a.remove("C:/D/F0000000.BIN") == 0 and a.put("C:/D/ONE.TXT", b"1") == 0; assert len(a.list("C:/D")) == n
    else:
        for i in range(n): assert a.put("C:/D/File with number %d.txt" % i, b"%d" % i) == 0
        for i in range(0, n, 2): assert a.remove("C:/D/File with number %d.txt" % i) == 0
        k = len(check(d.img).items["/D"].clusters)
        for i in range(0, n, 2): assert a.put("C:/D/Other file no. %d.txt" % i, b"%d" % i) == 0
        assert len(check(d.img).items["/D"].clusters) <= k + 1, "gaps are not used"
        assert len(a.list("C:/D")) == n and all(a.get("C:/D/Other file no. %d.txt" % i) == b"%d" % i for i in range(0, n, 2))
    a.unmount(0); clean(d); return "%d entries" % n


def test_4gb(seed):
    """a file ends at 0xFFFFFFFF bytes"""
    t = {"BIG.AVI": Sparse(0xFFFFFF00), "SMALL.TXT": b"small"}; b = Build(random.Random(seed), 32, 64, 150000, t, scatter=0.001, rubbish=False, info="right")
    a = Arm(); d = Disk(b.img); assert a.mount(0, d) == 0
    f = a.open("C:/BIG.AVI", READ | WRITE | APPEND)
    assert a.size(f) == a.tell(f) == 0xFFFFFF00 and a.write(f, b"A" * 256) == E_FULL and a.write(f, b"B" * 255) == 255 and a.write(f, b"C") == E_FULL
    assert a.size(f) == 0xFFFFFFFF
    assert a.seek(f, 0xFFFFFF00) == 0 and a.read(f, 1000) == b"B" * 255 and a.read(f, 1) == b"" and a.seek(f, 0xFFFFFFFE) == 0 and a.write(f, b"DD") == E_FULL
    assert a.write(f, b"D") == 1 and a.reserve(f, 0xFFFFFFFF) == 0
    assert a.seek(f, 0x80000000) == 0 and a.write(f, b"E" * 100000) == 100000 and a.seek(f, 0x7FFFFFFF) == 0 and a.read(f, 3) == b"\0EE" and a.seek(f, 5) == 0
    assert a.read(f, 5) == bytes(5) and a.close(f) == 0; r = clean(d); assert r.items["/BIG.AVI"].size == 0xFFFFFFFF
    f = a.open("C:/SMALL.TXT", WRITE)
    assert a.seek(f, 0xFFFFFFFF) == 0 and a.write(f, b"") == 0 and a.write(f, b"1") == E_FULL and a.size(f) == 5 and a.close(f) == 0
    assert a.info("C:/BIG.AVI")[1] == 0xFFFFFFFF
    assert a.remove("C:/BIG.AVI") == 0; a.unmount(0); r = clean(d); return "%d clusters given back" % (r.free - b.free)


# ---------------------------------------------------------------- random operations against the model

def test_random(seed):
    rng = random.Random(seed); names = None; full = rng.random() < 0.3; kind = rng.random()
    if kind < 0.55:
        gaps = rng.random() < 0.3
        t = random_tree(rng, files=70, largest=60000) if gaps else random_tree(rng, files=30, largest=20000, wide=rng.choice([0, 0, 60]))
        a, d, b = crowded(rng, t, 2500) if gaps else built(rng, t)
        root = from_tree(t); what = "FAT%d, %d sectors a cluster%s" % (b.kind, b.per, ", many small gaps" if gaps else "")
    else: n = rng.choice([STORE, 6700]) if kind < 0.8 else rng.choice([20000, 100000, 600000, 5000000]); a, d = fresh(n); root = None; what = "%d sectors" % n
    # few names: they meet often
    if rng.random() < 0.3:
        names = ["A", "B.TXT", "a longer name", "Another long name.jpg", "x" * 150, "y" * 220 + ".txt", "z" * 255, "\u00e4", "VP000001.JPG", "vp000002.jpg"]
    p = Player(a, 0, d, rng, root, names=names, largest=rng.choice([3000, 70000, 300000]), weights=dict(remove=15, make=8, open=20) if rng.random() < 0.3 else None)
    if full and d.sectors < 100000:             # little room is left
        n = max(0, a.drive_info(0)["free_kb"] * 1024 - rng.randrange(400000)); f = a.open("C:/FILLER.BIN", WRITE | CREATE); assert a.reserve(f, n) == 0; left = n
        while left: k = min(left, 1 << 20); assert a.write(f, bytes(k)) == k; left -= k
        assert a.close(f) == 0; from fat_model import File; p.root.names["FILLER.BIN"] = ("FILLER.BIN", File(bytes(n)))
        p.root.names["FILLER.BIN"][1].protected = True; assert a.protect("C:/FILLER.BIN", True) == 0
    for i in range(1200):
        p.step()
        if i % 200 == 199: p.verify()
    r = p.end(); assert not a.mem_used(), "memory is missing"
    if kind < 0.55 and b.kind == 32:
        x, y = (array.array("I", f) for f in (b.raw_fat, d.img.read(r.fat_start, r.fat_size)))
        assert all(i >> 28 == j >> 28 for i, j in zip(x, y)), "the upper 4 bits do not belong to us"
    assert a.stack_used() < 800, a.stack_used(); return "%s, %d items at the end, %d times full, stack %d" % (what, len(r.items), p.full, a.stack_used())


# ---------------------------------------------------------------- power failures

def judge(img, states, copies):
    """What a power failure has left. states: the file system may look like any of these, or like a mixture. Lost clusters, parts of long names without
    an owner and chains that are longer than the file are allowed. Result: the paths"""
    for copy in range(copies):
        if copy and not r.copies: break         # both are equal
        r = check(img, copy=copy); assert not r.damage and not r.info, str(r); assert all(any(p in s for s in states) for p in r.items), "a name from nowhere"
        for p in states[0]: assert p in r.items or not all(p in s for s in states), p + " is missing"
        for p, x in r.items.items():
            data = None if x.folder else r.data(img, p); assert any(same(data, s[p]) for s in states if p in s), "%s: wrong content, %d bytes" % (p, x.size)
    return r.items


@contextlib.contextmanager
def some_of(img, writes, chosen):
    """the disk with a part of the writes; afterwards it is as before"""
    old = [(s, img.read(s)) for s, _ in writes]
    for k, (s, data) in enumerate(writes):
        if chosen(k): img.write(s, data)
    yield img
    for s, data in old: img.write(s, data)


def same(data, saved):
    if data is None or saved is None: return data is saved
    old, touched = saved
    if data == old: return True
    if len(data) != len(old): return False
    at = 0
    for a, b in sorted(touched) + [(len(old), 0)]:
        if data[at:a] != old[at:a]: return False
        at = max(at, b)
    return True


def test_power(seed):
    """after every single write, and after every flush with any part of the writes that follow it"""
    rng = random.Random(seed); root = None; copies = 2
    if seed % 4 == 0: a, d = fresh(STORE); copies = 1
    elif seed % 4 == 1: t = random_tree(rng, files=60, largest=50000, depth=1); a, d, b = crowded(rng, t, 300); root = from_tree(t)
    else:
        t = random_tree(rng, files=12, largest=6000, depth=2); copies = rng.choice([1, 2, 2])
        a, d, b = built(rng, t, 32 if seed % 4 == 3 else 16, per=rng.choice([1, 2, 8]), copies=copies, info=rng.choice(["right", "unknown"])); root = from_tree(t)
    p = Player(a, 0, d, rng, root, largest=9000, weights=dict(read=0, list=0, info=0, remount=0.5, sync=6, close=14, rename=14, remove=8, make=5, protect=2))
    start = d.img.copy(); d.log = []; states = [(0, durable(p.root), ("",))]
    while len(d.log) < (700 if seed % 4 == 3 else 1500):
        p.step(); states.append((len(d.log), durable(p.root), next((h for h in reversed(p.history) if h[0] != "full"), ("",))))
    img = start.copy(); op = cuts = nameless = mixed = begin = first = 0; base = start; writes = []
    for k, w in enumerate(d.log, 1):
        while states[op][0] < k: op += 1
        if w:
            img.write(*w); writes += [(w[0] + i, w[1][i * 512:i * 512 + 512]) for i in range(len(w[1]) // 512)]; cuts += 1
            items = judge(img, [states[op][1]] if k == states[op][0] else [states[op - 1][1], states[op][1]], copies); what = states[op][2]
            if what[0] == "rename" and what[1] not in items and what[2] not in items and what[1] in states[op - 1][1] and what[2] in states[op][1]: nameless += 1
            if cuts % 97 == 0: go_on(img, copies)
        elif writes:
            for part in rng.sample([0.05, 0.3, 0.5, 0.7, 0.95], 2):
                mixed += 1
                with some_of(base, writes, lambda k: rng.random() < part) as broken:
                    judge(broken, [states[i][1] for i in range(max(first - 1, 0), op + 1)], copies)
            for s, data in writes: base.write(s, data)
            writes = []; first = op
    return "%d writes, %d mixtures, in %d of them a file that was being renamed had no name" % (cuts, mixed, nameless)


def haunt(b):
    """Everything that is not in use gets full of entries that would do harm if they came to life: they point to clusters of a file."""
    r = check(b.img); first = r.items["/A.BIN"].clusters[0]; fat = Raw(b.img, r).fat
    ghost = struct.pack("<11sBBBHHHHHHHI", b"GHOST   BIN", 32, 0, 0, 0, 33, 33, first >> 16, 0, 33, first & 0xFFFF, 512)
    sectors = lambda l: [r.sector(c) + i for c in l for i in range(r.per_cluster)]
    for l in [range(r.root_start, r.data_start) if r.kind == 16 else sectors(r.root_clusters)] + [sectors(x.clusters) for x in r.items.values() if x.folder]:
        raw = b"".join(b.img.read(s) for s in l); end = next(i for i in range(0, len(raw), 32) if not raw[i]) + 32; raw = raw[:end] + ghost * ((len(raw) - end) // 32)
        for i, s in enumerate(l): b.img.write(s, raw[i * 512:i * 512 + 512])
    for start in (2, r.clusters // 2):
        for s in sectors([c for c in range(start, r.clusters + 2) if not fat[c]][:1000]): b.img.write(s, ghost * 16)


def test_order(seed):
    """one operation of every kind; the writes between two flushes reach the medium in every possible combination"""
    kind = 32 if seed == 2 else 16; rng = random.Random(seed); new = "C:/A new file with a long name.txt"; other = "C:/Another folder/"; long = "C:/" + "x" * 210
    t = {"A.BIN": b"a" * 9000, "B.TXT": b"b", "Folder": {"C.TXT": b"c" * 3000, "Inside": {"D.TXT": b"d"}}, "Another folder": {}}
    b = Build(rng, kind, 1 if kind == 16 else 2, 4200 if kind == 16 else 65600, t, info="right", rubbish=False); haunt(b)
    a = Arm(); d = Disk(b.img); assert a.mount(0, d) == 0
    def create(path): return lambda: a.close(a.open(path, WRITE | CREATE))
    def write(path, mode, n): f = a.open(path, WRITE | mode); assert f > 0 and a.write(f, b"n" * n) == n; return a.close(f)
    def too_much(): f = a.open("C:/A.BIN", WRITE | APPEND); assert a.write(f, b"m" * 10240) == E_FULL and a.write(f, b"m" * 1500) == 1500; return a.close(f)
    if seed == 3:                               # twelve gaps of one cluster, far apart, are all that is free, and more than a file remembers
        for i in range(24): assert a.put("C:/S%d" % i, b"s" if i % 2 == 0 else b"s" * 50000) == 0
        n = a.drive_info(0)["free_kb"] * 1024; f = a.open("C:/FILL", WRITE | CREATE); assert a.reserve(f, n) == 0 and a.write(f, bytes(n)) == n and a.close(f) == 0
        for i in range(0, 24, 2): assert a.remove("C:/S%d" % i) == 0
        todo = [too_much]
    else:
        todo = [create(new), lambda: write(new, 0, 5000), lambda: write(new, APPEND, 3000), lambda: write(new, APPEND, 10), create(other + "Big.bin"),
                lambda: write(other + "Big.bin", 0, 280000), lambda: write(new, APPEND, 3000),              # its clusters are far away from the others
                lambda: a.close(a.open("C:/A.BIN", WRITE | EMPTY)) * 0, lambda: a.sync_drive(0), lambda: a.make("C:/New folder with a long name"),
                lambda: a.rename("C:/B.TXT", "C:/Renamed, and now it has a long name.txt"), lambda: a.rename("C:/Folder/C.TXT", other + "Moved.txt"),
                lambda: a.rename("C:/Folder/Inside", "C:/New folder with a long name/Outside"), lambda: a.rename("C:/Folder", other + "Folder"),
                lambda: a.protect(new, True), lambda: a.protect(new, False), create(long), lambda: write(long, 0, 700), lambda: a.rename(long, long + "y"),
                lambda: a.remove(long + "y")]
        todo += [create("C:/F%d.TXT" % i) for i in range(20)] + [create(other + "File number %d, one of many.txt" % i) for i in range(12 if kind == 16 else 3)]
        # a cluster that is full to the last entry
        g = [create("C:/New folder with a long name/G%d" % i) for i in range(16 if kind == 16 else 32)]; todo += [lambda: sum(f() for f in g[:-7])] + g[-7:]
        todo += [lambda i=i: a.make("C:/D%d" % i) for i in range(5)]
        todo += [lambda: a.remove(new), lambda: a.remove(other + "Folder"), lambda: a.remove("C:/A.BIN")]
    look = lambda: {p: x if x is None else (x, ()) for p, x in a.tree().items()}
    base = b.img.copy(); states = [look()]; writes = []; first = tried = 0; d.log = []
    for i, f in enumerate(todo + [lambda: a.sync_drive(0)]):
        r = f(); assert r == 0, (i, r); states.append(look()); log = list(d.log); d.log.clear()
        assert not log or log[-1] is None or i == 7, "it is not on the medium yet"                      # 7: only free clusters are missing
        for j, w in enumerate(log, 1):
            if w: writes += [(w[0] + k, w[1][k * 512:k * 512 + 512]) for k in range(len(w[1]) // 512)]; continue
            n = len(writes); limit = 6 if kind == 16 else 3                                         # nothing at all: that was the state before
            for mask in range(1, 1 << n) if n <= limit else [1 << k for k in range(min(n, 20))] + [rng.getrandbits(n) for _ in range(20)] + [(1 << n) - 1]:
                tried += 1
                with some_of(base, writes, lambda k: mask >> k & 1) as img: judge(img, states[first:], 2)
            for x in writes: base.write(*x)
            writes = []; first = i + 1 if j == len(log) else i                                      # up to here everything is safe
    a.unmount(0); r = check(d.img); assert not r.damage and not r.info and not r.copies, str(r); return "FAT%d, %d combinations" % (kind, tried)


def go_on(img, copies):
    """Life after a power failure: everything can be read, changed and removed. If it came between the two copies of the FAT, the second one stays old
    until something in the same sector changes."""
    img = img.copy(); d = Disk(img); a = Arm(); assert a.mount(0, d) == 0; before = check(img); t = a.tree()
    assert t == {p: None if x.folder else before.data(img, p) for p, x in before.items.items()}
    assert isinstance(a.drive_info(0), dict) and a.put("C:/after the power failure.txt", b"1" * 3000) in (0, E_FULL)
    for p in sorted(t, reverse=True): a.protect("C:" + p, False); assert a.remove("C:" + p) == 0, p
    a.unmount(0); r = check(img)
    assert not r.damage and not r.info and r.copies <= before.copies and r.lost <= before.lost + sum(len(before.items[p].clusters) for p in t), str(r)
    assert len(r.items) <= 1, str(r)


# ---------------------------------------------------------------- damaged file systems

class Raw:
    """the simplest view of a file system that may be broken; geometry from before it was broken"""
    def __init__(self, img, r):
        self.img, self.r, self.wide = img, r, r.kind == 32; self.read_fat()
        self.root = struct.unpack_from("<I", img.read(r.start), 44)[0] if self.wide else 0

    def read_fat(self): f = self.img.read(self.r.fat_start, self.r.fat_size); self.fat = array.array("I" if self.wide else "H", f)
    def next(self, c): return self.fat[c] & 0x0FFFFFFF

    def chain(self, c):
        """ends also where it leads into the main folder"""
        l, seen = [], set()
        while 2 <= c < self.r.clusters + 2 and c not in seen and not (l and c == self.root): seen.add(c); l.append(c); c = self.next(c)
        return l

    def folder(self, path):
        """clusters and sectors of a folder"""
        first = self.root
        for name in [x for x in path.split("/") if x]: first = self.first((self.entries(first, name) or [None])[0])
        l = self.chain(first)
        return l, [self.r.sector(c) + i for c in l for i in range(self.r.per_cluster)] if first else range(self.r.root_start, self.r.data_start)

    def first(self, e):
        c = struct.unpack_from("<H", e, 26)[0] | (struct.unpack_from("<H", e, 20)[0] << 16 if self.wide else 0) if e else 0
        return c if c != self.root else 0

    def entries(self, first, name):
        """all with this name; a broken file system may have several"""
        parts, found = [], []
        for s in [self.r.sector(c) + i for c in self.chain(first) for i in range(self.r.per_cluster)] if first else range(self.r.root_start, self.r.data_start):
            raw = self.img.read(s)
            for e in (raw[i:i + 32] for i in range(0, 512, 32)):
                if not e[0]: return found
                if e[0] != 0xE5 and e[11] & 0x3F == 15: parts = ([] if e[0] & 0x40 else parts) + [e]; continue
                if e[0] not in (0xE5, 0x2E) and not e[11] & 8 and fold(name) in (fold(self.long(parts, checksum(e[:11]))), fold(self.short(e))): found.append(e)
                parts = []
        return found

    def long(self, parts, sum_):
        """like fat_check.assemble, but does not mind mistakes that do no harm"""
        if not parts or [e[0] & 0x3F for e in parts] != list(range(len(parts), 0, -1)) or len(parts) > 20 or any(e[13] != sum_ for e in parts): return ""
        raw = b"".join(e[1:11] + e[14:26] + e[28:32] for e in reversed(parts)); units = struct.unpack("<%dH" % (len(raw) // 2), raw) + (0,)
        return struct.pack("<%dH" % units.index(0), *units[:units.index(0)]).decode("utf-16-le", "surrogatepass")

    def short(self, e):
        b, x = e[:8].rstrip(b" "), e[8:11].rstrip(b" ")
        return "".join(chr(c) if 32 <= c < 127 and c not in (47, 92) else "?" for c in b + (b"." + x if x else b"")) or "?"


def harm(rng, img, r, boot):
    """a few random changes"""
    items = list(r.items.values()); used = [c for x in items for c in x.clusters]; folders = [x for x in items if x.folder]; width = r.kind // 8
    if width == 4: used += r.root_clusters * 5
    form = "<H" if width == 2 else "<I"; done = []
    def patch(sector, offset, data): s = bytearray(img.read(sector)); s[offset:offset + len(data)] = data; img.write(sector, bytes(s[:512]))
    odd = lambda: rng.choice([0, 1, 2, 0xFF, 0xFFFF, 0x7FFFFFFF, 0xFFFFFFFF, 0xFFF6, 0xFFF7, 0x0FFFFFF7, r.clusters + 1, r.clusters + 2,
                              rng.getrandbits(32), rng.getrandbits(16), rng.randrange(r.clusters + 2)])
    fields = [11, 13, 14, 16, 17, 19, 21, 22, 32, 36, 40, 42, 44, 48, 50, 510]                      # of the boot sector
    for _ in range(rng.choice([1, 1, 2, 3, 6, 20])):
        k = rng.random()
        if boot and k < 0.7:
            if r.start and rng.random() < 0.2: sector, at, n = 0, rng.randrange(446, 512), rng.choice([1, 4])
            else: sector, at, n = r.start, rng.choice(fields + [rng.randrange(512)]), rng.choice([1, 2, 4])
            done.append(("boot", sector, at))
            patch(sector, min(at, 512 - n), (odd() & 0xFFFFFFFF).to_bytes(4, "little")[:n])
        elif k < 0.6:
            c = rng.choice(used); to = rng.choice([odd(), rng.choice(used), c, c + 1, 0, end_mark(r)]); done.append(("fat", c, to))
            for i in range(rng.choice([1, 2])):
                patch(r.fat_start + i * r.fat_size + c * width // 512, c * width % 512, (to & (0xFFFF if width == 2 else 0xFFFFFFFF)).to_bytes(width, "little"))
        else:
            c = rng.choice(folders).clusters if folders and rng.random() < 0.5 else None
            sector = r.sector(rng.choice(c)) if c else r.root_start + rng.randrange(2) if r.kind == 16 else r.sector(r.root_clusters[0])
            e = rng.randrange(16) * 32; done.append(("folder", sector, e // 32))
            if rng.random() < 0.1: img.write(sector, rng.randbytes(512))
            else:
                at, n = rng.choice([(26, 2), (26, 2), (28, 4), (11, 1), (0, 1), (13, 1), (20, 2), (rng.randrange(32), 1)])
                patch(sector, e + at, (rng.choice([odd(), rng.choice(used)]) & 0xFFFFFFFF).to_bytes(4, "little")[:n])
    return done


def end_mark(r): return 0xFFFF if r.kind == 16 else 0x0FFFFFFF


def test_damage(seed):
    """broken file systems: every call comes back soon, and nothing is written where the operation has no business"""
    rng = random.Random(seed); wide = seed % 4 == 3; t = random_tree(rng, files=14, largest=9000, depth=2)
    b = Build(rng, 32 if wide else 16, rng.choice([1, 2, 8]), 65600 if wide else 4200, t, table=rng.random() < 0.7, rubbish=True)
    good = check(b.img); assert not good.damage; a = Arm(); a.limit = 60_000_000; refused = calls = errors = most = 0; many = 60 if wide else 250
    for i in range(many):
        boot = rng.random() < 0.3; img = b.img.copy(); what = harm(rng, img, good, boot); d = Disk(img); raw = Raw(img, good); allowed = set(); area = []

        def do(f, *args, touch=()):
            """touch: (path of a folder or None, name in it or None): where this call may write something"""
            nonlocal calls, errors, most
            calls += 1; d.budget = 12000; allowed.clear()
            if not boot:
                raw.read_fat(); before = raw.fat
                for path, name in touch:
                    l, sectors = raw.folder(path); allowed.update(l); allowed.update(-s for s in sectors if not l)
                    if name: allowed.update(c for e in raw.entries(l[0] if l else 0, name) for c in raw.chain(raw.first(e)))
            r = f(*args); most = max(most, 12000 - d.budget)
            if not boot:
                raw.read_fat()
                changed = [c for c in range(2, good.clusters + 2) if before[c] != raw.fat[c]] if before != raw.fat else []
                assert all(not before[c] & 0x0FFFFFFF or c in allowed for c in changed), "the FAT entry of something else has changed"
            errors += isinstance(r, int) and r < 0; assert not isinstance(r, int) or r >= 0 or r in (E_BAD_DATA, E_FULL, E_BUSY, E_NOT_THERE), r; return r

        def guard(sector, data):
            for n in range(sector, sector + len(data) // 512):
                if boot: assert any(x <= n < y or n == z for x, y, z in area), "sector %d" % n
                elif n < good.data_start: assert good.fat_start <= n < good.root_start or -n in allowed or wide and n == good.start + 1, "sector %d" % n
                else: c = (n - good.data_start) // good.per_cluster + 2; assert not raw.next(c) or c in allowed, "cluster %d belongs to something else" % c
        try:
            for start in {0, *(struct.unpack_from("<I", img.read(0), 454 + 16 * k)[0] for k in range(4))}:
                if start < img.sectors:
                    x = img.read(start); n = struct.unpack_from("<H", x, 19)[0] or struct.unpack_from("<I", x, 32)[0]
                    area.append((start + max(1, struct.unpack_from("<H", x, 14)[0]), min(start + n, img.sectors), start + struct.unpack_from("<H", x, 48)[0]))
            d.guard = guard; e = do(a.mount, 0, d)
            if e: refused += 1; assert not a.mem_used(); continue
            info = do(a.drive_info, 0); folders, files, everything = [""], [], []
            for path in folders:
                h = do(a.folder_open, "C:" + (path or "/"))
                if h < 0: continue
                for _ in range(150):
                    x = do(a.folder_next, h)
                    if not isinstance(x, tuple): break
                    everything.append((path, x[0])); (folders if x[2] and len(folders) < 12 else files).append(path + "/" + x[0])
                a.folder_close(h)
            split = lambda p: tuple(p.rsplit("/", 1)); data = rng.randbytes(9000)
            for p in rng.sample(files, min(3, len(files))):
                h = do(a.open, "C:" + p, READ)
                if h > 0: n = a.size(h); [(a.seek(h, x), do(a.read, h, 5000)) for x in (0, n // 2, max(n - 100, 0))]; assert a.close(h) == 0
            for mode in (WRITE | APPEND, READ | WRITE, WRITE | EMPTY, WRITE | CREATE):
                p = rng.choice(files) if files and mode != WRITE | CREATE else rng.choice(folders) + "/a new file %d.txt" % mode; where = [split(p)]
                h = do(a.open, "C:" + p, mode, touch=where)
                if h > 0:
                    if mode == READ | WRITE: a.seek(h, rng.randrange(min(a.size(h), 20000) + 1))
                    do(a.write, h, data[:rng.choice([10, 700, 9000])], touch=where); do(a.close, h, touch=where)
            do(a.make, "C:" + rng.choice(folders) + "/new folder", touch=[(f, "new folder") for f in folders])
            for _ in range(2):
                if everything:
                    x = rng.choice(everything); to = rng.choice(folders); do(a.rename, "C:%s/%s" % x, "C:%s/new name %d.txt" % (to, _), touch=[x, (to, None)])
                    x = rng.choice(everything); do(a.remove, "C:%s/%s" % x, touch=[x])
            do(a.sync_drive, 0); a.unmount(0); assert not a.mem_used()
        except Exception as e: raise AssertionError("change %d %s: %s in %s" % (i, what, e, a.last)) from e
    return "%d file systems, %d refused, %d calls, %d errors, at most %d calls of the disk for one" % (many, refused, calls, errors, most)


def test_main_folder(seed):
    """FAT32: whatever leads into the main folder, writing and removing must not destroy it"""
    t = {"A.BIN": b"a" * 3000, "Folder": {"B.TXT": b"b" * 10, "C": {}}, "D.TXT": b"d" * 5000}
    for case in ("chain", "chain, then more data", "entry"):
        b = Build(random.Random(seed), 32, 2, 65700, t, table=False); img = b.img; r = check(img); x = r.items["/A.BIN"]; root = r.root_clusters[0]
        first = root if case == "entry" else x.clusters[0]; last = x.clusters[-1] * 4
        if case != "entry":
            for s in (r.fat_start, r.fat_start + r.fat_size): f = bytearray(img.read(s, r.fat_size)); struct.pack_into("<I", f, last, root); img.write(s, bytes(f))
        name = b"".join(p.encode().ljust(n) for p, n in zip(x.short.split("."), (8, 3))); found = 0
        for s in [r.sector(c) + i for c in r.root_clusters for i in range(2)]:
            e = bytearray(img.read(s)); i = e.find(name)
            if i >= 0 and not found:            # the size says that this is right
                struct.pack_into("<H", e, i + 20, first >> 16); struct.pack_into("<HI", e, i + 26, first & 0xFFFF, 9000); img.write(s, bytes(e)); found = 1
        a = Arm(); d = Disk(img); assert found and a.mount(0, d) == 0; f = a.open("C:/A.BIN", READ | WRITE)
        if case == "entry": assert f == E_BAD_DATA, f
        else:
            assert a.seek(f, 4096) == 0 and a.read(f, 100) == a.write(f, b"x" * 4000) == E_BAD_DATA and a.close(f) in (0, E_BAD_DATA)
        if case == "chain, then more data": f = a.open("C:/A.BIN", WRITE | APPEND); assert a.write(f, b"x" * 9000) == E_BAD_DATA and a.close(f) == 0
        assert a.remove("C:/A.BIN") == 0 and a.put("C:/New.bin", b"n" * 20000) == 0; a.unmount(0); r = check(img); assert not r.damage, str(r)
        a = Arm(); assert a.mount(0, Disk(img)) == 0
        assert a.tree() == {**{p: x for p, x in flat_tree(t).items() if p != "/A.BIN"}, "/New.bin": b"n" * 20000}
    return "ok"


# ---------------------------------------------------------------- failures

def scenario(a):
    """a bit of everything, whatever the answers are; result: files that could not be closed"""
    a.make("C:/New folder"); a.put("C:/New folder/A new file with a long name.jpg", b"n" * 5000); f = a.open("C:/VIDEO.AVI", WRITE | CREATE)
    if f > 0: a.reserve(f, 300000); a.write(f, b"v" * 100000); a.sync(f); a.write(f, b"v" * 50000); a.close(f)
    f = a.open("C:/Old file 0.txt", WRITE | APPEND)
    if f > 0: a.write(f, b"+" * 6000); a.close(f)
    f = a.open("C:/Old file 1.txt", READ | WRITE)
    if f > 0: a.read(f, 700); a.seek(f, 1000); a.write(f, b"-" * 2000); a.seek(f, 9000); a.write(f, b"-"); a.close(f)
    a.rename("C:/Old file 2.txt", "C:/Folder/Moved.txt"); a.rename("C:/Old file 3.txt", "C:/Renamed file 3.txt"); a.rename("C:/Folder/Inside", "C:/Outside")
    a.remove("C:/Old file 4.txt"); a.protect("C:/Old file 5.txt", True)
    a.list("C:/"); a.drive_info(0); a.get("C:/Old file 6.txt"); f = a.open("C:/Old file 7.txt", WRITE | EMPTY)
    if f > 0: a.write(f, b"7")
    g = a.folder_open("C:/Folder"); return [f] if f > 0 else [], [g] if g > 0 else []


def test_failures(seed):
    """the disk fails once or for ever, the card is pulled out, or there is no memory, at every possible moment"""
    mode = ["once", "for ever", "pulled out", "no memory"][seed % 4]; rng = random.Random(seed)
    tree = {"Old file %d.txt" % i: bytes([65 + i]) * (3000 + 100 * i) for i in range(12)}
    tree["Folder"] = {"Inside": {"Deep.txt": b"d" * 3000}, "B.TXT": b"b" * 700}
    b = Build(rng, 32 if seed >= 4 else 16, 2, 65600 if seed >= 4 else 4200, tree, scatter=0.3, rubbish=False, info="right"); n = runs = stale = 0
    step = 5 if seed >= 4 else 1; old = flat_tree(tree)
    while True:
        n += rng.randrange(1, 2 * step); d = Disk(b.img.copy()); a = Arm(); assert a.mount(0, d) == 0; count = [0]; runs += 1; last = []; log = []
        failed = []; r0 = check(b.img)
        def fail(kind, sector, k):
            count[0] += 1; bad = count[0] == n or count[0] > n and mode != "once"
            if bad and mode == "pulled out": d.gone = True
            if bad: failed.append(kind)
            if bad and kind == "w" and (sector < r0.data_start or sector in table): last.append(count[0])
            elif kind == "w" and last and (sector < r0.data_start or sector in table): log.append((count[0], sector))
            return bad
        table = {r0.sector(c) + i for x in r0.items.values() if x.folder for c in x.clusters for i in range(2)}
        if mode == "no memory": a.w32(a.sym["test_mem_left"], n)
        else: d.fail = fail
        files, folders = scenario(a); a.w32(a.sym["test_mem_left"], 0); a.unmount(0, mode == "pulled out")
        for f in files: assert a.close(f) in (0, E_NOT_THERE)
        for f in folders: assert a.folder_next(f) == E_NOT_THERE; a.folder_close(f)
        assert not a.mem_used(), a.mem_used(); assert not log, "written after a failure: %s" % log[:5]
        for copy in range(2):
            r = check(d.img, copy=copy)
            # a moved folder is worth more than its ".."
            if mode == "once" and failed == ["r"] and len(r.damage) == 1 and "Outside: .. points to" in r.damage[0]:
                r.damage = []; stale += not copy
            assert not r.damage and not r.info, "failure %d: %s" % (n, r)
            for p in ["/Old file %d.txt" % i for i in (6, 8, 9, 10, 11)] + ["/Folder/B.TXT"]: assert r.data(d.img, p) == old[p], "failure %d: %s" % (n, p)
            for p in ("/Old file 0.txt", "/Old file 1.txt"): assert r.data(d.img, p)[:1000] == old[p][:1000]
        assert mode == "no memory" or r.lost < 200
        if mode == "no memory" and n > 20 or mode != "no memory" and count[0] < n:
            if mode == "no memory": return "no memory: %d runs" % runs
            return "%s: %d runs, %d calls of the disk%s" % (mode, runs, count[0], ", %d times a folder kept its old '..'" % stale if stale else "")


# ---------------------------------------------------------------- several threads

def test_threads(seed):
    """three threads on two drives, interrupted at any instruction"""
    rng = random.Random(seed); a, d = fresh(100000); e = Disk(Image(STORE))
    assert a.format(1, e) == 0 and a.mount(1, e) == 0 and a.make("C:/T0") == 0 and a.make("C:/T1") == 0; players = [None] * 3
    homes = ["C:/T0", "C:/T1", "D:"]
    def body(i):
        def f(t):
            p = players[i] = Player(t, i // 2, [d, d, e][i], random.Random(seed * 10 + i), largest=20000, weights=dict(remount=0, sync=3)); p.letter = homes[i]
            while p.done < 250: p.step()
            while p.open_files: p.do_close()
        return f
    s = Threads(a, rng); s.run([body(i) for i in range(3)]); assert a.sync_drive(0) == a.sync_drive(1) == 0; want = [{}, {}]
    for p, h in zip(players, homes): want[h[0] == "D"].update({h[2:] + k: v for k, v in fat_model.flat(p.root).items()}, **({h[2:]: None} if h[2:] else {}))
    for x, w in zip((d, e), want): r = clean(x); assert {p: None if y.folder else r.data(x.img, p) for p, y in r.items.items()} == w
    a.unmount(0); a.unmount(1); assert not a.mem_used() and s.waits > 100; return "%d times another thread went on, %d times one had to wait" % (s.switches, s.waits)


# ---------------------------------------------------------------- the internal store

def blocks(log):
    """how often a block of 8 sectors has to be written to the flash"""
    n, now = 0, None
    for w in log:
        if w is None: now = None; continue
        for b in range(w[0] // 8, (w[0] + len(w[1]) // 512 - 1) // 8 + 1): n += b != now; now = b
    return n


def test_store(seed):
    """what the usual things cost there; one block takes about 60 ms"""
    a = Arm(); d = Disk(Image(STORE)); d.log = []; out = []
    def cost(name, most, f):
        d.log.clear(); r = f(); assert r is None or r >= 0, (name, r); n = blocks(d.log); out.append("%s %d" % (name, n)); assert n <= most, (name, n)
    def over(path, data, mode):
        f = a.open(path, mode); assert f > 0; assert a.write(f, data) == len(data); return a.close(f)
    cost("format", 8, lambda: a.format(1, d, "STORE")); cost("mount", 0, lambda: a.mount(1, d))
    cost("new file with 200 bytes", 4, lambda: a.put("D:/SETTINGS.BIN", b"s" * 200))
    cost("the same again over the old one", 2, lambda: over("D:/SETTINGS.BIN", b"t" * 200, WRITE))
    cost("with EMPTY", 5, lambda: over("D:/SETTINGS.BIN", b"u" * 200, WRITE | EMPTY))
    cost("100 bytes more", 2, lambda: over("D:/SETTINGS.BIN", b"v" * 100, WRITE | APPEND)); cost("folder", 3, lambda: a.make("D:/DCIM"))
    cost("new file with 100 KB", 29, lambda: a.put("D:/DCIM/PICTURE.JPG", b"p" * 100000))
    cost("rename", 1, lambda: a.rename("D:/DCIM/PICTURE.JPG", "D:/DCIM/PICTURE2.JPG")); cost("protect", 1, lambda: a.protect("D:/DCIM/PICTURE2.JPG", True))
    a.protect("D:/DCIM/PICTURE2.JPG", False); cost("move", 2, lambda: a.rename("D:/DCIM/PICTURE2.JPG", "D:/PICTURE.JPG"))
    cost("remove", 2, lambda: a.remove("D:/PICTURE.JPG")); a.unmount(1); clean(d)
    return "blocks: " + ", ".join(out)


# ---------------------------------------------------------------- the tests themselves

def test_aligned(seed):
    """the emulator does not mind words at odd addresses, the real processor does"""
    rng = random.Random(seed); t = random_tree(rng, files=12, largest=5000, depth=2); a, d, b = built(rng, t, 32 if seed else 16); bad = []; n = [0]
    def look(u, kind, at, size, value, _):
        n[0] += 1
        if at % size: bad.append((hex(u.reg_read(UC_ARM_REG_PC)), hex(at), size))
    a.u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, look); p = Player(a, 0, d, rng, from_tree(t), largest=5000)
    while p.done < 60: p.step()
    p.end(); assert not bad, bad[:5]; return "%d accesses to the memory" % n[0]


def test_checker(seed):
    """fat_check.py finds what it is meant to find"""
    t = {"A long name for a file.txt": b"a" * 5000, "B.TXT": b"b" * 5000, "D": {"E.TXT": b"e" * 5000}}; found = []
    for kind in (16, 32):
        b = Build(random.Random(3), kind, 2, 4200 if kind == 16 else 65600, t, scatter=0, rubbish=False, info="right"); r = check(b.img)
        assert r.clean(), str(r); w = kind // 8; root = r.root_start if kind == 16 else r.sector(r.root_clusters[0])
        A, B, E = (r.items[p].clusters for p in ("/A long name for a file.txt", "/B.TXT", "/D/E.TXT")); raw = b.img.read(root, 2)
        at = lambda n, x: next(i for i in range(0, 1024, 32) if raw[i:i + 11] == b"%-8s%-3s" % (n.encode(), x.encode()) and raw[i + 11] != 15)
        la, lb = (at(*r.items[p].short.split(".")) for p in ("/A long name for a file.txt", "/B.TXT"))

        def broken(want, *changes, fats=2):
            img = b.img.copy()
            for where, value in changes:
                if where[0] == "fat":
                    for i in range(fats):
                        s = r.fat_start + i * r.fat_size + where[1] * w // 512; x = bytearray(img.read(s))
                        x[where[1] * w % 512:where[1] * w % 512 + w] = value.to_bytes(w, "little"); img.write(s, bytes(x))
                else: s = root + where[1] // 512; x = bytearray(img.read(s)); x[where[1] % 512:where[1] % 512 + len(value)] = value; img.write(s, bytes(x))
            q = check(img); assert want(q) and not q.clean(), "%s\n%s" % (changes, q); found.append(1)
        damage = lambda text: lambda q: any(text in x for x in q.damage)
        broken(damage("belongs to"), (("fat", A[0]), B[1])); broken(damage("belongs to"), (("fat", A[2]), A[0]))
        broken(damage("is free"), (("fat", A[1]), 0)); broken(damage("points to"), (("fat", A[1]), r.clusters + 2))
        broken(damage("clusters"), (("fat", A[1]), end_mark(r)))
        broken(lambda q: q.lost == 1 and not q.damage, (("fat", r.clusters), end_mark(r)))
        broken(lambda q: q.copies == 1 and q.lost == 1, (("fat", r.clusters), end_mark(r)), fats=1)
        broken(lambda q: len(q.surplus) == 1, (("root", lb + 28), b"\1\0\0\0")); broken(damage("in 5 clusters"), (("root", lb + 28), b"\xFF\xFF\0\0"))
        broken(lambda q: q.orphans and not q.damage, (("root", la - 32 + 13), bytes([raw[la - 32 + 13] ^ 1])))
        broken(lambda q: q.orphans, (("root", la - 32), b"\7"))
        broken(damage("two entries"), (("root", lb), b"D          \x20"), (("root", lb + 26), b"\0\0"), (("root", lb + 28), bytes(4)))
        broken(damage("attributes"), (("root", lb + 11), b"\xC0"))
        broken(damage("date"), (("root", lb + 24), b"\0\0")); broken(damage("short name"), (("root", lb), b"b"))
        if kind == 32: broken(lambda q: q.info, (("root", (r.start + 1 - root) * 512 + 488), b"\5\0\0\0"))
    return "%d kinds of damage found" % len(found)


# ---------------------------------------------------------------- speed

def test_speed(seed):
    """10 MB in pieces of 32 KB on a new card: no search and no FAT between file_reserve and file_close"""
    a, d = fresh(32 * GB); assert a.make("C:/DCIM") == 0 and a.drive_info(0)["free_kb"] > 30 << 20; f = a.open("C:/DCIM/VP000001.AVI", WRITE | CREATE)
    assert a.reserve(f, 10 << 20) == 0; n = [0]; h = a.u.hook_add(UC_HOOK_BLOCK, lambda u, at, size, x: n.__setitem__(0, n[0] + size // 4)); d.zero()
    data = random.Random(1).randbytes(10 << 20)
    for i in range(320): assert a.write(f, data[i << 15:i + 1 << 15]) == 32768
    assert (d.writes, d.written_sectors, d.reads, d.flushes) == (320, 20480, 0, 0) and all(c[2] == 64 for c in d.calls); w = n[0]; assert a.close(f) == 0
    closing = d.writes - 320, d.reads; f = a.open("C:/DCIM/VP000001.AVI", READ); d.zero(); n[0] = 0
    for i in range(320): assert a.read(f, 32768) == data[i << 15:i + 1 << 15]
    assert (d.writes, d.read_sectors) == (0, 20480 + d.reads - 320); r = n[0], d.reads; a.close(f); f = a.open("C:/DCIM/VP000001.AVI", READ); d.zero()
    for i in range(5): assert a.read(f, 1 << 21) == data[i << 21:i + 1 << 21]
    assert all(c[2] == 256 for c in d.calls if c[2] > 4); big = d.reads; a.close(f); f = a.open("C:/LOG.TXT", WRITE | CREATE); d.zero(); n[0] = 0
    for i in range(10000): assert a.write(f, data[i * 100:i * 100 + 100]) == 100
    small = d.writes + d.reads, n[0] // 10000; a.close(f); a.u.hook_del(h); a.unmount(0); clean(d); assert w / 10240 < 20 and r[0] / 10240 < 20
    return ("write: 320 calls, %.1f instructions/KB, closing %d writes %d reads; read: %d calls, %.1f instructions/KB; in 2 MB pieces %d calls; "
            "100 bytes: %d instructions each, %d calls for 1 MB" % (w / 10240, *closing, r[1], r[0] / 10240, big, small[1], small[0]))


# ---------------------------------------------------------------- all together

TESTS = [("format", len(SIZES)), ("huge", 3), ("refused", 1), ("read", 16), ("unusual", 1), ("dates", 1), ("names", 1), ("full", 4), ("root", 2),
         ("large_folder", 2), ("4gb", 1), ("random", 24), ("power", 8), ("order", 4), ("damage", 16), ("main_folder", 4),
         ("failures", 7), ("threads", 4), ("store", 1), ("aligned", 2), ("checker", 1), ("speed", 1)]


def job(name, seed):
    t = time.time()
    try: return name, seed, True, globals()["test_" + name](seed), time.time() - t
    except Exception: return name, seed, False, traceback.format_exc()[-6000:], time.time() - t


def main():
    want = sys.argv[1] if len(sys.argv) > 1 else ""; first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    many = int(sys.argv[3]) if len(sys.argv) > 3 else None; t = time.time()
    _, sizes = build(); jobs = [(n, s) for n, k in TESTS if want in n for s in range(first, first + many if many else k)]; bad = 0
    with concurrent.futures.ProcessPoolExecutor(min(int(os.environ.get("VP_JOBS", 4)), len(jobs))) as pool:
        for r in [pool.submit(job, *j) for j in jobs]:
            name, seed, good, text, seconds = r.result(); bad += not good
            print("%-4s %-13s %3d  %5.1f s  %s" % ("ok" if good else "BAD", name, seed, seconds, text), flush=True)
    code = ", ".join("%s %d" % (n, c) for n, (c, _) in sizes.items()); total = sum(c for c, _ in sizes.values())
    print("%s, %d of %d tests failed, %.0f s, code %d bytes: %s" % ("BAD" if bad else "ok", bad, len(jobs), time.time() - t, total, code))
    return bad > 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr): s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
