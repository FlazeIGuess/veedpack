"""Runs the ARM code of src/files/ in the emulator Unicorn. The disks are Python objects: they count, remember and can fail.

    a = Arm(); d = Disk(Image(6700)); a.format(1, d, "STORE"); a.mount(1, d)
    f = a.open("D:/A.TXT", WRITE | CREATE); a.write(f, b"hello"); a.close(f)
"""
import ctypes, os, shutil, struct, subprocess, threading
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_ALL, UC_HOOK_INTR, UC_HOOK_BLOCK, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

HERE = os.path.dirname(os.path.abspath(__file__)); SOURCE = os.path.join(HERE, "..", "src", "files"); BUILD = os.path.join(HERE, "..", "build", "files_test")
FLAGS = """--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft -Os -std=c11 -ffreestanding -fno-builtin -fno-strict-aliasing -fomit-frame-pointer
           -ffunction-sections -fdata-sections -Wall -Wextra -Werror""".split()                              # as in make.py
PARTS = ["volume", "names", "folder", "file", "format"]
E_TIMEOUT, E_NO_MEMORY, E_HARDWARE, E_NOT_THERE, E_BAD_DATA, E_FULL, E_BUSY = range(-1, -8, -1)
READ, WRITE, CREATE, EMPTY, APPEND = 1, 2, 4, 8, 16
END = 8 << 20; HEAP, HEAP_END, DATA, TEXT, OUT, STACK, STACK_BYTES = 0x100000, 0x200000, 0x200000, 0x700000, 0x702000, 0x740000, 0x4000
STOP = 0x1000


def build():
    """compiles everything; returns the file and the sizes of the parts of src/files/"""
    os.makedirs(BUILD, exist_ok=True); objects = []
    for n, p in [(n, os.path.join(SOURCE, n + ".c")) for n in PARTS] + [("files_test", os.path.join(HERE, "files_test.c"))]:
        o = os.path.join(BUILD, n + ".o"); objects.append(o); subprocess.run(["clang", *FLAGS, "-Wframe-larger-than=256", "-c", p, "-o", o], check=True)
    elf = os.path.join(BUILD, "files_test.elf"); subprocess.run([shutil.which("ld.lld"), "-Ttext", "0x20000", "-e", "0", "-o", elf, *objects], check=True)
    rows = [l.split() for l in subprocess.run(["llvm-size", *objects[:-1]], check=True, capture_output=True, text=True).stdout.splitlines()[1:]]
    return elf, {n: (int(r[0]), int(r[1]) + int(r[2])) for n, r in zip(PARTS, rows)}


class ArmError(Exception): pass


class Disk:
    """log: None or a list that gets (sector, data) for every write and None for every flush"""
    def __init__(self, img):
        self.img, self.sectors, self.log, self.gone, self.fail, self.budget, self.guard, self.quiet = img, img.sectors, None, False, None, None, None, False
        self.zero()

    def zero(self): self.reads = self.writes = self.flushes = self.read_sectors = self.written_sectors = 0; self.calls = []; return self

    def _call(self, kind, sector, count):
        if self.gone: return E_NOT_THERE
        if self.budget is not None:
            self.budget -= 1
            if self.budget < 0: raise ArmError("too many calls of the disk")
        if self.fail and self.fail(kind, sector, count): return E_HARDWARE
        if len(self.calls) < 100000: self.calls.append((kind, sector, count))
        return 0

    def read(self, mem, sector, at, count):
        e = self._call("r", sector, count)
        if e: mem[at:at + count * 512] = b"\xDB" * (count * 512); return e              # a failed transfer leaves rubbish
        self.reads += 1; self.read_sectors += count
        if sector + count > self.sectors: raise ArmError("read behind the end of the disk: %d + %d" % (sector, count))
        mem[at:at + count * 512] = self.img.read(sector, count); return 0

    def write(self, mem, sector, at, count):
        e = self._call("w", sector, count)
        if e: return e
        self.writes += 1; self.written_sectors += count; data = bytes(mem[at:at + count * 512])
        if sector + count > self.sectors: raise ArmError("write behind the end of the disk: %d + %d" % (sector, count))
        if self.guard: self.guard(sector, data)
        if self.log is not None: self.log.append((sector, data))
        self.img.write(sector, data); return 0

    def flush(self):
        e = self._call("f", 0, 0)
        if e: return e
        self.flushes += 1
        if self.log is not None: self.log.append(None)
        return 0


