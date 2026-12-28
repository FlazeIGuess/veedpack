"""A second file system, made of Python dictionaries. Player does the same random things with it and with the ARM code and compares every answer."""
from fat_arm import READ, WRITE, CREATE, EMPTY, APPEND, E_NOT_THERE, E_BAD_DATA, E_FULL, E_BUSY
from fat_build import random_name
from fat_check import check, fold


class File:
    """data: what a reader sees; disk: what has been saved; touched: where the medium may already have something newer"""
    def __init__(self, data=b""): self.data, self.protected, self.disk, self.touched = bytearray(data), False, bytes(data), ()

    @property
    def saved(self): return len(self.disk)


class Folder:
    def __init__(self): self.names, self.protected = {}, False           # folded name -> (name, File or Folder)


class Handle:
    def __init__(self, h, node, mode, pos):
        self.h, self.node, self.mode, self.pos, self.changed = h, node, mode, pos, False
        self.claim = 0                          # bytes for which it has room


def from_tree(tree):
    f = Folder()
    for n, x in tree.items(): f.names[fold(n)] = (n, from_tree(x) if isinstance(x, dict) else File(x))
    return f


def flat(folder, path=""):
    """{path: content, None = folder}"""
    out = {}
    for n, x in folder.names.values():
        p = path + "/" + n
        if isinstance(x, Folder): out[p] = None; out.update(flat(x, p))
        else: out[p] = bytes(x.data)
    return out


def durable(folder, path=""):
    """what a power failure must not take away: {path: (content, touched) or None = folder}"""
    out = {}
    for n, x in folder.names.values():
        p = path + "/" + n
        if isinstance(x, Folder): out[p] = None; out.update(durable(x, p))
        else: out[p] = x.disk, x.touched
    return out


