"""Images of memory cards for the tests: written and read here in Python, independent of the file system of the firmware, so that both check each other.

    image = make(64, {"new.bin": data, "DCIM/100VEED/A long name.jpg": data})       # MB; FAT32 in one partition, like a card from the shop
    files = read(image)                                                             # path in capitals -> content; complains about everything that is wrong"""
import struct

START, RESERVED = 2048, 32


def _short(name, taken):
    """8.3 name, and whether the long one is needed, too"""
    base, _, ext = name.rpartition(".") if "." in name else (name, "", "")
    clean = lambda s: "".join(c if c.isascii() and (c.isalnum() or c in "_-") else "_" for c in s.upper()); b, e = clean(base), clean(ext)[:3]; n = 0
    exact = len(b) <= 8 and len(ext) <= 3 and name == (b + "." + e if e else b); short = b[:8].ljust(8) + e.ljust(3)
    while short in taken or (n == 0 and not exact): n += 1; tail = "~%d" % n; short = (b[:8 - len(tail)] + tail).ljust(8) + e.ljust(3)
    taken.add(short); return short.encode(), not exact


def _entries(name, taken, attr, cluster, size):
    short, long = _short(name, taken); out = b""
    if long:
        u = name.encode("utf-16-le"); s = sum = 0
        for c in short: sum = (sum >> 1 | (sum & 1) << 7) + c & 255
        u += b"\0\0" if len(u) % 26 else b""; u = u.ljust(-(-len(u) // 26) * 26, b"\xFF"); n = len(u) // 26
        for i in range(n, 0, -1): p = u[(i - 1) * 26:i * 26]; out += bytes([i | (64 if i == n else 0)]) + p[:10] + b"\x0F\0" + bytes([sum]) + p[10:22] + b"\0\0" + p[22:]
    return out + struct.pack("<11sB8xH4xHI", short, attr, cluster >> 16, cluster & 0xFFFF, size)


def make(mb, files, cluster=512):
    total = mb * 2048; sectors = total - START; spc = cluster // 512; fat = -(-(sectors // spc + 2) * 4 // 512); data = START + RESERVED + 2 * fat
    image = bytearray(total * 512); table = [0x0FFFFFF8, 0x0FFFFFFF]; assert (total - data) // spc >= 65525, "too small for FAT32"
    image[446:462] = struct.pack("<B3sB3s2I", 0, b"\0\2\0", 0x0C, b"\xFE\xFF\xFF", START, sectors); image[510:512] = b"\x55\xAA"

    def store(content):
        """puts it into free clusters, returns the first one"""
        n = max(1, -(-len(content) // cluster)); first = len(table); table.extend(range(first + 1, first + n)); table.append(0x0FFFFFFF); return first, content

    tree = {}
    for path, content in files.items():
        d = tree; *folders, name = path.split("/")
        for f in folders: d = d.setdefault(f, {})
        d[name] = content
    todo = []

    def folder(d, parent):
        first = len(table); room = 2 + sum(2 + len(n) // 13 for n in d); n = -(-room * 32 // cluster); table.extend(range(first + 1, first + n)); table.append(0x0FFFFFFF); taken = set(); out = b""
        if parent is not None: out = struct.pack("<11sB8xH4xHI", b".          ", 16, first >> 16, first & 0xFFFF, 0) + struct.pack("<11sB8xH4xHI", b"..         ", 16, parent >> 16, parent & 0xFFFF, 0)
        else: out = struct.pack("<11sB20x", b"TEST CARD  ", 8)
        for name, c in d.items():
            if isinstance(c, dict): out += _entries(name, taken, 16, folder(c, 0 if parent is None else first), 0)
            elif c: at, _ = store(c); todo.append((at, c)); out += _entries(name, taken, 32, at, len(c))
            else: out += _entries(name, taken, 32, 0, 0)
        todo.append((first, out)); return first

    root = folder(tree, None); assert root == 2
    for at, c in todo: o = (data + (at - 2) * spc) * 512; image[o:o + len(c)] = c
    boot = struct.pack("<3s8sHBHBHHBHHHII", b"\xEB\x58\x90", b"TESTCARD", 512, spc, RESERVED, 2, 0, 0, 0xF8, 0, 63, 255, START, sectors) + struct.pack("<IHHIHH12xBBBI11s8s", fat, 0, 0, root, 1, 6, 0x80, 0, 0x29, 0x12345678, b"TEST CARD  ", b"FAT32   ")
    boot = boot.ljust(510, b"\0") + b"\x55\xAA"; free = (total - data) // spc + 2 - len(table)
    info = (b"RRaA".ljust(484, b"\0") + b"rrAa" + struct.pack("<II", free, len(table))).ljust(508, b"\0") + b"\0\0\x55\xAA"
    for s in 0, 6: image[(START + s) * 512:(START + s + 2) * 512] = boot + info
    t = struct.pack("<%dI" % len(table), *table)
    for i in 0, 1: o = (START + RESERVED + i * fat) * 512; image[o:o + len(t)] = t
    return image


def read(image):
    """all files of a card with FAT16 or FAT32"""
    at = struct.unpack_from("<I", image, 454)[0] if image[446 + 4] else 0; b = at * 512; assert image[b + 510:b + 512] == b"\x55\xAA", "no boot sector"
    size, spc, reserved, fats, entries, small, _, fat = struct.unpack_from("<HBHBHHBH", image, b + 11); total, = struct.unpack_from("<I", image, b + 32); assert size == 512
    fat32 = fat == 0; fat = fat or struct.unpack_from("<I", image, b + 36)[0]; total = small or total; roots = entries * 32 // 512; data = at + reserved + fats * fat + roots; clusters = (total - (data - at)) // spc
    kind = "HI"[fat32]; assert fat32 == (clusters >= 65525) and clusters >= 4085, "%d clusters" % clusters; f = (at + reserved) * 512
    table = [v & 0x0FFFFFFF for v in struct.unpack_from("<%d%s" % (clusters + 2, kind), image, f)]; end = 0x0FFFFFF8 if fat32 else 0xFFF8
    for i in range(1, fats): assert image[f:f + fat * 512] == image[f + i * fat * 512:f + (i + 1) * fat * 512], "the copies of the FAT are not equal"
    used = set(range(2)); out = {}

    def chain(c):
        parts = []
        while c < end:
            assert 2 <= c < clusters + 2, "cluster %X does not exist" % c; assert c not in used, "cluster %X belongs to two files" % c
            used.add(c); o = (data + (c - 2) * spc) * 512; parts.append(image[o:o + spc * 512]); assert table[c], "chain ends in a free cluster"; c = table[c]
        return b"".join(parts)

    def folder(d, path):
        long = []; names = set()
        for i in range(0, len(d), 32):
            e = d[i:i + 32]
            if not e[0]: break
            if e[0] == 0xE5: long = []; continue
            if e[11] == 15: long.append(e); continue
            name = e[:8].rstrip().decode("cp437") + ("." + e[8:11].rstrip().decode("cp437") if e[8:11].strip() else "")
            if long:
                check = 0
                for c in e[:11]: check = (check >> 1 | (check & 1) << 7) + c & 255
                assert [x[0] & 63 for x in long] == list(range(len(long), 0, -1)) and long[0][0] & 64 and all(x[13] == check for x in long), "long name of %s is broken" % name
                name = b"".join(x[1:11] + x[14:26] + x[28:32] for x in reversed(long)).decode("utf-16-le").split("\0")[0]; long = []
            if e[11] & 8 or name in (".", ".."): continue
            name = name.upper(); assert name not in names, "%s twice" % name; names.add(name); hi, lo, n = struct.unpack("<H4xHI", e[20:32]); c = (hi << 16 if fat32 else 0) | lo
            if e[11] & 16: assert n == 0; folder(chain(c), path + name + "/"); out[path + name + "/"] = None; continue
            content = chain(c) if c else b""; assert (n == 0) == (c == 0), "%s: size %d, cluster %X" % (name, n, c); assert -(-n // (spc * 512)) * spc * 512 == len(content), "%s: size does not fit to its clusters" % name; out[path + name] = bytes(content[:n])

    root = struct.unpack_from("<I", image, b + 44)[0] if fat32 else 0
    folder(chain(root) if fat32 else image[(data - roots) * 512:data * 512], "")
    lost = [c for c in range(2, clusters + 2) if table[c] and c not in used and table[c] != (0x0FFFFFF7 if fat32 else 0xFFF7)]; assert not lost, "%d clusters belong to nobody" % len(lost)
    return out


if __name__ == "__main__":
    import random
    random.seed(1); files = {"new.bin": random.randbytes(123456), "TEXT.TXT": b"hello", "empty": b"", "DCIM/100VEED/A long name with äöü.jpg": random.randbytes(70000), "DCIM/100VEED/VP000001.JPG": random.randbytes(512)}
    for i in range(40): files["DCIM/many/file number %d.dat" % i] = random.randbytes(i * 100)
    got = read(make(40, files)); assert {k: v for k, v in got.items() if v is not None} == {k.upper(): v for k, v in files.items()}; print("fatimage: writes and reads")
