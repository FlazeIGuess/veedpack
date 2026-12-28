"""The USB unit of the chip for machine.py, modelled from docs/hardware/usb.md. The other end of the cable is computer.py.

    m = Machine(image, blocks=(UsbUnit,))
    m.usb = 1                           # a charger: 5 V, but nobody ever sends anything
    m.computer = Computer(m)            # a computer; m.computer = None pulls the cable out

The model is strict: it compares the writes of the program with the tables of the page. A step that is missing, in the wrong place or on no page ends up in m.problems, together with the chapter.
Where the page does not know what the chip does there is a switch in the class, so that a test can try both answers: m.part(UsbUnit).tells_all = True. Times without a source are guesses.
Not modelled: sound and everything else in the chapter "Other endpoints"."""
import struct
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_PC
from parts import Block, Cache, Interrupts, System, CLOCK, RAM_SIZE

DMA1, ADDR1, DMA3, TUNE, TUNEDATA, VEXTRA, LINK, ON_B, FLAG_B, VFIFO, VHEAD, VSTATE, VTIME, VMODE = 0x00, 0x04, 0x10, 0x20, 0x24, 0x28, 0x80, 0x84, 0x88, 0x140, 0x144, 0x148, 0x14C, 0x150
OWNER, ALT, VSIZE, BULK, BULK2, MASK0, SETUP, EP0, COUNT0, DATA0, READY, DATA1, MASK1 = 0x160, 0x174, 0x200, 0x330, 0x334, 0x340, 0x348, 0x34C, 0x350, 0x354, 0x358, 0x370, 0x398
SET1, MODE, SPEED, STALL, SET2, ADDRESS, FLAG_A, ON_A, FLAG_D, ON_D, FLAG_C, ON_C, PAIR2 = 0x3B0, 0x3B4, 0x3B8, 0x3BC, 0x3C0, 0x3F4, 0x400, 0x404, 0x410, 0x414, 0x420, 0x424, 0x500
NAMES = {DMA1: "DMA1", ADDR1: "ADDR1", DMA3: "DMA3", TUNE: "TUNE", TUNEDATA: "TUNEDATA", VEXTRA: "+0x28", LINK: "LINK", ON_B: "ON_B", FLAG_B: "FLAG_B", VFIFO: "VFIFO", VHEAD: "VHEAD", VSTATE: "VSTATE", VTIME: "VTIME",
         VMODE: "VMODE", OWNER: "OWNER", ALT: "ALT", VSIZE: "+0x200", BULK: "BULK", BULK2: "BULK2", MASK0: "MASK0", SETUP: "SETUP", EP0: "EP0", COUNT0: "COUNT0", DATA0: "DATA0", READY: "+0x358", DATA1: "DATA1", MASK1: "MASK1",
         SET1: "SET1", MODE: "MODE", SPEED: "SPEED", STALL: "STALL", SET2: "SET2", ADDRESS: "ADDRESS", FLAG_A: "FLAG_A", ON_A: "ON_A", FLAG_D: "FLAG_D", ON_D: "ON_D", FLAG_C: "FLAG_C", ON_C: "ON_C", PAIR2: "+0x500"}
OFFSETS = {n: o for o, n in NAMES.items()}
# what a program may set in a register. All other bits have no known meaning or belong to the unit
BITS = {TUNE: 7, TUNEDATA: 0xFFFF, LINK: 0x8004FFFF, VFIFO: 3, VHEAD: 0xFF, VSTATE: 3, VTIME: 7, VMODE: 1, OWNER: 1, BULK: 0xF1F, BULK2: 1, MASK0: 15, MASK1: 15, EP0: 0x129, COUNT0: 0x7F, READY: 4, SET1: 0x35, MODE: 0x15,
        STALL: 0x3707, SET2: 1, PAIR2: 0x781}
OTHERS = [0x08, 0x0C, 0x14, 0x18, 0x1C, 0x100, 0x108, 0x10C, 0x180, 0x188, 0x18C, 0x1C0, 0x1CC, 0x1D0, 0x374, 0x37C, 0x380, *range(0x504, 0x524, 4), *range(0x550, 0x574, 4), 0x580, 0x584, 0x588, 0x590]      # on the page, but never used
LENGTHS = {0x39C: (0, 0), 0x3A0: (0, 8), 0x368: (1, 0), 0x36C: (1, 8)}      # length of a received packet: (which buffer, shift)
WHILE_ON = {LINK, DMA1, ADDR1, DMA3, TUNE, TUNEDATA, ON_A, ON_B, ON_C, ON_D, FLAG_A, FLAG_B, FLAG_C, FLAG_D, VFIFO, VSTATE, OWNER, BULK, BULK2, MASK0, EP0, COUNT0, DATA0, DATA1, MASK1, STALL, PAIR2}      # the others only before connecting
SHARED = {BULK, EP0, STALL, ON_A, ON_B, ON_D}                               # changed by read, change, write: "Events"
GO, DONE, ABORT, TO_RAM, IDLE, LENGTH = 1 << 31, 1 << 30, 1 << 29, 1 << 28, 1 << 27, (1 << 27) - 1                          # bits of DMA1
TUNING = [(0x01, 0x3B), (0x0C, 0x83), (0x0E, 0x79), (0x15, 0x0C), (0x16, 0x00), (0x18, 0x05)]                               # "Fine adjustment"
EVENTS = {FLAG_A: 0x012480DD, FLAG_B: 1 << 25, FLAG_C: 0, FLAG_D: 0x300}                                          # flags that a program must not lose
RATE = CLOCK / 5.2e6                                                        # cycles for a byte between the unit and the RAM: 5 MB/s have been measured in high speed

# ---------------------------------------------------------------- the tables of the page
# "A |= 4" = read, set, write; "A -= 4" = the same with bits to 0; "A = 4" = write; "A ? 4" = read until the bit is 1; "A ! 4" = until it is 0; "A ~ 4" = this bit is 0 or 1; "A * 0" = any value; "DMA1 + 0" = the
# length; "DATA1 fill" and "DATA1 take" = all words of a packet with their masks; (...) = may be left out
PREPARE = "BULK |= 1; BULK -= F00; BULK -= 1"
EMPTY = "DMA1 = 8000000; DMA1 |= 20000000; DMA1 ? 40000000"
ORDER = {3: "LINK |= 40000; LINK ! 40000", 4: "LINK |= 80000000", 5: "VFIFO |= 2; VFIFO -= 2", 6: "DMA1 -= 80000000; DMA1 |= 20000000; DMA1 ? 40000000; DMA1 = 8000000",
         7: "SET1 |= 4; ON_B = 0; SET2 = 1; SET1 |= 34; MODE |= 1", 8: "MODE ~ 10", 9: "EP0 = 20; STALL = 3700; COUNT0 = 0; BULK |= 4; +0x358 |= 4", 10: "FLAG_B = FFFFFFFF; ON_B = F000000",
         11: "FLAG_A = FFFFFFFF; ON_A = 0; ON_A = 70005", 12: "LINK |= FFFF; SET2 |= 1", 13: "VFIFO -= 1; VMODE -= 1; OWNER -= 1", 14: "FLAG_D = FFFFFFFF; ON_D = 0; ON_D |= 303", 15: "BULK = 0; BULK2 = 0; SET1 -= 1",
         16: "LINK -= 80000000"}
WEBCAM = {**ORDER, 4: "MODE |= 4; SET1 |= 1", 5: "", 6: "", 9: "EP0 = 20; STALL |= 700; COUNT0 = 0; BULK |= 4; +0x358 |= 4", 13: "+0x28 = 80030100; VMODE = 1; VHEAD = C; VTIME = 3; +0x200 = 4",
          14: "(FLAG_D = FFFFFFFF); (ON_D = 0); ON_D = 300", 15: "SET1 -= 1; MODE -= 4"}