class Arm:
    elf = None

    def __init__(self, elf=None):
        d = open(elf or os.path.join(BUILD, "files_test.elf"), "rb").read()
        self.buf = ctypes.create_string_buffer(END + 4096); at = ctypes.addressof(self.buf) + 4095 & ~4095; off = at - ctypes.addressof(self.buf)
        self.mem = memoryview(self.buf).cast("B")[off:off + END]
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_ARM); u.mem_map_ptr(0x1000, END - 0x1000, UC_PROT_ALL, at + 0x1000)      # nothing at address 0: that finds null pointers
        head, sections, n = struct.unpack_from("<I", d, 28)[0], struct.unpack_from("<I", d, 32)[0], struct.unpack_from("<H", d, 44)[0]
        for i in range(n):
            kind, o, v, _, size = struct.unpack_from("<5I", d, head + 32 * i)
            if kind == 1: self.mem[v:v + size] = d[o:o + size]
        self.sym = {}
        for i in range(struct.unpack_from("<H", d, 48)[0]):
            _, kind, _, _, o, size, link = struct.unpack_from("<7I", d, sections + 40 * i)
            if kind != 2: continue
            text = struct.unpack_from("<I", d, sections + 40 * link + 16)[0]
            for j in range(0, size, 16):
                name, value, _, info, _, where = struct.unpack_from("<IIIBBH", d, o + j)
                if where: self.sym[d[text + name:d.index(b"\0", text + name)].decode()] = value
        self.disks, self.trouble, self.limit, self.threads, self.last = [None, None], None, 300_000_000, None, ""
        self.data_at, self.text_at, self.out_at, self.stack_at = DATA, TEXT, OUT, STACK
        self.w32(self.sym["test_heap_from"], HEAP); self.w32(self.sym["test_heap_to"], HEAP_END)
        u.hook_add(UC_HOOK_INTR, self._svc); self.paint()

    # ---- memory ----
    def r32(self, a): return struct.unpack_from("<I", self.mem, a)[0]
    def w32(self, a, v): struct.pack_into("<I", self.mem, a, v & 0xFFFFFFFF)

    def text(self, s, more=0):
        s = (s if isinstance(s, bytes) else s.encode("utf-8", "surrogatepass")) + b"\0"; at = self.text_at + more; self.mem[at:at + len(s)] = s; return at

    def cstring(self, a): return bytes(self.mem[a:a + 600]).split(b"\0")[0]
    def paint(self): self.mem[STACK - STACK_BYTES:STACK] = b"\xEE" * STACK_BYTES
    def stack_used(self): s = bytes(self.mem[STACK - STACK_BYTES:STACK]); return len(s) - next((i for i, x in enumerate(s) if x != 0xEE), len(s))
    def mem_used(self): return self.r32(self.sym["test_mem_used"])
    def date(self, *d): struct.pack_into("<HBBBBBB", self.mem, self.sym["test_date"], d[0], d[1], d[2], 0, *d[3:])

    # ---- calls ----
    def _svc(self, u, n, _):
        what, a, b, c = u.reg_read(UC_ARM_REG_R3), u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
        try:
            if n != 2: self.trouble = "exception %d" % n; u.emu_stop(); return
            if what < 8:
                disk = self.disks[what >> 2]; k = what & 3
                r = disk.read(self.mem, a, b, c) if k == 0 else disk.write(self.mem, a, b, c) if k == 1 else disk.flush()
                u.reg_write(UC_ARM_REG_R0, r & 0xFFFFFFFF)
            elif what == 16:
                if not self.threads: self.trouble = "waits for itself"; u.emu_stop()
            else: self.trouble = self.cstring(a).decode(); u.emu_stop()
            if self.threads and not self.trouble: self.threads.switch(what)
        except (ArmError, AssertionError) as e: self.trouble = str(e); u.emu_stop()

    def call(self, name, *args):
        u = self.u; self.last = name
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args): u.reg_write(r, v & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_SP, self.stack_at); u.reg_write(UC_ARM_REG_LR, STOP)
        try: u.emu_start(self.sym[name], STOP, count=self.limit)
        except UcError as e: raise ArmError("%s in %s: pc %08X lr %08X" % (e, name, u.reg_read(UC_ARM_REG_PC), u.reg_read(UC_ARM_REG_LR))) from None
        if self.trouble: t, self.trouble = self.trouble, None; raise ArmError("%s: %s (lr %08X)" % (name, t, u.reg_read(UC_ARM_REG_LR)))
        if u.reg_read(UC_ARM_REG_PC) != STOP: raise ArmError("%s does not come back, pc %08X" % (name, u.reg_read(UC_ARM_REG_PC)))
        if self.r32(self.sym["locked"]): raise ArmError("%s forgets the lock" % name)
        r = u.reg_read(UC_ARM_REG_R0); return r - (r >> 31 << 32)

    # ---- the interface of files.h ----
    def _disk(self, d, disk): self.disks[d] = disk; at = self.sym["test_disks"] + 16 * d; self.w32(at, disk.sectors); return at
    def mount(self, d, disk): return self.call("drive_mount", d, self._disk(d, disk))
    def format(self, d, disk, label=None): return self.call("drive_format", d, self._disk(d, disk), self.text(label) if label is not None else 0)
    def unmount(self, d, gone=False): self.call("drive_unmount", d, gone)
    def sync_drive(self, d): return self.call("drive_sync", d)
    def ready(self, d): return self.call("drive_ready", d) & 1

    def drive_info(self, d):
        e = self.call("drive_get_info", d, self.out_at)
        if e: return e
        v = struct.unpack_from("<4I", self.mem, self.out_at)
        return dict(zip(("total_kb", "free_kb", "cluster_bytes", "serial"), v), label=self.cstring(self.out_at + 16).decode())

    def open(self, path, mode):
        e = self.call("file_open", self.out_at, self.text(path), mode); return e if e else self.r32(self.out_at)

    def read(self, f, n, shift=0):
        r = self.call("file_read", f, self.data_at + shift, n); return r if r < 0 else bytes(self.mem[self.data_at + shift:self.data_at + shift + r])

    def write(self, f, data, shift=0):
        at = self.data_at + shift; self.mem[at:at + len(data)] = data; return self.call("file_write", f, at, len(data))

    def seek(self, f, pos): return self.call("file_seek", f, pos)
    def tell(self, f): return self.call("file_tell", f) & 0xFFFFFFFF
    def size(self, f): return self.call("file_size", f) & 0xFFFFFFFF
    def reserve(self, f, n): return self.call("file_reserve", f, n)
    def sync(self, f): return self.call("file_sync", f)
    def close(self, f): return self.call("file_close", f)
    def remove(self, path): return self.call("file_remove", self.text(path))
    def rename(self, a, b): return self.call("file_rename", self.text(a), self.text(b, 0x1000))
    def protect(self, path, on): return self.call("file_protect", self.text(path), on)
    def make(self, path): return self.call("folder_make", self.text(path))

    def _entry(self, at):
        size, folder, ro, y, mo, d, w, h, mi, s = struct.unpack_from("<IBBHBBBBBB", self.mem, at + 256)
        return self.cstring(at).decode("utf-8", "surrogatepass"), size, bool(folder), bool(ro), (y, mo, d, h, mi, s), w

    def info(self, path): e = self.call("file_info", self.text(path), self.out_at); return e if e else self._entry(self.out_at)
    def folder_open(self, path): e = self.call("folder_open", self.out_at, self.text(path)); return e if e else self.r32(self.out_at)
    def folder_next(self, f): r = self.call("folder_next", f, self.out_at); return self._entry(self.out_at) if r > 0 else r
    def folder_close(self, f): self.call("folder_close", f)

    def list(self, path):
        f = self.folder_open(path); out = []
        if f < 0: return f
        while True:
            e = self.folder_next(f)
            if not isinstance(e, tuple): break
            out.append(e)
        self.folder_close(f); return e if e else out

    # ---- short forms for tests ----
    def put(self, path, data, reserve=0):
        """a complete file; result: 0 or the first error"""
        f = self.open(path, WRITE | CREATE | EMPTY)
        if f < 0: return f
        r = self.reserve(f, reserve) if reserve else 0
        for i in range(0, len(data), 1 << 20): r = min(r, self.write(f, data[i:i + (1 << 20)]))
        return min(r, self.close(f), 0)

    def get(self, path):
        f = self.open(path, READ)
        if f < 0: return f
        out = []
        while True:
            d = self.read(f, 1 << 20)
            if isinstance(d, int): self.close(f); return d
            out.append(d)
            if len(d) < 1 << 20: break
        self.close(f); return b"".join(out)

    def tree(self, drive="C:", path=""):
        """everything on the drive through the interface: {path: content, None = folder}"""
        out = {}; l = self.list(drive + (path or "/"))
        if isinstance(l, int): raise ArmError("folder %s: error %d" % (path, l))
        for name, size, folder, *_ in l:
            p = path + "/" + name
            if folder: out[p] = None; out.update(self.tree(drive, p))
            else: out[p] = self.get(drive + p); assert isinstance(out[p], int) or len(out[p]) == size
        return out


