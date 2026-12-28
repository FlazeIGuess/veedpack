"""The kernel and system.c in the model of the camera. kernel_test.c does most of the testing itself. From here comes what it cannot see: a RAM
full of rubbish at the start, the true time, what is left after a crash and a restart. Every job is a camera of its own."""
import collections, concurrent.futures, functools, os, random, re, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.dirname(HERE)]
import make
from machine import Machine, STUB
from parts import Block, Cache, Dma, Flash, Interrupts, Pins, System, Timers
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_R0

NAME, SOURCES = "kernel_test", ["tests/kernel_test.c", "tests/registers.S"]
LOADER = 0x7E0000                                           # where the development loader sits
Survivor = collections.namedtuple("Survivor", "magic starts crashes crash log_at log loader")       # struct survivor in kernel.h
SURVIVOR = struct.Struct("<3I256sI3072sI")
symbol = functools.cache(lambda name: make.symbols(NAME)[name])


@functools.cache
def jobs():
    """the names of the jobs in kernel_test.c and their numbers"""
    with open(os.path.join(HERE, "kernel_test.c")) as f: return {n: i for i, n in enumerate(re.search(r"enum \{ (EVERYTHING.*?) \}", f.read(), re.S)[1].replace(",", " ").split())}


class Impatient(Block):
    """An interrupt that comes while the program does not allow it has to be taken as soon as it does. The model looks only when something happens or after 20000
    instructions; this lets it look again after 50, then less and less often"""
    base, since = 0xC0FF0000, None
    def next(self):
        if not self.m.part(Interrupts).first(): self.since = None; return None
        if self.since is None: self.since = self.m.cycles
        return self.m.cycles + 100 + (self.m.cycles - self.since) // 2