ONE, INTO, SEND, FROM, PICTURE = "Receive one packet", "Receive with DMA", "Send one packet by the processor", "Send with DMA", "Sending a picture"
# BULK2 |= 1 stands on the page before and behind the other writes of step 3, and so do flag and enable bit in step 8: both orders are right, see Story.add
START = {ONE: {1: PREPARE, 2: "DMA1 = 8000000", 3: "BULK2 |= 1; BULK |= 4", 5: "FLAG_A = 80; ON_A |= 80", 6: "BULK |= 200"},
         INTO: {1: PREPARE, 2: EMPTY, 3: "BULK2 |= 1; BULK |= 4", 4: "ADDR1 * 0; DMA1 + 0; DMA1 |= 10000000", 5: "FLAG_B = 2000000; ON_B |= 2000000", 6: "DMA1 |= 80000000; BULK |= 200"},
         SEND: {1: PREPARE, 3: "BULK2 |= 1; BULK |= 4; BULK |= 100", 4: "DATA1 fill", 5: "FLAG_A = 40; ON_A |= 40", 6: "BULK |= 10"},
         FROM: {1: PREPARE, 2: "OWNER -= 1", 3: "BULK2 |= 1; BULK |= 4; BULK |= 100", 4: "ADDR1 * 0; DMA1 + 0; DMA1 -= 10000000", 5: "FLAG_A = 8000; ON_A |= 8000", 6: "DMA1 |= 80000000"},
         PICTURE: {1: "VSTATE ! 2", 2: "VFIFO |= 2; VFIFO -= 2; VSTATE = 1; OWNER |= 1", 3: "ADDR1 * 0; DMA1 + 0; DMA1 -= 10000000; FLAG_A = 1000000; ON_A |= 1000000; DMA1 |= 80000000"}}
END = {ONE: {8: "ON_A -= 80; FLAG_A = 80", 9: "BULK -= 300", 10: PREPARE + "; DATA1 take; BULK |= 8"}, INTO: {8: "ON_B -= 2000000; FLAG_B = 2000000", 9: "BULK -= 300"},
       SEND: {8: "ON_A -= 40; FLAG_A = 40", 9: "BULK -= 300"}, FROM: {8: "ON_A -= 8000; FLAG_A = 8000", 9: "BULK -= 300"},
       PICTURE: {4: "ON_A -= 1000000; FLAG_A = 1000000; FLAG_A = 200000; FLAG_A ? 200000", 5: "VSTATE = 2"}}
CLEAN = {1: "FLAG_A = 1; " + PREPARE, 2: EMPTY, 4: "ON_A = 70005"}
SEND0, FILL0, WAIT0 = {1: "EP0 |= 1; COUNT0 = 0"}, {3: "FLAG_A = 10; ON_A |= 10", 4: "EP0 |= 108"}, {1: "EP0 |= 20; EP0 -= 1", 3: "FLAG_A = 8; ON_A |= 8", 4: "EP0 |= 100"}
SENT0, STATUS0, GOT0 = {5: "ON_A -= 10; FLAG_A = 10; EP0 -= 100"}, {5: "ON_A -= 8; FLAG_A = 8; EP0 -= 100; (EP0 |= 20)"}, {5: "ON_A -= 8; FLAG_A = 8; EP0 -= 100", 6: "DATA0 take; EP0 |= 20"}


class Item:
    """one step of a table"""
    def __init__(self, title, chapter, step, text):
        self.optional = text[0] == "("; self.title, self.chapter, self.step = title, chapter, step; name, op, *x = text.strip("()").split(); self.name, self.op, self.x = name, op, int(x[0], 16) if x else 0

    def fits(self, e):
        name, op, old, new = e[:4]; x = self.x
        if name != self.name: return False
        if op != "=" or self.op in ("fill", "take", "?", "!"): return op == self.op and (op in ("fill", "take") or old == x)
        if self.op == "~": return not (old ^ new) & ~x
        if self.op == "+": return old & LENGTH == 0 and new & LENGTH != 0 and (old ^ new) & ~LENGTH == 0
        return self.op == "*" or new == {"=": x, "|=": old | x, "-=": old & ~x}[self.op]

    def __str__(self):
        n, x = self.name, self.x; bits = "bit" if x and not x & x - 1 else "bits"; which = str(x.bit_length() - 1) if bits == "bit" else "0x%X" % x
        return {"fill": "the data into %s" % n, "take": "the data out of %s" % n, "?": "wait until %s bit %s = 1" % (n, which), "!": "wait until %s bit %s = 0" % (n, which), "*": "%s = address" % n, "+": "%s |= length" % n,
                "~": "%s bit %s = 0 or 1" % (n, which), "-=": "%s %s %s = 0" % (n, bits, which)}.get(self.op, "%s %s 0x%X" % (n, self.op, x))


def items(title, chapter, table): return [Item(title, chapter, step, t.strip()) for step, line in table.items() for t in line.split(";") if t.strip()]


def compare(want, have):
    """the best fit of two lists: (steps that are missing, writes that no step wants). A write that changes nothing is only used where it fits"""
    i = j = 0
    while i < len(want) and j < len(have):                                  # nearly always everything is right
        if want[i].fits(have[j]): i += 1; j += 1
        elif have[j][4]: j += 1
        elif want[i].optional: i += 1
        else: break
    if all(w.optional for w in want[i:]) and all(e[4] for e in have[j:]): return [], []
    n, k = len(want), len(have); best = [[0] * (k + 1) for _ in range(n + 1)]; worth = lambda w, e: 102 - e[4] - w.optional
    for i in reversed(range(n)):
        for j in reversed(range(k)): best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + worth(want[i], have[j]) if want[i].fits(have[j]) else 0)
    i = j = 0; missing, extra = [], []
    while i < n or j < k:
        if i < n and j < k and want[i].fits(have[j]) and best[i][j] == best[i + 1][j + 1] + worth(want[i], have[j]): i += 1; j += 1
        elif i < n and (j == k or best[i][j] == best[i + 1][j]): missing.append(want[i]); i += 1
        else: extra.append(have[j]); j += 1
    return [w for w in missing if not w.optional], [e for e in extra if not e[4]]


class Story:
    """what the program has written for one kind of work since the last start. An entry: (register, "=" or what was done, old value, new value, True = it has changed nothing)"""
    def __init__(self): self.events, self.end, self.broken = [], [], False              # end: steps that the last transfer still needs; broken: it was given up, so anything may come before the next one

    def add(self, name, op, old, new, weak=False):
        l = self.events; e = (name, op, old, new, weak); at = len(l)
        if l and op != "=" and l[-1][:3] == e[:3]: return                               # looks at the same bit again
        if name == "BULK2":
            while at and l[at - 1][0] == "BULK" and l[at - 1][3] & ~l[at - 1][2] in (0, 4, 0x100) and l[at - 1][3] & 4 and not l[at - 1][2] & ~l[at - 1][3]: at -= 1
        if name[:3] == "ON_" and at and l[at - 1][0] == "FLAG_" + name[3] and l[at - 1][3] == old & ~new: at -= 1
        l.insert(at, e)

    def cut(self, first):
        """forgets everything before the last beginning of a table"""
        l = self.events; at = next((i for weak in (False, True) for i in reversed(range(len(l))) if l[i][4] == weak and first.fits(l[i])), 0); self.events = l[at:]

    def on(self, name, bit): return any(e[0] == name and e[1] == "=" and e[3] & ~e[2] & bit for e in self.events)             # has it been switched on?


class Move:
    """what DMA1 is doing. at: when the next packet has been moved, None = it waits for the other side"""
    def __init__(self, kind, address, length, at, copy=b""): self.kind, self.start, self.address, self.left, self.at, self.copy = kind, address, address, length, at, copy