class Threads:
    """Several callers at once, each with its own stack. After a random number of instructions, or when one has to wait for a lock, another one goes on.

        Threads(arm, rng).run([function, ...])          every function gets an Arm of its own
    """
    def __init__(self, arm, rng):
        self.arm, self.rng, self.turn, self.alive, self.now = arm, rng, threading.Condition(), [], None
        self.waits, self.switches, self.errors = 0, 0, []

    def run(self, functions):
        arm = self.arm; arm.threads = self; self.alive = list(range(len(functions))); self.now = 0
        def body(i, f):
            t = Thread(self, i)
            try: self.wait(i); f(t)
            except BaseException as e: self.errors.append(e)
            with self.turn:
                self.alive.remove(i); self.now = self.rng.choice(self.alive) if self.alive and not self.errors else self.now if not self.errors else -1
                self.turn.notify_all()
        l = [threading.Thread(target=body, args=x) for x in enumerate(functions)]
        for t in l: t.start()
        for t in l: t.join()
        arm.threads = None
        if self.errors: raise self.errors[0]

    def wait(self, i):
        with self.turn: self.turn.wait_for(lambda: self.now in (i, -1))
        if self.now == -1: raise ArmError("another thread has failed")

    def next(self, i):
        """somebody else goes on, if there is somebody"""
        with self.turn: self.now = self.rng.choice([x for x in self.alive if x != i] or [i]); self.turn.notify_all()
        self.switches += 1; self.wait(i)
        if self.switches > 300000: raise ArmError("nobody goes on")

    def switch(self, what):
        if what == 16: self.waits += 1; self.arm.u.emu_stop()