class Camera(Machine):
    """has just been switched on; the test image is in its flash chip"""
    def __init__(self, job, survivor=None):
        super().__init__()
        self.parts = {a: p for a, p in self.parts.items() if type(p) is not Block}              # the others only cost time
        self.parts[Impatient.base] = Impatient(self); self.part(System).TIMES = {5: 0.05}       # nobody knows how patient the watchdog really is, 50 ms are certain
        self.image = bytearray(open(os.path.join(HERE, "..", "build", NAME + ".bin"), "rb").read()); struct.pack_into("<I", self.image, symbol("job"), jobs()[job])
        self.image += bytes(-len(self.image) % 32); source = 0x30000200                          # docs/hardware/flash.md, boot header
        head = struct.pack("<6I8B6I", 0x49495053, source, 0x20000000, 0, len(self.image), source ^ 0x49495053, 16, 3, 0, 1, 1, 0, 1, 0, 0xD0000088, 0xA12B, 0xD000008C, 0x2495, 0xD0000028, 0x8005)
        self.flash[:0x200 + len(self.image)] = head.ljust(0x200, b"\xFF") + self.image
        self.write(0, random.Random(job).randbytes(8 << 20))                                    # what is in the RAM after switching on
        if survivor: self.write(0x7FF000, SURVIVOR.pack(*survivor))
        self.hits = self.log_seen = 0; self.text = ""; self.boot()

    def boot(self):
        """The model looks for the next event only before it lets the program run for a while and overlooks a timer that has been started meanwhile. When the
        idle thread then has nothing to do, it jumps to the end of run(). So the first piece has to be short."""
        self.part(System).WORK = System.WORK; super().boot(); self.run(1)

    def _enter(self, mode, vector, back):
        """what the processor does when it goes to one of the vectors. An instruction of the program has to change the mode, else the emulator mixes up the registers"""
        u, at = self.u, STUB + 0x100 + (mode & 31) * 8; r0, cpsr = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_CPSR)
        if not self.r32(at): self.write(at, struct.pack("<2I", 0xE321F000 | mode, 0xE16FF000))  # msr cpsr_c, #mode ; msr spsr, r0
        u.reg_write(UC_ARM_REG_R0, cpsr); u.emu_start(at, at + 8, count=2)                      # without count the emulator forgets all translated code: 8 times slower
        u.reg_write(UC_ARM_REG_R0, r0); u.reg_write(UC_ARM_REG_LR, self.pc + back); self.pc = vector

    def _take_irq(self):                                                                        # replaces that of the model, only for the speed
        if self.u.reg_read(UC_ARM_REG_CPSR) & 0x80 or not self.part(Interrupts).first(): return
        self.hits += symbol("hold") <= self.pc < symbol("hold_end"); self._enter(0xD2, 0x18, 4)

    def result(self, n): return self.r32(symbol("result") + n * 4)                              # done, failed, stage, us
    def survivor(self): s = Survivor(*SURVIVOR.unpack(self.read(0x7FF000, SURVIVOR.size))); return s._replace(crash=s.crash.split(b"\0")[0].decode("latin-1"))

    def turn_clock(self, ms):
        """lets the kernel believe that so much time has passed"""
        at = next(a for n, a in make.symbols(NAME).items() if n.split(".")[0] == "now"); self.w32(at, self.r32(at) + ms); return at

    def new_lines(self):
        """what has come into the ring of the log since the last call"""
        s = self.survivor(); new = s.log[self.log_seen:s.log_at] if s.log_at >= self.log_seen else s.log[self.log_seen:] + s.log[:s.log_at]
        self.log_seen = s.log_at; self.text += new.decode("latin-1"); return new

    def finish_job(self, ms):
        for _ in range(ms // 50):
            self.run(50, lambda: self.result(0)); self.new_lines()
            if self.result(0) or self.over or self.survivor().crash: break
        check(self.result(0) and not self.over, "the job did not end: %s, crash: %s" % (self.over, self.survivor().crash))
        check(not self.problems, "the model complains: %s" % self.problems[:3])

    def exception(self, kind):
        """the model only stops when the program does something that leads to one of the other vectors"""
        self.stop_reason = None; self._enter(*{"undefined": (0xDB, 0x04, 4), "swi": (0xD3, 0x08, 0), "prefetch": (0xD7, 0x0C, 4), "data": (0xD7, 0x10, 8)}[kind])


class Failed(Exception): pass
def check(ok, what):
    if not ok: raise Failed(what)


def measured(text): return [l.split(" ", 1)[1] for l in text.splitlines() if ": " in l or "FAILED" in l]


# ---------------------------------------------------------------- jobs that end well

def everything():
    m = Camera("EVERYTHING")
    s = m.survivor(); check((s.magic, s.starts, s.crashes, s.crash, s.loader) == (0x56504B31, 0, 0, "", 0), "rubbish in the RAM has not been cleared: %s" % (s,))
    sys_block = {0x10: 0x7FFF, 0x14: 0xEFFF, 0xE0: 0x193E, 0x20: 0xD10, 0x64: 0x14D, 0xAC: 0x104, 0x28: 0x8005}      # measured on the running camera
    for o, v in sys_block.items(): check(m.part(System).r[o] == v, "0xD00000%02X = %X, not %X" % (o, m.part(System).r[o], v))
    check(m.part(System).r[0x5C] >> 8 & 1 and m.part(System).r[0x50] >> 4 & 3 == 1 and m.part(System).r[8] & 0x8100 == 0x8100 and not m.part(System).r[0x0C] & 0x1000, "system block")
    m.finish_job(15000)
    check(m.result(1) == 0, "%d checks failed\n%s" % (m.result(1), m.text))
    check(m.hits > 1000, "only %d interrupts while the registers were being checked" % m.hits)
    return measured(m.text) + ["%d interrupts have hit the piece of code that watches all registers" % m.hits, "%.1f s of the camera's time" % (m.ms / 1000)]


def clock():
    """the clock of the kernel against that of the model"""
    m = Camera("CLOCK"); marks = []; at = symbol("result") + 8
    m.u.hook_add(UC_HOOK_MEM_WRITE, lambda u, kind, a, size, v, _: v and marks.append((m.result(3), m.cycles / 144)), None, at, at + 3)
    m.boot(); m.finish_job(13000); (a, x), (b, y) = marks                             # once more from the start, now with somebody who looks at the marks
    check(abs(b - a - (y - x)) < 4, "%.0f us instead of %.0f" % (b - a, y - x))
    return ["%.6f s of the kernel are %.6f s of the model, with 0.5 s of lost ticks" % ((b - a) / 1e6, (y - x) / 1e6)]


def log():
    m = Camera("LOG"); m.finish_job(1000); s = m.survivor()
    lines = (s.log[s.log_at:] + s.log[:s.log_at]).decode("latin-1").split("\n")[1:-1]           # the oldest one is damaged
    parts = [re.fullmatch(r"(\d+\.\d{3}) (line|interrupt) (\d+)( of the log)?", l) for l in lines]; check(all(parts), "mixed: %s" % [l for l, p in zip(lines, parts) if not p][:3])
    numbers = {k: [int(p[3]) for p in parts if p[2] == k] for k in ("line", "interrupt")}; check(numbers["line"][-1] == 299 and min(map(len, numbers.values())) > 10, str(numbers))
    for k, n in numbers.items(): check(n == list(range(n[0], n[0] + len(n))), "%s: %s" % (k, n))
    return ["the ring keeps the last %d lines; those of an interrupt come between the others, not into them" % len(lines)]


def wrap():
    """after 49 days the milliseconds start again at 0"""
    m = Camera("WRAP"); at = m.turn_clock(2 ** 32 - 300); m.finish_job(20000); check(m.r32(at) < 10000, "the time has not started again: %d" % m.r32(at)); check(m.result(1) == 0, m.text)
    return ["nothing happens when the time starts again at 0 after 49 days"]


def busy():
    m = Camera("BUSY"); m.finish_job(20000); check(m.result(1) == 0, m.text)
    return ["12 s without the idle thread: nobody is taken for a hanging thread, the watchdog is quiet"]


# ---------------------------------------------------------------- jobs that end in panic

CRASH = {                                                   # what has to be in SURVIVOR afterwards
    "PANIC": r"main: reason 42", "PANIC_IRQ": r"interrupt in idle: bad handler", "PANIC_TWICE": r"main: reason 42",
    "STACK": r"deep: the stack is too small \(608 bytes\)", "STACK_IRQ": r"interrupt in idle: interrupt 31 needs too much stack",
    "FREE_TWICE": r"main: mem_free\([0-9a-f]+\) from [0-9a-f]+: not in use", "FREE_JOINED": r"main: mem_free\([0-9a-f]+\) from [0-9a-f]+: not in use",
    "FREE_WRONG": r"main: mem_free\([0-9a-f]+\) from [0-9a-f]+: not in use", "OVERRUN": r"main: mem_free\([0-9a-f]+\) from [0-9a-f]+: somebody has written behind its end",
    "USE_AFTER_FREE": r"main: free memory at [0-9a-f]+ has been written to",
    "UNDEFINED": r"main: undefined instruction\npc (?P<pc>\w{8}) lr 0000001e\nsp \w{8} cpsr \w{6}53\nr0 00000010 00000011 00000012 00000013\nr4 .*\nr8 .*\nr12 0000001c",
    "SWI": r"main: swi\npc (?P<pc>\w{8}) .*\nsp .*\nr0 00000020 ", "BAD_ADDRESS": r"main: access to a bad address\npc (?P<pc>\w{8}) ",
    "BAD_JUMP": r"main: jump to a bad address\npc 40000000 lr (?P<lr>\w{8})\nsp .*\nr0 00000001 00000002 00000003 ",
    "NULL_CALL": r"main: call of address 0\npc 00000000 lr (?P<lr>\w{8})\nsp .*\nr0 000000a0 000000a1 000000a2 ", "NULL_CALL_IRQ": r"interrupt in idle: call of address 0\npc 00000000 lr (?P<lr>\w{8})",
    "UNLOCK": r"main: mutex_unlock without mutex_lock", "DEADLOCK": r"main: deadlock with other", "WAIT_IRQ": r"interrupt in idle: waiting is only possible in a thread",
    "LOCK_IRQ": r"interrupt in idle: mutex in an interrupt", "NO_HANDLER": r"interrupt in idle: interrupt 31 has no handler", "NO_SOURCE": r"main: there is no interrupt 41",
    "STORM": r"interrupt in idle: interrupt 31 does not end", "HANG": r"endless: hangs, pc (?P<hang>\w{8}) lr (?P<end>\w{8})",
}
EXCEPTIONS = {"UNDEFINED": "undefined", "SWI": "swi", "BAD_ADDRESS": "data", "BAD_JUMP": "prefetch"}
AT_PC = {"UNDEFINED": (0xFFFFFFFF, 0xE7F000F0), "SWI": (0xFFFFFFFF, 0xEF001234), "BAD_ADDRESS": (0x0C100000, 0x04000000)}           # mask, instruction


def crashed(job, survivor=None):
    """a camera at the moment when the text comes to the screen"""
    m = Camera(job, survivor)
    try: m.run(15000, lambda: m.result(2))
    except RuntimeError:
        if job not in EXCEPTIONS: raise
        m.exception(EXCEPTIONS[job]); m.run(100, lambda: m.result(2))
    check(m.result(2) and not m.over, "no panic: %s, %s" % (m.over, m.survivor().crash)); m.part(System).WORK = 0; return m             # who feeds the watchdog from now on only waits


def accident(job):
    m = crashed(job); s = m.survivor(); found = re.match(CRASH[job], s.crash)
    check(found, "the text is: %s" % s.crash); check(s.crashes == 1, "crashes: %d" % s.crashes); check(s.crash.encode("latin-1")[:100] in s.log, "not in the log")
    at = {k: int(v, 16) for k, v in found.groupdict().items()}
    if "pc" in at: mask, code = AT_PC[job]; check(m.r32(at["pc"]) & mask == code, "pc %X is not the place" % at["pc"])
    if "lr" in at: check(m.r32(at["lr"] - 4) & 0x0FFFFFF0 == 0x012FFF10, "lr %X is not behind a call" % at["lr"])                       # bx
    if "hang" in at: check(symbol("endless") <= at["hang"] < symbol("endless") + 8 and at["end"] == symbol("thread_end") and 10000 < m.ms < 10100, "%s after %.0f ms" % (s.crash, m.ms))
    return [s.crash.split("\n")[0]]


def restart():
    """panic, 10 s to read the text, the watchdog, a new start; the reason and the log are still there, also the counter of the recovery"""
    m = crashed("PANIC", Survivor(0x56504B31, 2, 0, b"", 0, b"", 0)); t = m.ms; m.run(15000); check(m.over == "watchdog", m.over); shown = m.ms - t
    check(10000 < shown < 10100, "restart after %.0f ms" % shown)
    m.boot(); s = m.survivor(); check((s.crash, s.crashes, s.starts) == ("main: reason 42", 1, 2), str(s))
    m.w32(symbol("result") + 8, 0); m.run(100, lambda: m.result(2)); s = m.survivor(); check(s.crashes == 2 and s.log.count(b"main: reason 42\n") == 2, str(s))
    t = (m := crashed("PANIC_TWICE")).ms; m.run(15000); check(m.over == "watchdog" and m.ms - t < 100 and m.survivor().crash == "main: reason 42", "panic in panic: %.0f ms" % (m.ms - t))
    m = crashed("PANIC"); m.part(Timers).t[3] = None; m.run(15000)                              # the clock stops: then nobody may feed
    check(m.over == "watchdog", "a panic without a clock never ends")
    for job in "LOST", "RESTART":                                                                # hangs without interrupts; restart on purpose
        m = Camera(job); m.flash[0x19] = 0; m.boot(); m.run(3000)                                # nobody but the program itself has switched the watchdog on
        check(m.over == "watchdog" and m.ms < 100 and m.survivor().crashes == 0, "%s: %s after %.0f ms" % (job, m.over, m.ms))
    return ["the text stays for %.1f s, then the watchdog restarts the camera; reason, log and counters are still there" % (shown / 1000)]


def loader():
    """a crash goes back to the loader, in the state in which a program starts; the end of the log is damaged"""
    old = Survivor(0x56504B31, 0, 0, b"", 0xFFFFFFFF, b"old line\n", LOADER); states = []
    for job in "PANIC", "PANIC_IRQ", "RESTART":
        m = Camera(job, old) if job == "RESTART" else crashed(job, old); m.w32(LOADER, 0xEAFFFFFE); m.turn_clock(9900)                      # b .
        m.run(1000, lambda: m.pc == LOADER); check(m.pc == LOADER and not m.over, "pc %X, %s" % (m.pc, m.over)); m.run(1)
        states.append(m.u.reg_read(UC_ARM_REG_CPSR) & 0xFF); check(states[-1] == 0xD3, "cpsr %X" % states[-1])
        check(not m.part(Cache).on(), "cache still on")
        s = m.survivor(); check(s.loader == LOADER and s.crashes == (job != "RESTART") and s.log_at < 3072, str(s))
    return ["a crash and a restart go back to the loader"]


def flash_chip():
    """The boot ROM has found no program and waits on USB, the flash chip is not connected (docs/hardware/boot-rom.md). A program that the PC starts then connects it: three bits, nothing else"""
    for clock, users, port in (0x2400, 0, 1), (0x2400, 0x41000010, 0xFF00):                      # as the ROM leaves it, then all three wrong
        m = Camera("RESTART"); m.flash[:4] = bytes(4); m.boot(); p, f = m.part(Pins), m.part(Flash); check(m.over == "usb" and not f.wired(), "the model does not know this state")
        p.write(0x6C, clock); p.write(0x108, users); f.write(0x2C, port); m.over = None; m.write(0, m.image); m._start(0); m.run(3000); check(m.over == "watchdog", "%s after %.0f ms" % (m.over, m.ms))
        found, wanted = (p.r[0x6C], p.r[0x108], f.r[0x2C]), (clock | 0x208, users & ~(1 << 30), port | 1)                   # 0x200: pin 0x39, also from system_init
        check(f.wired() and found == wanted, "%s instead of %s" % (" ".join(map(hex, found)), " ".join(map(hex, wanted))))
    return ["connected by the program itself if the boot ROM has not done it"]


ALL = [(everything,), (busy,), (clock,), (wrap,), (accident, "HANG"), (restart,), (loader,), (flash_chip,), (log,), *[(accident, job) for job in CRASH if job != "HANG"]]          # the longest first


def one(f, *a):
    start = time.time()
    try: return True, " ".join([f.__name__, *a]), f(*a), time.time() - start
    except Exception as e: return False, " ".join([f.__name__, *a]), ("%s: %s" % (type(e).__name__, e)).split("\n"), time.time() - start


if __name__ == "__main__":
    make.build(NAME, SOURCES); failed = 0
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool:
        for r in concurrent.futures.as_completed([pool.submit(one, *job) for job in ALL]):
            ok, name, text, s = r.result(); failed += not ok
            print("%s %s (%.1f s): %s" % ("ok    " if ok else "FAILED", name, s, "\n         ".join(text)), flush=True)
    print("%d of %d jobs failed" % (failed, len(ALL)) if failed else "%d jobs" % len(ALL)); sys.exit(failed > 0)