class Player:
    WEIGHTS = dict(open=12, write=22, read=12, seek=8, reserve=2, sync=3, close=8, remove=5, rename=6, make=3, protect=1, list=4, info=3, drive_info=1, remount=0.3)

    def __init__(self, arm, drive, disk, rng, root=None, most_open=5, largest=70000, names=None, weights=None):
        self.a, self.d, self.disk, self.rng, self.root, self.most, self.largest = arm, drive, disk, rng, root or Folder(), most_open, largest
        self.letter = "CD"[drive] + ":"; self.open_files, self.done, self.full = [], 0, 0; self.names = names
        w = dict(self.WEIGHTS, **(weights or {})); self.ops, self.weights = list(w), list(w.values()); self.history = []

    # ---- help ----
    def say(self, *what): self.history.append(what); del self.history[:-60]

    def expect(self, got, want, what):
        if got != want:
            before = "\n".join(" ".join(map(str, map(short, h))) for h in self.history[-25:])
            raise AssertionError("%s: %r instead of %r\n%s" % (what, short(got), short(want), before))

    def places(self, folder=None, path=""):
        """all (path, node, folder in which it is, folded name)"""
        folder = folder or self.root
        for k, (n, x) in list(folder.names.items()):
            yield path + "/" + n, x, folder, k
            if isinstance(x, Folder): yield from self.places(x, path + "/" + n)

    def some(self, want=None):
        l = [p for p in self.places() if want is None or isinstance(p[1], want)]; return self.rng.choice(l) if l else None

    def some_folder(self):
        l = [("", self.root)] + [(p, x) for p, x, _, _ in self.places() if isinstance(x, Folder)]; return self.rng.choice(l)

    def disguise(self, path):
        """the same path written in another way"""
        r = self.rng.random()
        if r < 0.6: return self.letter + path
        s = "".join(c.swapcase() if self.rng.random() < 0.5 and len(c.swapcase()) == 1 and fold(c.swapcase()) == fold(c) else c for c in path)
        return (self.letter.lower() if r < 0.8 else self.letter) + (s.replace("/", "\\") if r < 0.9 else s.replace("/", "//"))

    def new_name(self, folder): return self.rng.choice(self.names) if self.names else random_name(self.rng, folder.names)
    def users(self, node): return [h for h in self.open_files if h.node is node]

    # ---- one step ----
    def step(self):
        op = self.rng.choices(self.ops, self.weights)[0]; self.done += 1; getattr(self, "do_" + op)()

    def do_open(self):
        if len(self.open_files) >= self.most: return self.do_close()
        rng = self.rng
        mode = rng.choice([READ, READ, READ | WRITE, WRITE, READ | WRITE | CREATE, WRITE | CREATE, WRITE | CREATE | EMPTY, READ | WRITE | EMPTY,
                           READ | WRITE | CREATE | APPEND])
        old = self.some(File) if rng.random() < 0.6 else self.some() if rng.random() < 0.1 else None
        if old: path, node, folder, _ = old
        else:
            where, folder = self.some_folder(); name = self.new_name(folder); path = where + "/" + name; node = folder.names.get(fold(name), (0, None))[1]
        # a new file gets the name exactly as it is given
        self.say("open", path, mode); h = self.a.open(self.disguise(path) if node else self.letter + path, mode)
        writes = mode & (WRITE | CREATE | EMPTY | APPEND)
        if node is None: want = None if mode & CREATE else E_NOT_THERE
        elif isinstance(node, Folder): want = E_BAD_DATA
        elif writes and node.protected or any(writes or x.mode & WRITE for x in self.users(node)): want = E_BUSY
        else: want = None
        if want is not None: return self.expect(h, want, "open " + path)
        if h == E_FULL and node is None: return self.was_full("open", 1, path)
        if h < 0: self.expect(h, "a file", "open " + path)
        if node is None: node = File(); folder.names[fold(path.rsplit("/", 1)[1])] = (path.rsplit("/", 1)[1], node)
        if mode & EMPTY: node.data.clear(); node.disk = b""; node.touched = ()
        self.open_files.append(Handle(h, node, mode, len(node.data) if mode & APPEND else 0)); self.expect(self.a.size(h), len(node.data), "size")

    def pick(self, mode):
        l = [h for h in self.open_files if h.mode & mode]; return self.rng.choice(l) if l else None

    def do_write(self):
        h = self.pick(WRITE); rng = self.rng
        if not h: return self.do_open()
        n = rng.choice([0, 1, 511, 512, 513, 4096, rng.randrange(600), rng.randrange(5000), rng.randrange(self.largest)]); data = rng.randbytes(n)
        shift = rng.choice([0, 0, 0, 1, 2, 3])
        self.say("write", h.h, h.pos, n); r = self.a.write(h.h, data, shift)
        if r == E_FULL:
            self.was_full("write", max(h.pos + n, len(h.node.data)), h=h)
            self.expect((self.a.tell(h.h), self.a.size(h.h)), (h.pos, len(h.node.data)), "position after E_FULL"); return
        self.expect(r, n, "write")
        if n:
            if h.pos > len(h.node.data): h.node.data += bytes(h.pos - len(h.node.data))
            h.node.touched += ((min(h.pos, h.node.saved), h.pos + n),); h.node.data[h.pos:h.pos + n] = data; h.pos += n; h.changed = True
            h.claim = max(h.claim, len(h.node.data))
        self.expect((self.a.tell(h.h), self.a.size(h.h)), (h.pos, len(h.node.data)), "position and size")

    def do_read(self):
        h = self.pick(READ); rng = self.rng
        if not h: return self.do_open()
        n = rng.choice([0, 1, 512, rng.randrange(600), rng.randrange(5000), rng.randrange(self.largest)]); self.say("read", h.h, h.pos, n)
        r = self.a.read(h.h, n, rng.choice([0, 0, 0, 1, 2, 3])); self.expect(r, bytes(h.node.data[h.pos:h.pos + n]), "read"); h.pos += len(r)
        self.expect(self.a.tell(h.h), h.pos, "position")

    def do_seek(self):
        h = self.pick(READ | WRITE); rng = self.rng
        if not h: return
        n = len(h.node.data)
        p = rng.choice([0, n, rng.randrange(n + 1), rng.randrange(n + 1) & ~511, n + rng.randrange(3000), n + rng.randrange(self.largest) // 4])
        self.say("seek", h.h, p); r = self.a.seek(h.h, p)
        if p > n and not h.mode & WRITE: return self.expect(r, E_BAD_DATA, "seek")
        self.expect(r, 0, "seek"); h.pos = p

    def do_reserve(self):
        h = self.pick(WRITE)
        if h:
            n = self.rng.randrange(self.largest * 6); self.say("reserve", h.h, n); before = self.disk.flushes; r = self.a.reserve(h.h, n)
            if self.disk.flushes != before: self.saved(h)                 # it was not enough: then the file is saved first
            if r == E_FULL: h.claim = 0; return self.was_full("reserve", len(h.node.data) + n, h=h)
            self.expect(r, 0, "reserve"); h.claim = max(h.claim, len(h.node.data) + n)

    def saved(self, h):
        if h.changed: h.node.disk = bytes(h.node.data); h.node.touched = (); h.changed = False

    def do_sync(self):
        h = self.pick(WRITE)
        if h: self.say("sync", h.h); self.expect(self.a.sync(h.h), 0, "sync"); self.saved(h)

    def do_close(self):
        if not self.open_files: return
        h = self.open_files.pop(self.rng.randrange(len(self.open_files))); self.say("close", h.h); self.expect(self.a.close(h.h), 0, "close"); self.saved(h)

    def inside(self, node):
        """everything in a folder"""
        return [x for _, x, _, _ in self.places(node)] if isinstance(node, Folder) else []

    def do_remove(self):
        p = self.some()
        if not p: return
        path, node, folder, key = p; self.say("remove", path); r = self.a.remove(self.disguise(path))
        busy = node.protected or self.users(node) or isinstance(node, Folder) and node.names
        self.expect(r, E_BUSY if busy else 0, "remove " + path)
        if not busy: del folder.names[key]

    def do_rename(self):
        p = self.some(); rng = self.rng
        if not p: return
        path, node, folder, key = p; where, target = (path.rsplit("/", 1)[0], folder) if rng.random() < 0.6 else self.some_folder()
        name = self.new_name(target)
        if rng.random() < 0.15 and target is folder: name = path.rsplit("/", 1)[1].swapcase()
        if rng.random() < 0.1 and target.names: name = rng.choice(list(target.names.values()))[0]
        if fold(name) == fold(path.rsplit("/", 1)[1]) and target is folder and fold(name) != key: return
        self.say("rename", path, where + "/" + name); r = self.a.rename(self.disguise(path), self.letter + where + "/" + name)
        other = target.names.get(fold(name), (0, None))[1]
        if self.users(node): want = E_BUSY
        elif isinstance(node, Folder) and (target is node or target in self.inside(node)): want = E_BAD_DATA
        elif other is not None and other is not node: want = E_BUSY
        else: want = 0
        if r == E_FULL and not want: return self.was_full("rename", 1, name if target is self.root else "/x/" + name)
        self.expect(r, want, "rename")
        if not want: del folder.names[key]; target.names[fold(name)] = (name, node)

    def do_make(self):
        where, folder = self.some_folder(); name = self.new_name(folder); old = folder.names.get(fold(name), (0, None))[1]; self.say("make", where + "/" + name)
        r = self.a.make(self.letter + where + "/" + name)
        if r == E_FULL and old is None: return self.was_full("make", 2, where + "/" + name)
        self.expect(r, E_BAD_DATA if isinstance(old, File) else 0, "make")
        if old is None: folder.names[fold(name)] = (name, Folder())

    def do_protect(self):
        p = self.some(File)
        if p:
            p[1].protected = self.rng.random() < 0.3; self.say("protect", p[0], p[1].protected)
            self.expect(self.a.protect(self.disguise(p[0]), p[1].protected), 0, "protect")

    def do_list(self):
        path, folder = self.some_folder(); self.say("list", path); l = self.a.list(self.letter + (path or "/"))
        # the size of a file that is open is not looked at: it is right after file_sync or file_close
        got = sorted((n, 0 if self.users(folder.names.get(fold(n), (0, None))[1]) else s, d, p) for n, s, d, p, *_ in l)
        size = lambda x: 0 if isinstance(x, Folder) or self.users(x) else len(x.data)
        self.expect(got, sorted((n, size(x), isinstance(x, Folder), x.protected) for n, x in folder.names.values()), "list " + path)

    def do_info(self):
        p = self.some(); where, folder = self.some_folder(); name = self.new_name(folder); self.say("info", where + "/" + name)
        if fold(name) not in folder.names: self.expect(self.a.info(self.letter + where + "/" + name), E_NOT_THERE, "info of something missing")
        if p: r = self.a.info(self.disguise(p[0])); self.expect(r[:1] + r[2:4], (p[0].rsplit("/", 1)[1], isinstance(p[1], Folder), p[1].protected), "info")

    def do_drive_info(self): self.say("drive_info"); r = self.a.drive_info(self.d); assert isinstance(r, dict), r

    def do_remount(self):
        self.say("remount"); self.a.unmount(self.d)
        for h in self.open_files:
            self.saved(h)
            answers = self.a.read(h.h, 10) if h.mode & READ else E_NOT_THERE, self.a.seek(h.h, 0), self.a.sync(h.h), self.a.close(h.h)
            self.expect(answers, (E_NOT_THERE, E_NOT_THERE, E_NOT_THERE, 0), "file after unmount")
        self.open_files = []; self.expect(self.a.mount(self.d, self.disk), 0, "mount")

    # ---- judging ----
    def was_full(self, what, need, path=None, h=None):
        """E_FULL is only right if there is no room: need = clusters for a new name, or the bytes that the file h wants to have"""
        self.full += 1; r = check(self.disk.img); size = r.cluster_bytes; count = lambda n: -(-n // size)
        free = r.free - sum(max(0, count(x.claim) - count(x.node.saved)) for x in self.open_files); self.say("full", what, free, r.root_gap)
        if h: need = count(need) - max(count(h.claim), count(h.node.saved))
        elif path.strip("/").count("/") == 0 and r.root_gap < 1 + -(-len(path.strip("/").encode("utf-16-le")) // 26): return
        if free >= need: self.expect("E_FULL", "success: %d clusters are free, %d needed" % (free, need), what)

    def verify(self):
        """the whole disk against the model"""
        self.expect(self.a.sync_drive(self.d), 0, "drive_sync")
        for h in self.open_files: self.saved(h)
        r = check(self.disk.img)
        if not r.clean(): raise AssertionError("%s\n%s" % (r, "\n".join(" ".join(map(str, map(short, h))) for h in self.history[-25:])))
        self.expect({p: None if x.folder else r.data(self.disk.img, p) for p, x in r.items.items()}, flat(self.root), "content")
        for p, x, _, _ in self.places(): self.expect(bool(r.items[p].attributes & 1), x.protected, "protection of " + p)
        i = self.a.drive_info(self.d)
        self.expect((i["free_kb"], i["total_kb"]), (r.free * r.cluster_bytes // 1024, r.clusters * r.cluster_bytes // 1024), "free and total kb"); return r

    def end(self):
        while self.open_files: self.do_close()
        r = self.verify(); self.a.unmount(self.d); return r


def short(x):
    if isinstance(x, (bytes, bytearray)): return "%d bytes %s" % (len(x), bytes(x[:12]).hex())
    if isinstance(x, dict): return {k: short(v) for k, v in list(x.items())[:80]}
    return x