class Thread(Arm):
    def __init__(self, threads, i):
        self.__dict__.update(threads.arm.__dict__); self.all, self.i = threads, i
        self.data_at, self.text_at, self.out_at, self.stack_at = DATA + 0x100000 * i, TEXT + 0x4000 * i, OUT + 0x4000 * i, STACK + 0x4000 * (i + 1)

    def call(self, name, *args):
        u, t = self.u, self.all; begin = self.sym["test_begin"]; end = self.sym["test_end"]; pc = self.sym[name]
        registers = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR
        for r, v in zip(registers, (list(args) + [0] * 4)[:4] + [self.stack_at, STOP]): u.reg_write(r, v & 0xFFFFFFFF)
        while pc != STOP:
            waits = t.waits
            try: u.emu_start(pc, STOP, count=t.rng.choice([3, 30, 300, 3000, 30000]))
            except UcError as e: raise ArmError("%s in %s: pc %08X" % (e, name, u.reg_read(UC_ARM_REG_PC))) from None
            if t.arm.trouble: raise ArmError("%s: %s" % (name, t.arm.trouble))
            pc = u.reg_read(UC_ARM_REG_PC)
            if pc == STOP or begin <= pc < end and t.waits == waits: continue           # in the stand-ins of the kernel nobody is interrupted
            c = u.context_save(); t.next(self.i); u.context_restore(c)
        r = u.reg_read(UC_ARM_REG_R0); return r - (r >> 31 << 32)