class Request:
    """a control request that the program has to answer"""
    def __init__(self, d): self.kind, self.what, self.value, self.index, self.length = struct.unpack("<BBHHH", d); self.total = 0; self.short = self.ended = False

    def __str__(self): return "%02X %02X %04X %04X %d" % (self.kind, self.what, self.value, self.index, self.length)
    def to_pc(self): return self.kind >> 7 and self.length


class UsbUnit(Block):
    base, IRQ = 0xD1100000, (0x35,)
    # unknown, see "Still to be measured": the likely answer stands here, a test should also try the other one
    tells_all = False       # A2 comes for the requests that the unit answers itself, too
    empty_bit = True        # EP0 bit 6 = 1 after a packet of length 0
    sent_early = True       # A15 comes when the last packet is in the FIFO; False = when the computer has it
    other_flag = True       # D0 after GET_STATUS, SET_FEATURE and so on
    reset_early = False     # A0 comes at the beginning of a bus reset, when SPEED is not valid yet; False = at the end
    flag_again = True       # A7 comes once more if a packet is already waiting when "Receive one packet" is started; False = only when it arrives
    empty_again = True      # A21 comes again and again while the computer asks and the video FIFO is empty; False = once
    stall_empties = False   # when the computer ends a stall of endpoint 2 the packets that wait there are thrown away; False = the next command comes behind them
    buffers = 2             # for received packets
    room = 2                # packets that can wait for the computer

    def __init__(self, m):
        for h in getattr(self, "hooks", []): m.u.hook_del(h)                # m.boot() starts all parts again
        super().__init__(m); self.said, self.hooks = set(), []; self.pc = None; self.power, self.since = bool(m.usb), None; self.left = None; self.r = {LINK: GO}; self.start_values()
        self.sent = self.received = 0                                       # bytes over the bulk endpoints or the video, for tests
        self.ranges = {}; self.count = 0; self.late = False                 # buffers that have been sent before; setup packets; the last one came in the middle of another request
        self.places, self.looked = {}, {}                                   # (register, changed by the interrupt): where; what the program has read last

    def say(self, what, chapter):
        what = "USB: %s [usb.md, %s]" % (what, chapter)
        if what not in self.said: self.said.add(what); self.m.problem(what)

    def start_values(self):
        """after a reset of the unit. What is really in the registers then is unknown, so the model takes what does most harm: old flags, old switches"""
        link = self.r.get(LINK, GO) & GO
        self.r = {VEXTRA: 0x00543210, 0x100: 1, 0x15C: 0xFD5FFFF3, 0x180: 1, 0x1C0: 1, 0x1CC: 0x6A108400, VSIZE: 0x1D, 0x3C8: 0xFF, 0x374: 1, 0x344: 6, VTIME: 8, VFIFO: 1, OWNER: 1, SET1: 1, BULK: 0x302, MODE: 0x10,
                  LINK: 0x71000000 | link, ON_A: 0, ON_B: 0, ON_C: 0, ON_D: 0}
        self.flags = {FLAG_A: 0x03FFFFFF, FLAG_B: 0x7F000000, FLAG_C: 0x7FFF, FLAG_D: 0x3303}; self.busy = {}; self.phase = "off"; self.order = Story(); self.work, self.zero = Story(), Story(); self.tuned = []; self.tuning = {}
        self.move = None; self.stopped = False; self.rx, self.tx = [], []; self.next_buffer = self.last_buffer = 0; self.masks, self.fill, self.taken, self.rest = {}, {}, {}, {}
        self.fifo = bytearray(); self.picture = self.mark = 0; self.length_read = self.refused = False; self.running = None; self.stamp = 0; self.high = None; self.resetting = False; self.disconnected()

    def disconnected(self):
        """what a bus reset or the end of the connection brings back to the start"""
        self.address = 0; self.alts = [0] * 8; self.configured = False; self.toggle = {0: 0, 1: 0, 2: 0}; self.own = self.request = None; self.answer = self.sending = self.got = None; self.halves = 2; self.setup_data = bytes(8)
        self.tx.clear(); self.drop(); self.fill, self.taken, self.rest = {}, {}, {}; self.r[STALL] = self.r.get(STALL, 0) & ~7; self.last = None; self.asleep = False

    def drop(self): self.rx.clear(); self.length_read = False; self.used_up(DATA1)          # received packets are thrown away

    # ------------------------------------------------------------ registers
    def value(self, o):
        """what the program reads, without the effects of reading"""
        r, now = self.r, self.m.cycles
        if o in self.flags: return self.flags[o] | (self.flags[FLAG_A] & 0xFFFFFF if o == FLAG_B else 0)
        if o == ON_B: return r[ON_B] | r[ON_A] & 0xFFFFFF
        if o == DMA1: return r.get(DMA1, 0) & ~LENGTH | (self.move.left if self.move else r.get(DMA1, 0) & LENGTH)
        if o == EP0: return r.get(EP0, 0) & 0x101 | (2 + 2 * (self.count & 1)) * (self.halves < 2) | 0x10 * (self.sending is not None) | 0x40 * (self.got is not None and self.got[1]) | 0x80
        if o == BULK2: return r.get(BULK2, 0) & 1 | 4 * (self.rx[0][0] if self.rx else self.last_buffer)
        if o == SPEED: return 0x60 | 2 * (not self.high)
        if o == SET1: return r.get(SET1, 0) | 8
        if o == ADDRESS: return self.address | 0x80 * self.configured
        if o == ALT: return sum(a << 4 * i for i, a in enumerate(self.alts))
        if o == VSTATE: return 0x80 | r.get(VSTATE, 0) & 1 | 2 * bool(self.mark)
        if o in (0x168, 0x16C): return now * 8000 // CLOCK >> (0 if o == 0x168 else 8) & 255
        return r.get(o, 0)

    WAITS = {LINK: "!", DMA1: "?", TUNE: "!", VSTATE: "!", FLAG_A: "?"}; BIT = {LINK: 0x40000, DMA1: DONE, DMA3: DONE, TUNE: 1, VSTATE: 2, FLAG_A: 0x200000}

    def read(self, o): v = self.looked[o] = self.look(o); return v

    def look(self, o):
        if o == SETUP: return self.read_setup()
        if o in (DATA0, DATA1): return self.take(o)
        if o in LENGTHS: return self.read_length(o)
        if o == SPEED and (self.high is None or self.resetting): self.say("SPEED read before the bus reset is over", "Registers")
        if o in self.busy:                                                  # a command that takes some time: the first looks still see it at work
            self.busy[o] -= 1
            if self.busy[o]: return {LINK: self.value(LINK) | 0x40000, TUNE: self.r.get(TUNE, 0) | 1}.get(o, self.r.get(o, 0) & ~DONE | ABORT)
            self.settle(o)
        v = self.value(o); op = self.WAITS.get(o)
        if op and bool(v & self.BIT[o]) == (op == "?"):
            for s in (self.order,) if self.phase == "order" else (self.work,): s.add(NAMES[o], op, self.BIT[o], 0, True)
        return v

    def settle(self, o):
        del self.busy[o]
        if o in (DMA1, DMA3): self.r[o] = self.r.get(o, 0) & IDLE | DONE
        if o == TUNE: self.r[TUNE] = self.r[TUNE] & ~1

    def write(self, o, v):
        name = NAMES.get(o)
        if o in OTHERS: return self.say("+0x%03X written: nothing is proven about this endpoint, it is not modelled" % o, "Other endpoints")
        if name is None or o in (SETUP, SPEED, ALT, ADDRESS): return self.say("%s written, which nobody ever does" % (name or "+0x%03X" % o), "Check list")
        if o in self.busy:
            self.settle(o)
            if o in (DMA1, DMA3): self.say("%s written although the channel is still being emptied (wait until bit 30 = 1)" % name, "DMA of the unit")
        if o != LINK and self.phase != "on" and self.m.part(System).r.get(8, 0) & 0x100: self.say("%s written while the transceiver is off (0xD0000008 bit 8 = 1)" % name, "Order, step 1")
        if o != LINK and LINK in self.busy: self.settle(LINK); self.say("%s written while the unit is still being reset (LINK bit 18)" % name, "Order, step 3")
        old = self.value(o); strange = v & ~old & ~self.looked.get(o, 0) & ~BITS.get(o, 0xFFFFFFFF)               # a bit of the unit that was still 1 when the program has read it does no harm
        if strange: self.say("%s = 0x%X sets bits that have no known meaning (0x%X)" % (name, v, strange), "Registers")
        if o == LINK: return self.link(v, old)
        if o in (MASK0, MASK1): self.masks[o] = v; self.r[o] = v; return
        if o in (DATA0, DATA1): return self.fill_in(o, v)
        if self.phase == "off" and self.left is None and not (o in (ON_A, ON_B, ON_C, ON_D) and not v & ~old or o in self.flags): self.say("%s written before the reset of the unit, which makes it undone" % name, "Order, step 3")
        if self.phase == "order": self.order.add(name, "=", old, v, old == v and o not in self.flags or o in self.flags and not v & self.flags[o])
        if self.phase == "on": self.alone(o, name); self.follow(o, name, old, v)
        if o in self.flags: self.flags[o] &= ~v; return
        f = self.DO.get(o)
        if f: f(self, v, old)
        else: self.r[o] = v
        if o in (EP0, BULK, STALL): self.news()
        if o in (ON_A, ON_B, ON_C, ON_D):
            self.r[o] = v & (0xFF000000 if o == ON_B else 0xFFFFFFFF); self.ask()

    def alone(self, o, name):
        """nobody may come in between while a register is read, changed and written: an interrupt that does the same would be lost"""
        if o not in SHARED: return
        u, l = self.m.u, self.places; cpsr = u.reg_read(UC_ARM_REG_CPSR); irq = cpsr & 0x1F == 0x12
        if irq or not cpsr & 0x80 and not self.m.part(Interrupts).masked(0x35): l.setdefault((o, irq), u.reg_read(UC_ARM_REG_PC))
        if (o, True) in l and (o, False) in l:
            self.say("%s is changed by the interrupt (%08X) and also by a thread while the interrupt is open (%08X): one of the changes can get lost" % (name, l[o, True], l[o, False]), "Events, shared registers")

    ZERO, WORK = {ON_A: 0x18, FLAG_A: 0x18}, {ON_A: 0x012080C0, FLAG_A: 0x012080C1, ON_B: 0x02000000, FLAG_B: 0x02000000}   # bits of the shared registers that belong to endpoint 0, to the bulk endpoints and the video

    def follow(self, o, name, old, v):
        """puts a write into the story to which it belongs, while the unit is connected"""
        if o not in WHILE_ON: return self.say("%s written while connected: it is only touched before" % name, "After a bus reset")
        if o in self.flags:
            if o == FLAG_A and v & self.flags[o] & 1: self.work.events = []                # now it knows
            lost = v & self.flags[o] & EVENTS[o]
            if lost & lost - 1: self.say("%s = 0x%X clears several events at once (0x%X), some may be lost" % (name, v, lost), "Events")
            for s, bits in (self.zero, self.ZERO), (self.work, self.WORK):
                if v & bits.get(o, 0): s.add(name, "=", v, v, not v & self.flags[o])
        elif o in (ON_A, ON_B, ON_C, ON_D):
            if o == ON_B and (v ^ self.r[ON_A]) & 0xFFFFFF: self.say("ON_B = 0x%X: it reads the enable bits of group A, too, and nobody knows what other values do there. Read, change, write" % v, "Check list")
            f = {ON_A: FLAG_A, ON_B: FLAG_B, ON_C: FLAG_C, ON_D: FLAG_D}[o]; new = v & ~old & self.flags[f] & EVENTS[f] & ~0x70005
            if new: self.say("%s |= 0x%X, but this flag is still set from something older: clear, then enable, then start" % (name, new), "Events")
            for s, bits in (self.zero, self.ZERO), (self.work, self.WORK):
                if old == v or (old ^ v) & bits.get(o, 0) or v == 0x70005: s.add(name, "=", old, v, not (old ^ v) & bits.get(o, 0))
        elif o in (EP0, COUNT0): b = BITS[EP0] if o == EP0 else ~0; self.zero.add(name, "=", old & b, v & b, old & b == v & b)
        elif o in (BULK, BULK2, DMA1, ADDR1, OWNER, VFIFO, VSTATE): b = BITS.get(o, ~0); self.work.add(name, "=", old & b, v & b, old & b == v & b and o != VSTATE)

    def judge(self, want, have):
        """compares a part of the program with a table and says what is different"""
        missing, extra = compare(want, have)
        for w in missing[:3]:
            late = next((e for e in extra if w.fits(e)), None)
            if late: extra.remove(late)
            self.say("%s, step %s %s: %s" % (w.title, w.step, "in the wrong place" if late else "is missing", w), w.chapter)
        for name, op, old, new, _ in extra[:3]:
            what = {"fill": "data written into %s" % name, "take": "data read from %s" % name}.get(op, "%s = 0x%X" % (name, new) if name[:4] == "FLAG" else "%s changed from 0x%X to 0x%X" % (name, old, new))
            self.say("%s: %s, which no step wants" % (want[-1].title, what), want[-1].chapter)
        return not missing and not extra

    def ask(self):
        if self.irq_active(0x35): self.m.irq(0x35)

    def irq_active(self, n): f, r = self.flags, self.r; return f[FLAG_A] & r[ON_A] | self.value(FLAG_B) & self.value(ON_B) | f[FLAG_C] & r[ON_C] | f[FLAG_D] & r[ON_D]

    def raise_flag(self, o, bits): self.flags[o] |= bits; self.ask()

    def unaware(self, zero=False):
        """the bus has been reset, but the program cannot know it yet or has not looked: whatever it starts now is no mistake. zero: a new setup packet does the same to endpoint 0"""
        return self.resetting or self.flags[FLAG_A] & 1 or zero and self.late and self.halves < 2

    def gone(self, what, chapter, zero=False):
        """the program wants something that is not there: a mistake, unless it has been thrown away just now"""
        if not self.unaware(zero): self.say(what, chapter)

    # ------------------------------------------------------------ switching on and off
    def link(self, v, old):
        if v & 0x40000:
            if self.phase == "on" and not old >> 31: self.say("the unit is reset while it is connected: disconnect first", "Speed")
            if self.m.part(System).r.get(8, 0) & 0x100: self.say("the unit is reset while the transceiver is off (0xD0000008 bit 8 = 1)", "Order, step 1")
            if v != old | 0x40000: self.say("LINK = 0x%X: step 3 only sets bit 18 (it was 0x%X)" % (v, old), "Order, step 3")
            self.start_values(); self.phase = "order"; self.busy[LINK] = 4; self.order.add("LINK", "=", old, old | 0x40000); return
        if LINK in self.busy: self.settle(LINK)
        if self.phase == "order": self.order.add("LINK", "=", old, v, old == v)
        elif v & ~GO != old & ~GO: self.say("LINK changed from 0x%X to 0x%X: only bit 31 is touched after the start" % (old, v), "Order")
        was, self.r[LINK] = self.r[LINK], v & 0x8000FFFF | 0x71000000
        if was >> 31 and not v >> 31: self.connect()
        if v >> 31 and not was >> 31:
            self.left = self.m.cycles; self.phase = "off"; self.move = None; self.work, self.zero = Story(), Story(); self.disconnected()

    def connect(self):
        s = self.m.part(System).r
        if not self.m.usb: self.say("connected, but nothing is plugged in (0xD0000068 bit 2)", "Shortest way to a drive, step 1")
        elif self.since is not None and self.m.cycles - self.since < CLOCK // 10: self.say("connected %.0f ms after the cable was put in, not 100" % ((self.m.cycles - self.since) * 1000 / CLOCK), "Shortest way to a drive, step 1")
        if self.left is not None and self.m.cycles - self.left < CLOCK * 4 // 10:
            self.say("connected again after %.0f ms: only for 400 ms it is known that a computer notices" % ((self.m.cycles - self.left) * 1000 / CLOCK), "Off, computer or charger")
        if s.get(8, 0) & 0x8100: self.say("connected with 0xD0000008 bit %d = 1" % (8 if s[8] & 0x100 else 15), "Order, step 1")
        if (s.get(0x10) | 0x4000, s.get(0x14), s.get(0xE0) | 0x800) != (0x7FFF, 0xEFFF, 0x193E): self.say("not all clock gates are open, and nobody knows which one belongs to USB", "Overview")         # without the two of the image sensor
        if self.phase != "order": self.say("connected without the reset and the rest of the order", "Order")
        else:
            cam = any(e[0] == "MODE" and e[3] & 4 for e in self.order.events); want = items("Switching on a webcam" if cam else "Switching on", "The webcam" if cam else "Order", WEBCAM if cam else ORDER)
            have = [e if e[0] != "ON_B" or e[3] != 0xD000000 else ("ON_B", "=", e[2], 0xF000000, e[4]) for e in self.order.events]        # the ROM leaves bit 25 to the transfers
            self.judge(want, have)
        self.phase = "on"; self.work, self.zero = Story(), Story(); self.work.broken = self.zero.broken = True

    def tune(self, v, old):
        self.r[TUNE] = v; self.busy[TUNE] = 2; d = self.r.get(TUNEDATA, 0)
        if self.phase != "on": self.say("written before connecting: the original does it after it", "Fine adjustment")
        if v == 7: self.tuning[d >> 8] = d & 255; self.tuned.append((d >> 8, d & 255))
        elif v == 5: self.r[TUNEDATA] = d & 0xFF00 | self.tuning.get(d >> 8, 0)
        else: self.say("TUNE = 0x%X, only 7 (write) and 5 (read) are known" % v, "Fine adjustment")

    def tunedata(self, v, old):
        if TUNE in self.busy: self.say("the next value comes before TUNE bit 0 is 0", "Fine adjustment")
        self.r[TUNEDATA] = v

    # ------------------------------------------------------------ endpoint 0
    def read_setup(self):
        if self.halves > 1: self.gone("SETUP read, but no setup packet is waiting (two reads for each one)", "Endpoint 0"); return 0
        v = int.from_bytes(self.setup_data[self.halves * 4:][:4], "little"); self.halves += 1; return v

    def ep0(self, v, old):
        if v & 0x20: self.got = None
        armed = self.listening(); self.r[EP0] = v & 0x101
        if v & 8: self.send0()
        elif self.listening() and not armed: self.wait0()

    def listening(self): return self.r.get(EP0, 0) & 0x101 == 0x100

    def begin0(self, what, table, wrong):
        """a packet for endpoint 0 is ready, or one is awaited: is everything before it right? Returns whether it makes sense"""
        s = self.zero; want = items(what, "Endpoint 0", table)
        if self.unaware(True): s.events, s.end, s.broken = [], [], True; return False         # the program does not know yet that nobody waits for this any more
        if s.broken: s.cut(want[0])
        self.judge(s.end + want, s.events); s.events, s.end, s.broken = [], [], True         # broken until its flag has come
        if self.request is None or self.request.ended:
            self.say("%s for endpoint 0, but no request waits for an answer%s" % (what, "" if self.last is None else ". The last one, %s, is answered by the unit itself" % self.last), "Endpoint 0, Who answers what")
            return False
        if self.halves < 2: self.say("%s: the setup packet has not been read yet" % what, "Endpoint 0")
        if wrong: self.say("%s in the request %s: %s" % (what, self.request, wrong), "Endpoint 0")
        return True

    def send0(self):
        q, d, n = self.request, bytes(self.fill.pop(DATA0, b"")), self.r.get(COUNT0, 0); self.rest.pop(DATA0, None); wrong = None
        if n != len(d) and (n or d): self.gone("COUNT0 = %d, but %d bytes have been written" % (n, len(d)), "Endpoint 0", True)
        if n > 64: self.say("a packet of %d bytes, 64 are possible" % n, "Endpoint 0"); n = 64
        d = d[:n].ljust(n, b"\xEE")
        if self.sending is not None: self.say("the packet before has not been sent yet (EP0 bit 4)", "Endpoint 0")
        if q and not q.ended:
            if q.to_pc():
                if q.total >= q.length: wrong = "the computer has got everything, now it sends the status"
                elif q.total + n > q.length: wrong = "%d bytes, but only %d are wanted" % (q.total + n, q.length)
                elif q.short: wrong = "one more packet after a short one"
            elif n: wrong = "the status is a packet without data, not with %d bytes" % n
            elif q.total < q.length: wrong = "the status comes before all %d bytes have been read" % q.length
        if self.begin0("Send one packet", {**SEND0, **({2: "DATA0 fill; COUNT0 = %X" % n} if n else {}), **FILL0}, wrong): self.sending = d; q.total += n; q.short = n < 64

    def wait0(self):
        q, wrong = self.request, None
        if q and not q.ended:
            if q.to_pc() and not q.total and not q.short: wrong = "the computer waits for data, it has not got any yet"
            if not q.to_pc() and q.total >= q.length: wrong = "nothing more will come, the computer waits for the status"
        self.begin0("Wait for one packet", WAIT0, wrong)

    # ------------------------------------------------------------ data ports
    SIZE = {15: 4, 7: 3, 3: 2, 1: 1}

    def mask(self, port):
        """bytes that the next word may contain; 0 = there is no mask"""
        m = self.masks.pop(MASK0 if port == DATA0 else MASK1, None); name = NAMES[port]
        if m is None: self.say("%s used without writing the mask before it" % name, "Registers, Bytes and words"); m = self.r.get(MASK0 if port == DATA0 else MASK1, 15)
        if m not in self.SIZE: self.say("mask 0x%X for %s: only F, 7, 3 and 1 are known" % (m, name), "Registers, Bytes and words")
        return self.SIZE.get(m, 4)

    def fill_in(self, port, v):
        name, d = NAMES[port], self.fill.setdefault(port, bytearray()); n = self.mask(port); short = n < 4
        if self.phase != "on": self.say("%s written while not connected" % name, "Order")
        if self.rest.get(port): self.say("another word for %s after one with less than 4 bytes: only the last one may be shorter" % name, "Registers, Bytes and words")
        limit = 64 if port == DATA0 else self.size()
        if len(d) + n > limit:
            self.say("more than %d bytes written into %s, a packet holds no more%s" % (limit, name, " in full speed" if limit == 64 and port == DATA1 else ""), "Overview" if port == DATA1 else "Endpoint 0")
            n = max(0, limit - len(d))
        if not d and port == DATA1 and any(flag == 0x40 for _, flag in self.tx): self.say("data written, but the last packet written by the processor has not been sent yet (A6)", "The four transfers")
        d += v.to_bytes(4, "little")[:n]; self.rest[port] = short
        (self.zero if port == DATA0 else self.work).add(name, "fill", 0, 0)

    def take(self, port):
        name = NAMES[port]; n = self.mask(port); packet = self.got[0] if port == DATA0 and self.got else self.rx[0][1] if port == DATA1 and self.rx else b""; at = self.taken.get(port, 0)
        (self.zero if port == DATA0 else self.work).add(name, "take", 0, 0); left = len(packet) - at
        if left <= 0: self.gone("%s read, but there are no data%s" % (name, " any more" if at else ""), "Endpoint 0" if port == DATA0 else "The four transfers", port == DATA0); return 0xEEEEEEEE
        if port == DATA1 and not self.length_read: self.say("the length of the received packet has not been read", "The four transfers, step 10"); self.length_read = True
        if port == DATA1 and self.move and self.move.kind == INTO: self.say("DATA1 read while the DMA fetches the packets", "The four transfers")
        if self.rest.get((port, "in")): self.say("%s read again after a word with less than 4 bytes: only the last one may be shorter" % name, "Registers, Bytes and words")
        if n > left: self.say("the mask for %s says %d bytes, but only %d are left" % (name, n, left), "Registers, Bytes and words"); n = left
        self.rest[port, "in"] = n < 4 and left > n; self.taken[port] = at + n; return int.from_bytes(packet[at:at + n].ljust(4, b"\xEE"), "little")

    def used_up(self, port):
        self.taken.pop(port, None); self.rest.pop((port, "in"), None)

    def read_length(self, o):
        which, shift = LENGTHS[o]
        if not self.rx: self.gone("length of a received packet read, but there is none", "The four transfers, step 10"); return 0
        if self.rx[0][0] != which: self.say("+0x%03X read, but BULK2 bit 2 = %d says that the length is in the other pair" % (o, self.rx[0][0]), "Registers"); return 0xEE
        self.length_read = True; return len(self.rx[0][1]) >> shift & 255

    # ------------------------------------------------------------ bulk endpoints and video
    def size(self): return 512 if self.high else 64

    def bulk(self, v, old):
        if v & 8:
            if not self.rx: self.gone("BULK bit 3 = 1, but there is no received packet", "The four transfers, step 10")
            else: self.free()
        self.r[BULK] = v & 0xF07
        if v & 0x10: self.begin(SEND)
        if v & 0x200 and (not old & 0x200 or self.work.on("ON_A", 0x80) or self.work.on("DMA1", GO)):
            if self.move and self.move.kind == INTO: self.begin(INTO)
            elif self.refused: self.r[BULK] &= ~0x200; self.refused = False
            elif not self.r.get(DMA1, 0) & TO_RAM or not self.r[DMA1] & LENGTH: self.begin(ONE)              # else the DMA is started too late, see dma1

    def free(self):
        """the oldest received packet has been read; BULK2 bit 2 points to the other buffer"""
        self.last_buffer = self.rx.pop(0)[0] ^ 1; self.length_read = False; self.used_up(DATA1)

    def begin(self, kind):
        """the last step of a transfer: is everything before it right? Then it runs"""
        s = self.work; want = items(kind, "The webcam, Sending a picture" if kind == PICTURE else "The four transfers", START[kind]); t = self.move; unaware = self.unaware()
        if sum(e[0] == "DMA1" and e[3] & ABORT and not e[4] for e in s.events) > sum(i.x == ABORT for i in s.end + want): s.end, s.broken = [], True             # an abort: whatever was going on needs no proper end
        if s.broken: s.cut(want[0])
        if unaware: s.events = []
        else: self.judge(s.end + want, s.events); s.events, s.end, s.broken = [], [], True                 # broken until its flag has come
        if not self.configured and not unaware: self.say("%s started before the computer has chosen the configuration (A18)" % kind, "After a bus reset")
        if kind == PICTURE and self.configured and not self.alts[1] and not self.flags[FLAG_D] & 0x200: self.say("a picture is sent, but the computer has chosen setting 0 (ALT bits 7:4), so nobody fetches it", "The webcam")
        if self.stopped: self.say("%s started, but the transfer before was stopped in the middle and the DMA not emptied (DMA1 bit 29)" % kind, "Stall, toggles, abort"); self.stopped = False
        if kind in (ONE, SEND) and t: self.say("%s started while the DMA is still at work" % kind, "The four transfers")
        self.running = kind
        if kind == SEND:
            d = bytes(self.fill.pop(DATA1, b"")); self.rest.pop(DATA1, None)
            if d: self.tx.append((d, 0x40))
            else: self.say("a packet without data: bulk packets of length 0 are never sent", "The four transfers")
        if kind == ONE and self.rx and self.flag_again: self.finished(); self.raise_flag(FLAG_A, 0x80)             # a packet that has been waiting in the second buffer
        self.next_packet()

    def finished(self):
        """its flag comes now, after that some steps are left"""
        kind, self.running = self.running, None
        if kind: self.work.end = items(kind, "The webcam, Sending a picture" if kind == PICTURE else "The four transfers", END[kind]); self.work.broken = False

    def dma1(self, v, old):
        r, t = self.r, self.move
        if v & ABORT: self.wrote(); self.tx.clear(); self.fill.pop(DATA1, None); self.rest.pop(DATA1, None); self.move = None; self.stopped = False; r[DMA1] = v; self.busy[DMA1] = 3; return
        if t and v & GO:
            if v != old: self.say("DMA1 = 0x%X written while a transfer is running" % v, "DMA of the unit")
            return
        if t: self.wrote(); self.move = None; self.stopped = True
        r[DMA1] = v
        if not v & GO: return
        n, a = v & LENGTH, r.get(ADDR1, 0); kind = INTO if v & TO_RAM else PICTURE if r.get(OWNER, 0) & 1 else FROM; wrong = self.unfit(kind, a, n)
        if wrong: self.say("%s: %s" % (kind, wrong), "DMA of the unit"); r[DMA1] = v & ~(GO | LENGTH); self.refused = kind == INTO; self.work = Story(); self.work.broken = True; return
        self.move = Move(kind, a, n, None, b"" if kind == INTO else self.m.read(a, n))
        if kind != INTO: self.written(a, n)
        if kind != INTO or r[BULK] & 0x200: self.begin(kind)                # receiving begins with BULK bit 9

    def unfit(self, kind, a, n):
        if not n: return "length 0"
        if a & 3: return "the address 0x%X is no multiple of 4" % a
        if not (a + n <= RAM_SIZE or 0xF8000000 <= a and a + n <= 0xF8010000): return "the address 0x%X is not in the RAM (or a second view of it)" % a
        if n > 0x3FFFF: return "%d bytes: the length has at least 18 bits, more is not known" % n
        if kind != PICTURE and n % 512: return "%d bytes are no multiple of 512" % n
        if kind == INTO and a & 15: return "the buffer at 0x%X is not aligned to 16, its neighbours in the cache suffer" % a

    def next_packet(self):
        """the DMA goes on if it has waited for the other side"""
        t = self.move
        if not t or t.at: return
        if t.kind == INTO: n = len(self.rx[0][1]) if self.rx and self.r.get(BULK, 0) & 0x200 else 0
        elif t.kind == FROM: n = self.size() if t.left and len(self.tx) < self.room else 0
        else: n = min(t.left, 512) if len(self.fifo) < 2048 else 0
        if n: t.at = self.m.cycles + int(n * RATE)

    def moved(self):
        """one packet has arrived in the RAM or in the FIFO"""
        t = self.move; t.at = None
        if t.kind == INTO:
            if not self.rx: return
            d = self.rx[0][1]; self.free()
            if len(d) > t.left: self.say("a packet of %d bytes arrives, but the DMA only has room for %d" % (len(d), t.left), "The four transfers"); d = d[:t.left]
            self.m.write(t.address, d); t.address += len(d); t.left -= len(d)
            if len(d) < self.size() and t.left: self.say("a packet of only %d bytes arrives while the DMA still waits for %d: nobody knows what happens" % (len(d), t.left), "The four transfers")
            if not t.left: self.wrote(); self.finish(FLAG_B, 1 << 25)
        else:
            n = min(t.left, 512 if t.kind == PICTURE else self.size()); d = self.m.read(t.address, n); t.address += n; t.left -= n
            if t.kind == PICTURE: self.fifo += d
            else: self.tx.append((d, 0 if t.left or self.sent_early else 0x8000))
            if not t.left and self.m.read(t.start, len(t.copy)) != t.copy: self.say("%s: the data were changed while they were being sent" % t.kind, "The four transfers")
            if not t.left and (t.kind == PICTURE or self.sent_early): self.finish(FLAG_A, 1 << 24 if t.kind == PICTURE else 0x8000)
        self.next_packet(); self.news()

    def news(self):
        """the computer may get another answer from now on"""
        if self.pc: self.pc.hurry()

    def finish(self, flags, bit): self.move = None; self.r[DMA1] &= ~(GO | LENGTH); self.finished(); self.raise_flag(flags, bit)

    def wrote(self):
        """tells the cache what is new in the RAM"""
        t = self.move
        if t and t.kind == INTO and t.address > t.start and t.start < RAM_SIZE: self.m.part(Cache).unit_wrote(t.start, t.address - t.start + 15 & ~15)

    def written(self, a, n):
        """has the processor written into this buffer without emptying the write buffer afterwards? That is known from the second time on that the buffer is sent, because somebody has to watch it"""
        cache, l = self.m.part(Cache), self.ranges

        def clean():
            if cache.r.get(0x10): l.update({k: (size, False) for k, (size, _) in l.items()})

        def seen(*_):
            if not l[a][1] or cache.r.get(0x10): clean(); cache.r[0x10] = 0; l[a] = l[a][0], True

        clean(); size, dirty = l.get(a, (0, False))
        if dirty and cache.on(): self.say("a buffer is sent that the processor has written, but the write buffer was not emptied after that (cache, +0x10)", "DMA of the unit")
        if n > size and a < RAM_SIZE and len(self.hooks) < 16: l[a] = n, dirty; self.hooks.append(self.m.u.hook_add(UC_HOOK_MEM_WRITE, seen, None, a + size, a + n - 1))

    def stall(self, v, old):
        new = v & ~old if not self.unaware() else 0; ends = v >> 8 & 7; who = "" if self.last is None else ". The last one, %s, is answered by the unit itself" % self.last
        if old & ~v & 7 & ~ends: self.say("STALL = 0x%X takes a stall back: that does the computer, or the bits 10:8" % v, "Stall, toggles, abort")
        if new & 1 and (not self.request or self.request.ended): self.say("a stall for endpoint 0, but no request waits for an answer" + who, "Who answers what"); v &= ~1
        elif new & 1:
            self.request.ended = True
            if self.halves < 2 and not self.late: self.say("a stall for endpoint 0 before the setup packet has been read", "Endpoint 0")
        if new & 6 and not self.configured: self.say("a stall for a bulk endpoint before the computer has chosen the configuration", "Stall, toggles, abort")
        if new & 2 and self.tx: self.say("a stall for the endpoint to the computer, but %d packets are still waiting in the FIFO: nobody knows whether they go out before it" % len(self.tx), "Stall, toggles, abort")
        self.r[STALL] = (old | v) & 7 & ~ends
        if v & 0x200: self.toggle[1] = 0; self.tx.clear()                   # guess: also throws away what is waiting
        if v & 0x400: self.toggle[2] = 0; self.drop()

    def vfifo(self, v, old):
        self.r[VFIFO] = v
        if v & 2: self.fifo.clear(); self.mark = 0

    def vstate(self, v, old):
        self.r[VSTATE] = v
        if v & 1: self.picture ^= 1; self.stamp = self.m.cycles // 24
        if v & 2: self.mark = 1

    def pair2(self, v, old):
        if v & ~1: self.say("+0x500 = 0x%X: bulk pair 2 is not modelled" % v, "Other endpoints")

    def dma3(self, v, old):
        self.r[DMA3] = v
        if v & ABORT: self.busy[DMA3] = 3
        elif v & ~(IDLE | DONE): self.say("DMA3 = 0x%X: bulk pair 2 is not modelled" % v, "Other endpoints")

    DO = {DMA1: dma1, DMA3: dma3, EP0: ep0, BULK: bulk, STALL: stall, VFIFO: vfifo, VSTATE: vstate, PAIR2: pair2, TUNE: tune, TUNEDATA: tunedata}

    # ------------------------------------------------------------ requests that the unit answers itself
    def standard(self, q):
        """what comes back: bytes, or "stall" """
        k, w, v, i = q.kind, q.what, q.value, q.index; halt = {0x81: 2, 0x02: 4}.get(i, 0)
        if w == 0 and k in (0x80, 0x81, 0x82): return bytes([1 if k == 0x80 else bool(self.r[STALL] & halt) if k == 0x82 else 0, 0])[:q.length]
        if w in (1, 3) and (k == 2 and v == 0 and (halt or i in (0, 0x80, 0x83, 0x85)) or k == 0 and v == 1): return b""
        if w == 8 and k == 0x80: return bytes([self.configured])[:q.length]
        if w == 10 and k == 0x81 and i < 8: return bytes([self.alts[i]])[:q.length]
        if w in (5, 9) and k == 0 or w == 11 and k == 1 and (i, v) in ((0, 0), (1, 0), (1, 1), (1, 2), (1, 3)): return b""
        return "stall"

    def perform(self, q):
        """the computer has got the status"""
        w, v, bit = q.what, q.value, {0x81: 2, 0x02: 4}.get(q.index, 0)
        if w == 5: self.address = v & 127; self.raise_flag(FLAG_D, 1 << 8)
        elif w == 9: self.configured = bool(v & 255); self.alts = [0] * 8; self.toggle.update({1: 0, 2: 0}); self.r[STALL] &= ~6; self.raise_flag(FLAG_A, 1 << 18)
        elif w == 11: self.alts[q.index] = v; self.raise_flag(FLAG_D, 1 << 9)
        else:
            if w == 1 and q.kind == 2 and bit: self.r[STALL] &= ~bit; self.toggle[bit // 2] = 0
            if w == 1 and q.kind == 2 and bit == 4 and self.stall_empties: self.drop()
            if w == 3 and q.kind == 2: self.r[STALL] |= bit
            if self.other_flag: self.raise_flag(FLAG_D, 1)

    # ------------------------------------------------------------ the cable: what the computer sees and sends
    def attached(self): return bool(self.phase == "on" and self.m.usb and not self.m.part(System).r.get(8, 0) & 0x100)

    def state(self):
        """what is going on in the unit, in words: for whoever looks for the reason of a silence"""
        if not self.attached(): return "the unit is %s" % ("disconnected, LINK bit 31 = 1" if self.phase != "on" else "connected, but the transceiver is off" if self.m.usb else "without a cable")
        t, l = self.move, []
        done = [name for name, f in (("A", self.flags[FLAG_A] & self.r[ON_A]), ("B", self.flags[FLAG_B] & self.r[ON_B]), ("D", self.flags[FLAG_D] & self.r[ON_D])) for name in [name + str(i) for i in range(32) if f >> i & 1]]
        if t: l.append("%s: %d bytes are missing" % (t.kind, t.left))
        elif self.running: l.append("%s: started" % self.running)
        if self.rx: l.append("received, but not fetched: " + ", ".join("%d bytes" % len(d) for _, d in self.rx))
        if self.tx: l.append("waiting for the computer: " + ", ".join("%d bytes" % len(d) for d, _ in self.tx))
        if self.request and not self.request.ended: l.append("the request %s has no end" % self.request)
        if done: l.append("enabled flags that nobody has cleared: " + " ".join(done))
        return "; ".join(l) or "nothing is going on in the unit"

    def reset_begins(self):
        """a bus reset. A DMA that is running does not stop, nobody has told it"""
        self.disconnected(); self.resetting = True
        if self.reset_early: self.tell_reset()

    def reset_ends(self, high):
        """high: the computer can do high speed. Returns whether both can"""
        self.resetting = False; self.high = high and not self.r.get(MODE, 0) & 0x10; self.flags[FLAG_A] |= 0x80202; self.flags[FLAG_D] |= 0x2080                 # unknown flags that were set on the running camera
        if not self.reset_early: self.tell_reset()
        if len(self.tuned) and self.tuned != TUNING or not self.tuned:
            self.say("the six values of the transceiver have not been written, or not these in this order (only the ROM leaves them out): %s" % (" ".join("%02X=%02X" % t for t in self.tuned) or "none"), "Fine adjustment")
        return self.high

    def tell_reset(self): self.work, self.zero = Story(), Story(); self.work.end = items("After a bus reset", "After a bus reset", CLEAN); self.zero.broken = True; self.running = None; self.raise_flag(FLAG_A, 1)

    def sleep(self): self.asleep = True; self.raise_flag(FLAG_A, 1 << 16)
    def wake(self): self.asleep = False; self.raise_flag(FLAG_A, 1 << 17)
    def hears(self, address): return address == self.address and self.attached() and not self.resetting

    def setup(self, address, d):
        """a setup packet: True = taken, None = nobody answers. It ends whatever was going on"""
        if not self.hears(address) or self.halves == 1: return None         # 1: the program is just reading the last one, the computer tries again
        q = Request(d); mine = q.kind & 0x60 == 0 and q.what != 6; self.toggle[0] = 1; self.sending = self.got = None; self.r[EP0] = self.r.get(EP0, 0) & 1; self.r[STALL] &= ~1
        self.late = bool(self.request and not self.request.ended)
        if self.late or self.zero.broken: self.zero = Story(); self.zero.broken = True
        self.used_up(DATA0); self.fill.pop(DATA0, None); self.rest.pop(DATA0, None); self.own = self.request = self.last = None
        if mine: self.own = self.last = q; self.answer = self.standard(q)
        else: self.request = q
        if not mine or self.tells_all: self.setup_data = d; self.halves = 0; self.count += 1; self.raise_flag(FLAG_A, 4)
        return True

    def get(self, address, n):
        """asks endpoint n for data: None = nobody answers, "nak", "stall" or (toggle, data). The packet stays until confirm()"""
        stall = self.r.get(STALL, 0)
        if not self.hears(address): return None
        if n == 0 and self.own: return "stall" if self.answer == "stall" else (self.toggle[0], self.answer[:64]) if self.own.to_pc() else (1, b"")
        if n == 0: return "stall" if stall & 1 else "nak" if self.sending is None or self.r[EP0] & 0x101 != 0x101 else (self.toggle[0] if self.request.to_pc() else 1, self.sending)
        if n == 3 and self.configured: return "nak"                         # the interrupt endpoint never sends anything
        if n != 1 or not self.configured: return None
        if stall & 2: return "stall"
        if not self.tx or not self.r[BULK] & 0x100: self.raise_flag(FLAG_A, 1 << 10); return "nak"
        return self.toggle[1], self.tx[0][0]

    def confirm(self, n):
        self.toggle[n] ^= 1
        if n == 0 and self.own:
            if self.own.to_pc(): self.answer = self.answer[64:]
            else: q, self.own = self.own, None; self.answer = "stall"; self.perform(q)
        elif n == 0:
            self.sending = None; self.zero.end = items("Send one packet", "Endpoint 0", SENT0); self.zero.broken = False
            if not self.request.to_pc(): self.request.ended = True
            self.raise_flag(FLAG_A, 0x10)
        elif self.tx:
            d, flag = self.tx.pop(0); self.sent += len(d)
            if flag == 0x40 and self.running == SEND: self.finished()
            if flag == 0x40: self.raise_flag(FLAG_A, 0x40)
            if flag == 0x8000 and self.move: self.finish(FLAG_A, 0x8000)
            self.next_packet()

    def put(self, address, n, toggle, d):
        """data for endpoint n: None = nobody answers, "nak", "stall" or "ack". d = None only asks whether there is room (high speed)"""
        stall = self.r.get(STALL, 0)
        if not self.hears(address): return None
        if n == 0 and self.own:
            if self.answer == "stall" or not self.own.to_pc(): return "stall"
            q, self.own = self.own, None; self.answer = "stall"; self.perform(q); return "ack"
        if n == 0:
            if stall & 1: return "stall"
            if not self.listening() or self.got is not None or not self.request: return "nak"
            if d is None: return "ack"
            q = self.request; self.got = d, bool(d) or self.empty_bit; self.r[COUNT0] = len(d); self.used_up(DATA0); self.toggle[0] ^= 1
            if q.to_pc(): q.ended = True
            else: q.total += len(d)
            self.zero.end = items("Wait for one packet", "Endpoint 0", GOT0 if d else STATUS0); self.zero.broken = False; self.raise_flag(FLAG_A, 8); return "ack"
        if n != 2 or not self.configured: return None
        if stall & 4: return "stall"
        if not self.r[BULK] & 0x200 or len(self.rx) >= self.buffers: self.raise_flag(FLAG_A, 1 << 11); return "nak"
        if d is None: return "ack"
        if toggle != self.toggle[2]: return "ack"                           # a repetition, the unit throws it away. The computer notices that data are missing
        self.toggle[2] ^= 1; self.rx.append((self.last_buffer if not self.rx else self.rx[-1][0] ^ 1, d)); self.received += len(d)
        if self.running == ONE: self.finished()
        self.raise_flag(FLAG_A, 0x80); self.next_packet(); return "ack"

    def stream(self, address, n):
        """one isochronous packet: None = no answer, b"" = there is nothing"""
        size = {1: 256, 2: 512, 3: 1024 if self.high else 512}.get(self.alts[1]); r, t = self.r, self.move
        if not self.hears(address) or n != 5 or not size: return None
        room = size - (r[VHEAD] & 255 if r.get(VMODE, 0) & 1 else 0); t = t if t and t.kind == PICTURE else None
        if self.fifo and (len(self.fifo) >= room or not t):
            d = bytes(self.fifo[:room]); del self.fifo[:room]; self.next_packet(); self.sent += len(d)
            if not self.fifo and not t: self.raise_flag(FLAG_A, 1 << 21)
            return self.header(0) + d
        if self.mark and not self.fifo and not t: self.mark = 0; return self.header(2)
        if self.empty_again and not self.fifo and not t: self.raise_flag(FLAG_A, 1 << 21)
        return b""

    def header(self, end):
        """in front of every video packet; which time stamps, and what they contain, is a guess"""
        r = self.r; v = r.get(VTIME, 0); now = self.m.cycles
        if not r.get(VMODE, 0) & 1: return b""
        d = struct.pack("<I", self.stamp & 0xFFFFFFFF) * (v & 1) + struct.pack("<IH", now // 24 & 0xFFFFFFFF, now * 1000 // CLOCK & 0x7FF) * (v >> 1 & 1)
        if r[VHEAD] != len(d) + 2: self.say("VHEAD = %d, but the header has %d bytes with these time stamps" % (r[VHEAD], len(d) + 2), "The webcam, Registers")
        return (bytes([r[VHEAD] & 255, 0x80 | self.picture | end | (v & 3) << 2]) + d)[:r[VHEAD]].ljust(r[VHEAD], b"\0")

    # ------------------------------------------------------------ time
    def next(self):
        if getattr(self.m, "computer", None) is not self.pc: return self.m.cycles
        return min([t for t in (self.move and self.move.at, self.pc and self.pc.next()) if t], default=None)

    def tick(self):
        m = self.m; pc = getattr(m, "computer", None)
        if pc is not self.pc:                                               # the cable
            if self.pc: self.pc.cable_out()
            self.pc = pc; m.usb = int(pc is not None)
        if bool(m.usb) != self.power:                                       # nothing in the unit tells the program about it
            self.power = bool(m.usb); self.since = m.cycles if m.usb else None; self.left = self.left and -CLOCK          # a cable that was out: no computer overlooks that
            if not m.usb and self.phase == "on": self.raise_flag(FLAG_A, 1 << 16)               # no sign of life any more looks like suspend (guess); everything else stays as it is
        while self.move and self.move.at and m.cycles >= self.move.at: self.moved()
        if pc: pc.tick()


USB = [UsbUnit]
