"""The other end of the USB cable for machine.py: a computer that behaves like Windows, Linux or macOS and checks everything that the camera sends against the public standards (USB 2.0, mass storage bulk only,
SCSI, UVC 1.0). It knows nothing about the chip, only packets go to and fro; parts_usb.py is the model of the chip.

    m = Machine(image, blocks=(UsbUnit,))
    pc = m.computer = Computer(m, high_speed=True, system="windows")            # the cable goes in; m.computer = None pulls it out
    pc.wait_ready(3000)                                                         # until the camera has its address and its configuration
    pc.device, pc.config, pc.strings
    drive = pc.drive(); drive.start_like_windows(); drive.read(0, 8)
    cam = pc.webcam(); cam.start(1280, 720); jpeg = cam.picture(500); cam.stop()

    pc.hasty = True                                                             # as fast as the bus can: the data of a command come right behind it, while the camera still thinks about it
    drive.begin(cdb, data=d, after=5000); pc.reset()                            # the computer gives up in the middle; also drive.recover(), pc.unplug(), m.computer = Computer(m)

Every call lets the camera run (m.run) until the answer is there. What can go wrong:
    Stall       the camera has refused a request or an endpoint. That may be right
    Refused     the drive reports an error, .sense = (key, code, qualifier). That may be right
    Silence     no answer in time, the text says what was going on
    Mistake     the camera does something that the standards forbid, the text says what
The computer starts to talk by itself as soon as the camera connects, like a real one. What it finds wrong meanwhile is raised by the next call."""
import struct
from types import SimpleNamespace as Thing

CLOCK = 144_000_000                                                             # cycles of the model per second
US = CLOCK // 1_000_000
DEVICE, CONFIGURATION, STRING, INTERFACE, ENDPOINT, QUALIFIER, OTHER_SPEED, ASSOCIATION = 1, 2, 3, 4, 5, 6, 7, 11
CONTROL, ISOCHRONOUS, BULK, INTERRUPT = range(4)
TYPES = "control", "isochronous", "bulk", "interrupt"
SYSTEMS = "windows", "linux", "macos"


class Stall(Exception): data = b""                                              # data: what came before the stall
class Silence(Exception): pass
class Mistake(Exception): pass


class Refused(Exception):
    def __init__(self, what, sense): super().__init__("%s: the drive reports error %d, %02X, %02X" % (what, *sense)); self.sense = sense


def need(ok, what, *a):
    if not ok: raise Mistake(what % a if a else what)


class Pipe:
    """one endpoint as the computer sees it"""
    def __init__(self, address, size, kind=CONTROL): self.address, self.size, self.kind, self.toggle = address, size, kind, 0; self.number = address & 15


class Job:
    """something that the computer does step by step: a generator that yields how many microseconds it waits. Negative: after a NAK, so it may go on earlier if the camera is ready"""
    def __init__(self, steps, now): self.steps, self.at = steps, now; self.over = self.idle = False; self.result = self.error = None

    def step(self, now):
        try: us = next(self.steps)
        except StopIteration as e: self.over, self.result = True, e.value; return
        except (Stall, Silence, Mistake, Refused) as e: self.over, self.error = True, e; return
        self.idle = us < 0; self.at = max(self.at + abs(us) * US, now - 100 * US)

    def end(self, error):
        if not self.over: self.steps.close(); self.over, self.error = True, error


class Computer:
    def __init__(self, m, high_speed=True, system="windows"):
        assert system in SYSTEMS, system
        self.m, self.high_speed, self.system = m, high_speed, system; self.port = next((p for p in m.parts.values() if hasattr(p, "reset_begins")), None)
        assert self.port, "this machine has no USB unit: Machine(image, blocks=(UsbUnit,))"
        self.hasty = False                                                      # True: everything as fast as the bus can, so the data of a command come right behind it, into the second buffer of the camera
        self.on = self.ready = self.asleep = False; self.jobs = []; self.error = None; self.fast = False; self.address = 0; self.last_address = 4; self.pipes = {}; self.doing = "nothing yet"
        self.waits_for = "end"; self.starting = None
        self.device = self.config = self.other_config = self.qualifier = self.video = None; self.strings = {}; self.log = []; self.packets = 0     # log: (ms, request, answer) of every control transfer

    # ------------------------------------------------------------ time; called by the USB unit
    def next(self): return min([j.at for j in self.jobs], default=self.m.cycles if self.port.attached() != self.on else None)

    def tick(self):
        now = self.m.cycles; on = self.port.attached()
        if on != self.on:
            self.on = on; self.lost("the camera has disconnected") if not on else None
            if on: self.error = None; self.starting = Job(self._start(), now); self.jobs.append(self.starting)
        for j in list(self.jobs):
            while not j.over and now >= j.at: j.step(now)
            if j.over and j in self.jobs: self.jobs.remove(j)
            if j is self.starting and j.over: self.starting = None; self.error = j.error

    def hurry(self):
        """called by the USB unit: from now on it may answer something else than NAK. A real computer asks all the time and notices that at once"""
        for j in self.jobs:
            if j.idle: j.at = min(j.at, self.m.cycles + US)

    def cable_out(self): self.lost("the cable has been pulled out"); self.on = False

    def lost(self, why):
        for j in self.jobs: j.end(Silence("%s during: %s" % (why, self.doing)))
        self.jobs = []; self.ready = self.asleep = False; self.address = 0; self.pipes = {}; self.starting = None

    def do(self, steps, ms):
        """runs the camera until this is finished"""
        if self.error: raise self.error
        if self.m.computer is not self: raise Silence("the cable is not plugged in")
        if self.asleep: raise Silence("the bus is asleep, first resume()")
        j = Job(steps, self.m.cycles); self.jobs.append(j); self.m.run(ms, until=lambda: j.over)
        if not j.over:
            if j in self.jobs: self.jobs.remove(j)
            j.steps.close(); raise Silence("%s: no end after %d ms%s" % (self.doing, ms, ", the camera is not running any more: %s" % self.m.over if self.m.over else ""))
        if j.error: raise j.error
        return j.result

    # ------------------------------------------------------------ packets on the bus
    def _time(self, n): return (n + 55) / 60 if self.fast else (n + 13) / 1.5     # microseconds for a packet with everything around it (USB 2.0, tables 5-9 and 5-10)
    def _pause(self): return 2 if self.hasty else 125 if self.fast else 1000    # until the program behind the driver has noticed the end of a transfer

    def _again(self, p, since, limit):
        """after a NAK: asks again soon, then less and less often. hurry() makes up for it"""
        waited = (self.m.cycles - since) / US
        if waited > limit * 1000: raise Silence("%s: endpoint %02X has said NAK for %d ms (%s)" % (self.doing, p.address, limit, self.port.state()))
        return -max(self._time(0), min(waited, 50 if waited < 5000 else 250 if waited < 50_000 else 2000))

    def _in(self, p, limit):
        """one packet from the camera"""
        since, nobody = self.m.cycles, 0
        while True:
            r = self.port.get(self.address, p.number); self.packets += 1
            if r == "stall": yield self._time(0); raise Stall("%s: endpoint %02X answers with a stall" % (self.doing, p.address))
            if r == "nak": yield self._again(p, since, limit); continue
            if r is None:
                nobody += 1; yield self._time(0) + 5
                if nobody == 3: raise Silence("%s: endpoint %02X at address %d does not answer at all, not even with NAK" % (self.doing, p.address, self.address))
                continue
            toggle, d = r; yield self._time(len(d)); self.port.confirm(p.number)
            need(len(d) <= p.size, "%s: a packet of %d bytes from endpoint %02X, its descriptor says %d at most", self.doing, len(d), p.address, p.size)
            need(toggle == p.toggle, "%s: endpoint %02X sends DATA%d, but DATA%d should come: one side has started again, the other has not", self.doing, p.address, toggle, p.toggle); p.toggle ^= 1; return d

    def _out(self, p, d, limit):
        """one packet to the camera"""
        since, nobody = self.m.cycles, 0; asks = self.fast and p.kind == BULK
        while True:
            if asks: yield self._time(0); r = self.port.put(self.address, p.number, p.toggle, None)                    # PING: is there room?
            if not asks or r == "ack": yield self._time(len(d)); r = self.port.put(self.address, p.number, p.toggle, d); self.packets += 1
            if r == "ack": p.toggle ^= 1; return
            if r == "stall": raise Stall("%s: endpoint %02X answers with a stall" % (self.doing, p.address))
            if r == "nak": yield self._again(p, since, limit); continue
            nobody += 1; yield 5
            if nobody == 3: raise Silence("%s: endpoint %02X at address %d does not answer at all, not even with NAK" % (self.doing, p.address, self.address))

    def _receive(self, p, n, limit):
        """a transfer of up to n bytes; a short packet ends it"""
        got = b""
        while len(got) < n:
            try: d = yield from self._in(p, limit)
            except Stall as e: e.data = got; raise
            got += d; need(len(got) <= n, "%s: %d bytes have come, only %d were wanted", self.doing, len(got), n)
            if len(d) < p.size: break
        return got

    def _send(self, p, d, limit):
        for i in range(0, max(len(d), 1), p.size): yield from self._out(p, d[i:i + p.size], limit)

    def _control(self, kind, what, value, index, data, limit=5000):
        """a whole control transfer. data: the bytes to send, or how many are wanted"""
        n = data if isinstance(data, int) else len(data); setup = struct.pack("<BBHHH", kind, what, value, index, n); self.doing = name(kind, what, value, index, n)
        entry = [self.m.ms, self.doing, None]; self.log.append(entry)
        yield self._pause()
        for i in range(20):
            yield self._time(8)
            if self.port.setup(self.address, setup): break
            yield 20
        else: raise Silence("%s: nobody at address %d takes the setup packet" % (self.doing, self.address))
        p = Pipe(0, 64); p.toggle = 1; got = b""; self.waits_for = "data"
        try:
            if kind & 0x80 and n:
                while len(got) < n:
                    try: d = yield from self._in(p, min(limit, 1000) if got else limit)
                    except Silence:
                        if got:
                            raise Mistake("%s: %d bytes have come, then nothing for 1 s. An answer that is shorter than wanted and a multiple of 64 needs an empty packet at the end" % (self.doing, len(got))) from None
                        raise
                    got += d; need(len(got) <= n, "%s: the camera sends %d bytes, only %d are wanted", self.doing, len(got), n)
                    if len(d) < 64: break
                p.toggle = 1; self.waits_for = "status"; yield from self._out(p, b"", limit)
            else:
                for i in range(0, n, 64): yield from self._out(p, data[i:i + 64], limit)
                p.toggle = 1; self.waits_for = "status"; d = yield from self._in(p, limit); need(not d, "%s: the status has to be an empty packet, it has %d bytes", self.doing, len(d))
        except Stall: entry[2] = "stall"; raise
        entry[2] = got; self.waits_for = "end"; return got

    # ------------------------------------------------------------ calls for tests
    def wait_ready(self, ms=3000):
        """until the system knows the camera: address, descriptors, configuration"""
        if self.m.computer is not self: raise Silence("the cable is not plugged in")
        if self.on and not self.ready and not self.starting and not self.error: self.starting = Job(self._start(again=True), self.m.cycles); self.jobs.append(self.starting)
        self.m.run(ms, until=lambda: self.ready or self.error)
        if self.error: raise self.error
        if self.ready: return self
        why = "last request: %s, the computer waits for the %s" % (self.doing, self.waits_for) if self.on else "nobody has connected to the bus (%s)" % self.port.state()
        raise Silence("the camera is not ready after %d ms: %s" % (ms, "it is not running any more, %s" % self.m.over if self.m.over else why))

    def control(self, kind, what, value, index, data=0, ms=5000): return self.do(self._control(kind, what, value, index, data, ms), ms + 100)

    def _pipe(self, inward, address):
        need(self.ready, "the camera is not ready, first wait_ready()"); l = [p for a, p in self.pipes.items() if (a == address if address is not None else p.kind == BULK and bool(a & 0x80) == inward)]
        need(l, "the configuration has no such endpoint"); return l[0]

    def bulk_in(self, n, ms=1000, endpoint=None): p = self._pipe(True, endpoint); self.doing = "reading %d bytes from endpoint %02X" % (n, p.address); return self.do(self._receive(p, n, ms), ms + 100)
    def bulk_out(self, d, ms=1000, endpoint=None): p = self._pipe(False, endpoint); self.doing = "writing %d bytes to endpoint %02X" % (len(d), p.address); self.do(self._send(p, bytes(d), ms), ms + 100 + len(d) // 500)

    def _clear_stall(self, address):
        yield from self._control(2, 1, 0, address, 0)
        if address in self.pipes: self.pipes[address].toggle = 0

    def clear_stall(self, endpoint): self.do(self._clear_stall(endpoint), 5000)

    def reset(self):
        """only resets the bus, like a system after an error; wait_ready() gives the camera its address again"""
        self.error = None; self.lost("the bus has been reset"); self.doing = "bus reset"; self.do(self._reset(), 1000)

    def _reset(self):
        self.ready = False; self.pipes = {}; self.port.reset_begins(); yield {"windows": 20_000, "linux": 50_000, "macos": 10_000}[self.system]; self.fast = self.port.reset_ends(self.high_speed)
        self.address = 0; yield 10_000

    def _wait(self, us): yield us
    def suspend(self): self.do(self._wait(3000), 100); self.asleep = True; self.port.sleep(); self.m.run(5)
    def resume(self): self.asleep = False; self.do(self._wait(20_000), 100); self.port.wake(); self.do(self._wait(10_000), 100)
    def unplug(self): self.m.computer = None; self.m.run(1)
    def plug(self): self.m.computer = self

    def drive(self): return Drive(self)
    def webcam(self): return Webcam(self)

    # ------------------------------------------------------------ what the systems do when a device appears
    def _descriptor(self, kind, number, n, language=0): return (yield from self._control(0x80, 6, kind << 8 | number, language, n))

    def _start(self, again=False):
        """again = the bus has been reset, the descriptors are known"""
        system = self.system
        if not again:
            self.doing = "waiting until the plug sits firmly"; yield 100_000
            yield from self._reset()
            if system != "macos":                                               # the first look, with an address that everybody has, and then once more from the beginning
                d = yield from self._descriptor(DEVICE, 0, 64); need(len(d) == 18, "the first request wants 64 bytes of the device descriptor, 18 should come, not %d", len(d)); yield from self._reset()
            else: d = yield from self._descriptor(DEVICE, 0, 8); need(len(d) == 8, "8 bytes of the device descriptor are wanted, %d came", len(d))
            need(d[:2] == b"\x12\x01" and d[7] == 64, "the first bytes of the device descriptor are %s", d[:8].hex(" "))
        self.last_address = self.last_address % 126 + 1; yield from self._control(0, 5, self.last_address, 0, 0); self.address = self.last_address; yield 10_000 if system == "linux" else 2_000
        d = yield from self._descriptor(DEVICE, 0, 18); device = device_descriptor(d, self.fast)
        if again:
            need(d == self.device.raw, "after a bus reset the device descriptor is a different one"); c = yield from self._descriptor(CONFIGURATION, 0, len(self.config.raw))
            need(c == self.config.raw, "after a bus reset the configuration is a different one"); yield from self._configure(); return
        self.device = device; self.strings = {}; self.qualifier = self.other_config = self.config = self.video = None
        if system == "linux" and not self.fast and self.high_speed: yield from self._other_speed()                      # why is it so slow?
        if system == "macos": yield from self._all_strings()
        c = yield from self._descriptor(CONFIGURATION, 0, 9); need(len(c) == 9, "9 bytes of the configuration are wanted, %d came", len(c)); total = c[2] | c[3] << 8
        d = yield from self._descriptor(CONFIGURATION, 0, 255 if system == "windows" else total)
        need(len(d) == min(total, 255) if system == "windows" else len(d) == total, "the configuration says that it has %d bytes, %d came", total, len(d))
        if len(d) < total: d = yield from self._descriptor(CONFIGURATION, 0, total)
        need(d[:9] == c, "the configuration begins differently when all of it is read"); self.config = Configuration(d, self.fast)
        need(len(d) == total, "the configuration says that it has %d bytes, %d came", total, len(d))
        if system == "windows":
            yield from self._unknown_string(0xEE)                               # an extension of Windows; whoever does not know it has to stall
            yield from self._other_speed()
        elif system == "linux" and device.usb >= 0x201: yield from self._descriptor(15, 0, 5)
        yield from self._all_strings()
        self.config.check(self.device, self.strings, self.fast)
        if any(i.kind[:2] == (14, 1) for i in self.config.all):
            self.video = Video(self.config, self.strings)
            for what, n in self.video.texts: yield from self._text(what, n)
        yield from self._configure()

    def _configure(self):
        c = self.config; yield from self._control(0, 9, c.value, 0, 0); yield self._pause() * 4
        self.pipes = {e.address: Pipe(e.address, e.size, e.kind) for i in c.all if not i.setting for e in i.endpoints}; self.ready = True

    def _all_strings(self):
        """the languages and every string that a descriptor mentions"""
        d = self.device; first = yield from self._string(0); need(len(first) >= 4 and not len(first) & 1, "string 0 has to list the languages, it is %s", first.hex(" "))
        languages = struct.unpack("<%dH" % (len(first) // 2 - 1), first[2:])
        need(0x409 in languages, "string 0 does not offer English (0409), only %s", " ".join("%04X" % l for l in languages)); self.strings[0] = languages
        for what, n in ("product", d.product), ("manufacturer", d.manufacturer), ("serial number", d.serial): yield from self._text(what, n)
        for i in (self.config.all if self.config else []):
            for e in [i.text] + ([i.association.text] if i.association else []): yield from self._text("interface %d" % i.number, e)
        if self.config: yield from self._text("configuration", self.config.text)

    def _text(self, what, n):
        if not n or n in self.strings: return
        try: d = yield from self._string(n, 0x409)
        except Stall: raise Mistake("string %d (%s) is mentioned in a descriptor, but the camera refuses it" % (n, what)) from None
        try: text = d[2:].decode("utf-16-le")
        except UnicodeError: raise Mistake("string %d (%s) is no UTF-16: %s" % (n, what, d.hex(" "))) from None
        need(text and "\0" not in text and text == text.strip() and text.isprintable(), "string %d (%s) is empty or contains something strange: %r", n, what, text); self.strings[n] = text

    def _string(self, n, language=0):
        if self.system == "macos":                                              # first the length, then exactly so much
            d = yield from self._descriptor(STRING, n, 2, language); need(len(d) == 2 and d[1] == STRING and d[0] >= 2, "2 bytes of string %d are wanted, %s came", n, d.hex(" ")); wanted = d[0]
        else: wanted = 255
        d = yield from self._descriptor(STRING, n, wanted, language)
        need(len(d) >= 2 and d[1] == STRING and d[0] == len(d) and not d[0] & 1, "string %d is damaged (length, type or an odd number of bytes): %s", n, d.hex(" ")); return d

    def _unknown_string(self, n):
        try: d = yield from self._descriptor(STRING, n, 18)
        except Stall: return
        need(d[:2] == b"\x12\x03" and d[2:16] == "MSFT100".encode("utf-16-le"), "string %02X does not exist, so it has to be refused with a stall. The camera sends %s", n, d.hex(" "))

    def _other_speed(self):
        """device qualifier and the configuration for the other speed: what the camera would be if it ran at the other one"""
        try: d = yield from self._descriptor(QUALIFIER, 0, 10)
        except Stall:
            need(not self.fast, "a device that runs at high speed has to answer the request for the device qualifier (USB 2.0, 9.6.2)"); return
        need(len(d) == 10 and d[:2] == b"\x0A\x06", "the device qualifier has to be 10 bytes of type 6, it is %s", d.hex(" "))
        need(self.fast or not self.high_speed, "the camera runs at full speed although this computer can do high speed, so it cannot do more. Then it has to refuse the device qualifier (USB 2.0, 9.6.2)")
        need(d[2:4] == self.device.raw[2:4] and d[4:7] == bytes(self.device.kind) and d[7] == 64 and d[8] == self.device.configurations and not d[9], "the device qualifier does not fit to the device descriptor: %s", d.hex(" "))
        self.qualifier = d
        try: c = yield from self._descriptor(OTHER_SPEED, 0, 9); d = yield from self._descriptor(OTHER_SPEED, 0, c[2] | c[3] << 8)
        except Stall: raise Mistake("there is a device qualifier, but the configuration for the other speed (type 7) is refused") from None
        o = Configuration(d, not self.fast, OTHER_SPEED); o.check(self.device, None, not self.fast); self.other_config = o


# ---------------------------------------------------------------- descriptors

REQUESTS = {0: "GET_STATUS", 1: "CLEAR_FEATURE", 3: "SET_FEATURE", 5: "SET_ADDRESS", 6: "GET_DESCRIPTOR", 7: "SET_DESCRIPTOR", 8: "GET_CONFIGURATION", 9: "SET_CONFIGURATION", 10: "GET_INTERFACE", 11: "SET_INTERFACE", 12: "SYNCH_FRAME"}
KINDS = {1: "device", 2: "configuration", 3: "string", 6: "device qualifier", 7: "other speed configuration", 15: "BOS"}


def name(kind, what, value, index, n):
    """a control request in words"""
    if kind >> 5 & 3: return "%s request %02X (type %02X, value %04X, index %04X, %d bytes)" % (("", "class", "vendor", "reserved")[kind >> 5 & 3], what, kind, value, index, n)
    if what == 6: return "GET_DESCRIPTOR %s%s, %d bytes" % (KINDS.get(value >> 8, "type %d" % (value >> 8)), " %d" % (value & 255) if value >> 8 == 3 else "", n)
    return "%s value %X index %X" % (REQUESTS.get(what, "standard request %d" % what), value, index)


def device_descriptor(d, fast):
    need(len(d) == 18 and d[:2] == b"\x12\x01", "the device descriptor has to be 18 bytes of type 1, it is %s", d.hex(" "))
    _, _, usb, a, b, c, packet, vendor, product, version, i1, i2, i3, n = struct.unpack("<BBHBBBBHHHBBBB", d)
    need(usb == 0x200 or usb == 0x110 and not fast, "bcdUSB is %04X, it has to be 0200%s", usb, ": from 0201 on a computer asks for one more descriptor (BOS)" if usb > 0x200 else "")
    need(packet == 64, "endpoint 0 has %d bytes, on this chip it is 64", packet)
    need(vendor, "vendor number 0")
    need((vendor, product) not in ((0x1B3F, 0x8301), (0x1B3F, 0x8006)), "%04X:%04X are the numbers of the %s, programs on the computer would mix them up", vendor, product, "original firmware" if product == 0x8301 else "boot ROM")
    need(n == 1, "%d configurations, the chip only knows one", n); need(all((v >> k & 15) < 10 for v in (usb, version) for k in (0, 4, 8, 12)), "a version number with digits above 9: %04X", version)
    return Thing(raw=d, usb=usb, kind=(a, b, c), vendor=vendor, product_number=product, version=version, manufacturer=i1, product=i2, serial=i3, configurations=n)


def split(d, what):
    """a row of descriptors, one after the other"""
    out, i = [], 0
    while i < len(d):
        n = d[i]; need(n >= 2 and i + n <= len(d), "%s: the descriptor at byte %d says that it has %d bytes, %d are left", what, i, n, len(d) - i); out.append(d[i:i + n]); i += n
    return out


class Configuration:
    def __init__(self, d, fast, kind=CONFIGURATION):
        self.raw = d; what = self.what = "configuration" if kind == CONFIGURATION else "configuration for the other speed"
        need(len(d) >= 9 and d[0] == 9 and d[1] == kind, "%s: has to begin with 9 bytes of type %d, it is %s", what, kind, d[:9].hex(" "))
        total, count, self.value, self.text, bits, power = struct.unpack("<HBBBBB", d[2:9]); parts = split(d, what); need(total == len(d), "%s: wTotalLength is %d, but there are %d bytes", what, total, len(d))
        need(self.value, "%s: bConfigurationValue is 0, that means 'not configured'", what)
        need(bits & 0x9F == 0x80, "%s: bmAttributes is %02X, bit 7 has to be 1 and bits 4:0 have to be 0", what, bits); need(power <= 250, "%s: %d mA, 500 is the limit", what, power * 2)
        need(not bits & 0x20, "%s: promises remote wake-up, nobody knows how this chip could do that", what); self.own_power, self.milliamps = bool(bits & 0x40), power * 2
        self.all, self.endpoints = [], []; now = group = None; self.count = count; groups = []
        for p in parts[1:]:
            t = p[1]
            if t == ASSOCIATION:
                need(len(p) == 8 and p[3], "%s: a damaged interface association: %s", what, p.hex(" ")); group = Thing(first=p[2], count=p[3], kind=tuple(p[4:7]), text=p[7]); groups.append(group); now = None
            elif t == INTERFACE:
                need(len(p) == 9, "%s: an interface descriptor with %d bytes", what, len(p))
                now = Thing(number=p[2], setting=p[3], wanted=p[4], kind=tuple(p[5:8]), text=p[8], endpoints=[], extra=[], association=group if group and group.first <= p[2] < group.first + group.count else None)
                self.all.append(now)
            elif t == ENDPOINT:
                need(now, "%s: an endpoint before the first interface", what); need(len(p) == 7, "%s: an endpoint descriptor with %d bytes", what, len(p))
                e = Thing(address=p[2], attributes=p[3], kind=p[3] & 3, size=p[4] | p[5] << 8, interval=p[6], extra=[]); now.endpoints.append(e); self.endpoints.append(e)
            elif t in (0x24, 0x25):
                need(now, "%s: a class descriptor before the first interface", what); need(t == 0x24 or now.endpoints, "%s: an endpoint descriptor of a class without an endpoint", what)
                (now.extra if t == 0x24 else now.endpoints[-1].extra).append(p)
            else: raise Mistake("%s: a descriptor of type %02X does not belong here" % (what, t))
        need([g.first for g in groups] == sorted({g.first for g in groups}), "%s: the interface associations overlap", what); self.groups = groups; self.fast = fast

    def interface(self, number, setting=0): return next((i for i in self.all if (i.number, i.setting) == (number, setting)), None)

    def check(self, device, strings, fast):
        what = self.what; numbers = sorted({i.number for i in self.all}); need(numbers == list(range(self.count)), "%s: bNumInterfaces is %d, but there are the interfaces %s", what, self.count, numbers); before = (-1, 0)
        for i in self.all:
            here = "%s, interface %d setting %d" % (what, i.number, i.setting)
            need((i.number, i.setting) in ((before[0], before[1] + 1), (before[0] + 1, 0)), "%s: comes after interface %d setting %d", here, *before); before = i.number, i.setting
            need(i.wanted == len(i.endpoints), "%s: bNumEndpoints is %d, but there are %d", here, i.wanted, len(i.endpoints)); need(i.kind[0], "%s: class 0", here)
            need(i.kind == self.interface(i.number).kind, "%s: another class than setting 0", here); seen = set()
            for e in i.endpoints:
                at = "%s, endpoint %02X" % (here, e.address); need(e.address & 15 and not e.address & 0x70, "%s: no possible address", at); need(e.address not in seen, "%s: exists twice", at); seen.add(e.address)
                need(all(e.address != x.address for o in self.all if o.number != i.number for x in o.endpoints), "%s: another interface has the same one", at)
                size, more = e.size & 0x7FF, e.size >> 11; need(e.kind, "%s: a control endpoint", at)
                if e.kind == BULK:
                    need(e.attributes == 2, "%s: bmAttributes %02X", at, e.attributes)
                    need(size == (512 if fast else 64) and not more, "%s: a bulk endpoint has to have packets of %d bytes at %s speed, not %d", at, *((512, "high") if fast else (64, "full")), e.size)
                if e.kind == INTERRUPT:
                    need(e.attributes == 3 and 0 < size <= (1024 if fast else 64) and (fast or not more) and more < 3, "%s: %d bytes are not possible for an interrupt endpoint", at, e.size)
                    need(1 <= e.interval <= (16 if fast else 255), "%s: bInterval is %d", at, e.interval)
                if e.kind == ISOCHRONOUS:
                    need(not e.attributes & 0xC0 and e.attributes >> 4 < 3, "%s: bmAttributes %02X", at, e.attributes)
                    need(size <= (1024 if fast else 1023) and (fast or not more) and more < 3, "%s: %d bytes are not possible for an isochronous endpoint at %s speed", at, e.size, "high" if fast else "full")
                    need(1 <= e.interval <= 16, "%s: bInterval is %d", at, e.interval); need(i.setting or not size, "%s: setting 0 must not take any bandwidth (USB 2.0, 5.6.3)", at)
            if strings is not None and i.kind == (8, 6, 0x50): self.check_drive(device, strings, i, here)
        for g in self.groups:
            need(all(self.interface(n) for n in range(g.first, g.first + g.count)), "%s: an interface association names interfaces that do not exist", what)
            need(device.kind == (0xEF, 2, 1), "%s: with an interface association the class of the device has to be EF 02 01, it is %02X %02X %02X", what, *device.kind)

    def check_drive(self, device, strings, i, here):
        need(sorted((e.kind, e.address >> 7) for e in i.endpoints) == [(BULK, 0), (BULK, 1)], "%s: a drive has one bulk endpoint in each direction and nothing else", here)
        need(device.kind == (0, 0, 0) or self.groups, "%s: the class of a drive stands in the interface, the device says %02X %02X %02X", here, *device.kind)
        s = strings.get(device.serial, ""); need(len(s) >= 12 and all(c in "0123456789ABCDEF" for c in s), "a drive needs a serial number of at least 12 characters 0-9 and A-F (bulk only 1.0, 4.1.1), it is %r", s)


# ---------------------------------------------------------------- drive: bulk only transport 1.0 and SCSI

KNOWN = {0x00: "TEST UNIT READY", 0x03: "REQUEST SENSE", 0x12: "INQUIRY", 0x1A: "MODE SENSE(6)", 0x1B: "START STOP UNIT", 0x1E: "PREVENT ALLOW MEDIUM REMOVAL", 0x23: "READ FORMAT CAPACITIES",
         0x25: "READ CAPACITY(10)", 0x28: "READ(10)", 0x2A: "WRITE(10)", 0x2F: "VERIFY(10)", 0x35: "SYNCHRONIZE CACHE(10)", 0x55: "MODE SELECT(10)", 0x5A: "MODE SENSE(10)", 0x9E: "READ CAPACITY(16)", 0xA0: "REPORT LUNS"}


class Drive:
    """commands for a drive. Every one is checked: tag, signatures, residue, status, and what the standard says about the thirteen cases of too many or too few data (6.7)"""
    def __init__(self, pc):
        need(pc.ready, "the camera is not ready, first wait_ready()"); i = next((i for i in pc.config.all if i.kind == (8, 6, 0x50)), None)
        need(i, "this device is no drive: no interface with the class 08 06 50"); self.pc, self.interface = pc, i.number
        # limit: ms without any progress; real systems wait 10 to 30 s
        self.inside, self.outside = (next(e.address for e in i.endpoints if e.address >> 7 == k) for k in (1, 0)); self.tag = 0x1000; self.lun = 0; self.limit = 3000; self.blocks = None
        self.recoveries = 0; self.log = []

    inward, outward = property(lambda self: self.pc.pipes[self.inside]), property(lambda self: self.pc.pipes[self.outside])            # after a bus reset they are new ones

    # ------------------------------------------------------------ transport
    def _data(self, n, to_pc, data):
        """the data phase: (what came or how many bytes went out, was there a stall)"""
        pc = self.pc
        if to_pc:
            try: return (yield from pc._receive(self.inward, n, self.limit)), False
            except Stall as e: yield from pc._clear_stall(self.inward.address); return e.data, True
        went = 0
        try:
            for i in range(0, n, self.outward.size): yield from pc._out(self.outward, data[i:i + self.outward.size], self.limit); went = min(n, i + self.outward.size)
        except Stall: yield from pc._clear_stall(self.outward.address); return went, True
        return went, False

    def _command(self, cdb, length=0, data=None, wants=None):
        pc, cdb = self.pc, bytes(cdb); self.tag += 1; to_pc = data is None and length > 0; n = length if data is None else len(data)
        what = "%s (%s)" % (KNOWN.get(cdb[0], "command %02X" % cdb[0]), cdb.hex(" ")); pc.doing = what; entry = [pc.m.ms, what, None]; self.log.append(entry); yield pc._pause()
        try: yield from pc._send(self.outward, struct.pack("<IIIBBB", 0x43425355, self.tag, n, 0x80 * to_pc, self.lun, len(cdb)) + cdb.ljust(16, b"\0"), self.limit)
        except Stall: raise Mistake("%s: the drive stalls a correct command block. Perhaps it has taken a data packet from before a stall for a command" % what) from None
        moved, stalled = b"" if to_pc else 0, False
        if n: yield pc._pause() / 4; pc.doing = "data of " + what; moved, stalled = yield from self._data(n, to_pc, data)
        if to_pc:
            need(moved[-13:][:8] != struct.pack("<II", 0x53425355, self.tag), "%s: the status comes while the computer still waits for data: %d of %d bytes were there. "
                 "Fewer data than announced have to end with a stall or a short packet (6.7.2)", what, len(moved) - 13, n)
        yield pc._pause() / 4; pc.doing = "status of " + what
        try: s = yield from pc._receive(self.inward, 13, self.limit)
        except Stall:
            yield from pc._clear_stall(self.inward.address)                     # allowed once, 5.3.3
            try: s = yield from pc._receive(self.inward, 13, self.limit)
            except Stall: raise Mistake("%s: the status is stalled twice" % what) from None
        need(len(s) == 13, "%s: the status has to have 13 bytes, %d came: %s", what, len(s), s[:16].hex(" ")); sign, tag, rest, status = struct.unpack("<IIIB", s)
        need(sign == 0x53425355, "%s: the status begins with %08X instead of 53425355 ('USBS')", what, sign)
        need(tag == self.tag, "%s: the status has the tag %X, the command had %X", what, tag, self.tag); need(status < 3, "%s: status %d does not exist", what, status); entry[2] = status, rest
        count = len(moved) if to_pc else moved
        if status < 2: self.check(what, n, to_pc, count, stalled, rest, status, wants or self.intends(cdb, n))
        else: self.check(what, n, to_pc, count, stalled, None, 2, wants or self.intends(cdb, n)); yield from self._recover()
        return status, moved[:max(0, n - rest)] if to_pc and status < 2 else moved if to_pc else b"", rest

    def intends(self, cdb, n):
        """what the drive wants to move for this command: (direction, bytes), bytes = None: any number up to the length in the command; None: not known"""
        c = cdb[0]; size = lambda a, b: int.from_bytes(cdb[a:b], "big")
        if c in (0x28, 0x2A): return ("in" if c == 0x28 else "out", size(7, 9) * 512) if size(7, 9) else ("none", 0)
        return ("in", None) if c in (0x03, 0x12, 0x1A, 0x23, 0x25, 0x5A) else ("none", 0) if c in (0x00, 0x1B, 0x1E, 0x35) or c == 0x2F and not cdb[1] & 2 else None

    def check(self, what, n, to_pc, moved, stalled, rest, status, wants):
        """6.7: the thirteen cases. n = what the computer expects, wants = what the drive wants to do"""
        if rest is not None:
            need(rest <= n, "%s: the residue %d is larger than the %d bytes that were announced", what, rest, n); need(rest >= n - moved, "%s: %d of %d bytes were moved, but the residue is %d", what, moved, n, rest)
        if wants is None: return
        way, amount = wants; wrong = status == 0 or status == 1 and rest != n                      # what does not fit has to be a phase error (2), or a command that is refused before anything is moved (1)
        if n == 0 and way == "none" or way == "none" and status == 1: return                 # 1; an error may end everything early
        if n == 0:
            need(amount is None or not wrong, "%s: the computer announces no data, but the command moves %d bytes. That is a phase error, status 2, not %d (6.7.1, cases 2 and 3)", what, amount or 0, status)
            return
        if way != "none" and way != ("in" if to_pc else "out"):
            need(not wrong, "%s: the computer announces data in the other direction. That is a phase error, status 2, not %d (6.7, cases 8 and 10)", what, status); return
        if amount is not None and amount > n: need(not wrong, "%s: the command moves %d bytes, only %d are announced. That is a phase error, status 2, not %d (6.7, cases 7 and 13)", what, amount, n, status); return
        if status == 0 and amount is not None: need(n - rest == amount, "%s: %d bytes are announced, the drive has moved %d, so the residue has to be %d, not %d (6.7)", what, n, amount, n - amount, rest)

    def _recover(self):
        """reset recovery, 5.3.4: the class request, then both endpoints"""
        self.recoveries += 1; pc = self.pc; yield from pc._control(0x21, 0xFF, 0, self.interface, 0)
        for p in self.inward, self.outward: yield from pc._clear_stall(p.address)

    def do(self, steps, ms=None): need(self.pc.ready or self.pc.error or self.pc.m.computer is not self.pc, "the camera is not ready, first wait_ready()"); return self.pc.do(steps, ms or self.limit * 3 + 1000)
    def command(self, cdb, length=0, data=None, wants=None):
        """(status, data, residue): 0 fine, 1 failed (then ask sense()), 2 phase error, the reset recovery is already done.
        wants: what the drive would do, ("in" / "out" / "none", bytes); needed for commands that intends() does not know"""
        return self.do(self._command(cdb, length, data, wants))
    def recover(self): self.do(self._recover())
    def begin(self, cdb, length=0, data=None, after=0):
        """only the first part of a command: `after` bytes of its data are moved, then the computer does nothing more. The test goes on with recover(), pc.reset() or pc.unplug()"""
        def steps():
            n = length if data is None else len(data); self.tag += 1; self.pc.doing = "the first part of %s" % KNOWN.get(cdb[0], "command %02X" % cdb[0]); yield self.pc._pause()
            yield from self.pc._send(self.outward, struct.pack("<IIIBBB", 0x43425355, self.tag, n, 0x80 * (data is None), self.lun, len(cdb)) + bytes(cdb).ljust(16, b"\0"), self.limit)
            for i in range(0, after, self.inward.size):
                if data is None: yield from self.pc._in(self.inward, self.limit)
                else: yield from self.pc._out(self.outward, data[i:i + self.outward.size], self.limit)
            yield 1000
        self.do(steps())
    def drives(self): d = self.pc.control(0xA1, 0xFE, 0, self.interface, 1); need(len(d) == 1 and d[0] < 16, "the highest drive number has to be one byte from 0 to 15, it is %s", d.hex(" ")); return d[0] + 1

    def wrong(self, block, silent=100):
        """sends something that is no command. The drive has to stall the way to the computer, and the other way it has to stall or swallow, until the reset recovery comes (6.6.1)"""
        pc = self.pc; pc.doing = "a wrong command block of %d bytes" % len(block)
        def steps():
            try: yield from pc._send(self.outward, block, silent)
            except Stall: pass
            yield 1000 * 5
            try: d = yield from pc._receive(self.inward, 13, silent); raise Mistake("after %s the drive sends %s instead of a stall (6.6.1)" % (pc.doing, d.hex(" ")))
            except Silence: raise Mistake("after %s the drive does not stall the endpoint to the computer (6.6.1)" % pc.doing) from None
            except Stall: pass
            yield from self._recover()
        self.do(steps())

    # ------------------------------------------------------------ SCSI
    def ask(self, cdb, length=0, data=None):
        """a command that has to work: its data. Otherwise Refused with the reason"""
        status, d, _ = self.command(cdb, length, data)
        if status: raise Refused(KNOWN.get(cdb[0], "command %02X" % cdb[0]), self.sense() if status == 1 else (-1, 0, 0))
        return d

    def sense(self):
        status, d, _ = self.command([3, 0, 0, 0, 18, 0], 18); need(status == 0, "REQUEST SENSE has to work always, status %d", status)
        need(len(d) == 18 and d[0] & 0x7F == 0x70 and d[7] == 10, "REQUEST SENSE: 18 bytes with 70 at the start and 0A at place 7 are expected, not %s", d.hex(" ")); return d[2] & 15, d[12], d[13]

    def ready(self): return self.command([0, 0, 0, 0, 0, 0])[0] == 0

    def inquiry(self, length=36):
        d = self.ask([0x12, 0, 0, 0, length, 0], length)
        if length < 36: need(len(d) == length, "INQUIRY: %d bytes are wanted, %d came", length, len(d)); return d
        need(len(d) >= 36 and d[4] == len(d) - 5, "INQUIRY: %d bytes came, and byte 4 says %d more behind it", len(d), d[4] if len(d) > 4 else 0)
        need(d[0] == 0, "INQUIRY: type %02X, a drive has 00", d[0]); need(d[3] & 15 in (1, 2), "INQUIRY: format %d of the answer", d[3] & 15); text = d[8:36]
        need(all(32 <= c < 127 for c in text), "INQUIRY: the names have to be filled with blanks: %r", text)
        return Thing(removable=bool(d[1] & 0x80), vendor=text[:8].decode().rstrip(), product=text[8:24].decode().rstrip(), version=text[24:28].decode().rstrip())

    def capacity(self):
        d = self.ask([0x25] + [0] * 9, 8); need(len(d) == 8, "READ CAPACITY: 8 bytes, not %d", len(d)); last, size = struct.unpack(">II", d)
        need(size == 512, "READ CAPACITY: blocks of %d bytes", size); self.blocks = last + 1; return self.blocks

    def read(self, lba, count, piece=128):
        """count blocks from lba on, in requests of at most `piece` blocks (Windows: 128, Linux: 240, macOS: up to 2048)"""
        out = b""
        for at in range(lba, lba + count, piece):
            n = min(piece, lba + count - at); d = self.ask(struct.pack(">BBIBHB", 0x28, 0, at, 0, n, 0), n * 512)
            need(len(d) == n * 512, "READ(10): %d of %d bytes came, but the drive reports no error", len(d), n * 512); out += d
        return out

    def write(self, lba, data, piece=128):
        need(len(data) % 512 == 0, "only whole blocks can be written")
        for i in range(0, len(data) // 512, piece): d = data[i * 512:(i + piece) * 512]; self.ask(struct.pack(">BBIBHB", 0x2A, 0, lba + i, 0, len(d) // 512, 0), data=d)

    def protected(self, page=0x3F):
        """MODE SENSE(6): may it be written? None = the drive does not know the command, then the systems take it for writable"""
        status, d, _ = self.command([0x1A, 0, page, 0, 192, 0], 192)
        if status: self.sense(); return None
        need(len(d) >= 4 and d[0] == len(d) - 1, "MODE SENSE(6): %d bytes came, and byte 0 says that %d follow it", len(d), d[0] if d else 0); at = 4 + d[3]
        need(d[3] in (0, 8), "MODE SENSE(6): a block descriptor with %d bytes", d[3])
        while at < len(d): need(at + 1 < len(d) and at + 2 + d[at + 1] <= len(d), "MODE SENSE(6): page %02X is longer than the answer", d[at] & 63); at += 2 + d[at + 1]
        return bool(d[2] & 0x80)

    def format_capacities(self):
        status, d, _ = self.command([0x23, 0, 0, 0, 0, 0, 0, 0, 252, 0], 252)
        if status: return self.sense() and None
        need(len(d) >= 12 and d[3] == len(d) - 4 and d[3] % 8 == 0, "READ FORMAT CAPACITIES: %s is no list of 8 bytes per entry", d.hex(" ")); blocks, size = struct.unpack(">II", d[4:12])
        need(size >> 24 in (1, 2, 3) and size & 0xFFFFFF == 512, "READ FORMAT CAPACITIES: kind %d, blocks of %d bytes", size >> 24, size & 0xFFFFFF); return blocks

    def start_like_windows(self):
        """what this system really sends when a drive appears, in its order. Returns what it knows afterwards; .medium = False: a drive without a card"""
        system = self.pc.system; self.drives(); i = self.inquiry(); found = Thing(name=i, medium=True, blocks=0, protected=None, first=None)
        if system == "windows":
            for page in 0x80, 0x83:                                             # serial number, identification: may be refused, but then in a proper way
                if self.command([0x12, 1, page, 0, 255, 0], 255)[0]: self.sense()
            listed = self.format_capacities()
        for _ in range(3):                                                      # the first answers may be "new card" (6) or "becoming ready" (2, 04)
            if self.ready(): break
            key, code, _ = self.sense(); need(key in (2, 6), "TEST UNIT READY fails with sense key %d", key); found.medium = (key, code) != (2, 0x3A)
            if not found.medium: return found
        found.blocks = self.capacity()
        if system == "windows": need(listed in (None, found.blocks), "READ FORMAT CAPACITIES says %s blocks, READ CAPACITY %d", listed, found.blocks); found.protected = self.protected(0x1C); self.protected()
        else: found.protected = self.protected()
        if system != "linux": self.command([0x1E, 0, 0, 0, 1, 0])[0] and self.sense()                # keep the card inside; many drives refuse that
        found.first = self.read(0, 1)
        if system != "macos": self.read(found.blocks - 8, 8)                    # looks for a second partition table at the end
        return found


# ---------------------------------------------------------------- webcam: UVC 1.0

UNITS = {2: ("input terminal", 8), 3: ("output terminal", 9), 4: ("selector", 6), 5: ("processing unit", 9), 6: ("extension unit", 24)}
SELECTORS = {                                                                   # by the bit of bmControls: (name, selector, bytes)
    5: [("brightness", 2, 2), ("contrast", 3, 2), ("hue", 6, 2), ("saturation", 7, 2), ("sharpness", 8, 2), ("gamma", 9, 2), ("white balance", 10, 2), ("white balance component", 12, 4),
        ("backlight", 1, 2), ("gain", 4, 2), ("power line frequency", 5, 1), ("hue auto", 16, 1), ("white balance auto", 11, 1), ("white balance component auto", 13, 1)],
    2: [("scanning mode", 1, 1), ("exposure mode", 2, 1), ("exposure priority", 3, 1), ("exposure time", 4, 4), ("exposure time step", 5, 1), ("focus", 6, 2), ("focus step", 7, 2),
        ("iris", 9, 2), ("iris step", 10, 1), ("zoom", 11, 2)]}
SET, GET, LOWEST, HIGHEST, STEP, LENGTH, INFO, DEFAULT = 0x01, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87
PROBE, COMMIT = 1, 2
WISH = "<HBBIHHHHHII"                                                           # what both sides send while they agree on a picture: 26 bytes


def u16(d, i): return d[i] | d[i + 1] << 8
def u32(d, i): return int.from_bytes(d[i:i + 4], "little")


class Video:
    """the descriptors of a webcam, checked"""
    def __init__(self, config, strings):
        control = next((i for i in config.all if i.kind[:2] == (14, 1)), None); what = "video control"; need(control, "%s: there is no interface of the class 0E 01", what)
        self.control, self.number = control, control.number; need(control.kind == (14, 1, 0), "%s: protocol %02X has to be 0", what, control.kind[2])
        g = control.association
        need(g and g.kind[:2] == (14, 3) and not g.kind[2] and g.first == control.number, "%s: needs an interface association of the class 0E 03 00 that begins with its interface", what)
        x = control.extra; need(x and len(x[0]) >= 12 and x[0][2] == 1, "%s: the first class descriptor has to be the header", what)
        h = x[0]; self.version = u16(h, 3); need(self.version in (0x100, 0x110), "%s: bcdUVC is %04X", what, self.version)
        need(u16(h, 5) == sum(map(len, x)), "%s: wTotalLength is %d, but the class descriptors have %d bytes", what, u16(h, 5), sum(map(len, x)))
        self.clock = u32(h, 7); need(self.clock, "%s: dwClockFrequency is 0", what)
        need(len(h) == 12 + h[11] and h[11], "%s: the header has %d bytes, with %d interfaces it needs %d", what, len(h), h[11], 12 + h[11])
        need(g.count == 1 + h[11], "%s: the association has %d interfaces, the header names %d", what, g.count, h[11])
        self.units = {}; self.texts = []                                        # (what, number of the string)
        for d in x[1:]:
            need(d[2] in UNITS and len(d) >= UNITS[d[2]][1], "%s: unknown or too short descriptor %s", what, d.hex(" ")); kind, n = d[2], d[3]; title = "%s, %s %d" % (what, UNITS[kind][0], n)
            need(n and n not in self.units, "%s: its number is 0 or exists twice", title); sources, bits, terminal = [], b"", 0
            if kind == 2:
                terminal = u16(d, 4); need(terminal == 0x201, "%s: type %04X, a camera has 0201", title, terminal)
                need(len(d) >= 15 and len(d) == 15 + d[14], "%s: %d bytes, with %d bytes of controls it needs %d", title, len(d), d[14] if len(d) > 14 else 0, 15 + (d[14] if len(d) > 14 else 0))
                bits = d[15:15 + d[14]]
            if kind == 3: need(len(d) == 9, "%s: %d bytes instead of 9", title, len(d)); terminal = u16(d, 4); sources = [d[7]]
            if kind == 4: need(d[4] and len(d) == 6 + d[4], "%s: %d bytes, with %d inputs it needs %d", title, len(d), d[4], 6 + d[4]); sources = list(d[5:5 + d[4]])
            if kind == 5:
                size = (9 if self.version < 0x110 else 10) + d[7]
                need(len(d) == size, "%s: %d bytes, with %d bytes of controls and UVC %X.%02X it needs %d", title, len(d), d[7], self.version >> 8, self.version & 255, size); sources = [d[4]]
                bits = d[8:8 + d[7]]
            if kind == 6: need(len(d) == 24 + d[21] + d[22 + d[21]], "%s: wrong length", title); sources = list(d[22:22 + d[21]])
            self.texts.append((title, d[{2: 7, 3: 8, 4: len(d) - 1, 5: 8 + d[7] if kind == 5 else 0, 6: len(d) - 1}[kind]]))
            self.units[n] = Thing(kind=kind, number=n, sources=sources, terminal=terminal, controls=[c for i, c in enumerate(SELECTORS.get(kind, [])) if i // 8 < len(bits) and bits[i // 8] >> i % 8 & 1], title=title)
        used = set()
        for u in self.units.values():
            for s in u.sources: need(s in self.units and self.units[s].kind != 3, "%s: gets its picture from %d, which does not exist or is an output", u.title, s); used.add(s)
        for u in self.units.values():
            need(u.kind == 3 or u.number in used, "%s: nobody uses its picture", u.title); at, way = u, set()
            while at.sources: need(at.number not in way, "%s: the way of the picture is a circle", at.title); way.add(at.number); at = self.units[at.sources[0]]
        for e in control.endpoints:
            need(e.kind == INTERRUPT and e.address & 0x80 and len(control.endpoints) == 1, "%s: only one interrupt endpoint to the computer is allowed", what)
            need([len(c) == 5 and c[2] == 3 and u16(c, 3) for c in e.extra] == [e.size], "%s: endpoint %02X needs a class descriptor of 5 bytes with its size", what, e.address)
        self.streams = [self.stream(config, n) for n in h[12:]]

    def stream(self, config, number):
        what = "video streaming interface %d" % number; settings = [i for i in config.all if i.number == number]
        need(settings and settings[0].kind == (14, 2, 0), "%s: does not exist or its class is not 0E 02 00", what); first = settings[0]; x = first.extra
        need(all(not s.extra for s in settings[1:]), "%s: only setting 0 has class descriptors", what)
        need(x and x[0][2] == 1 and len(x[0]) >= 13, "%s: the first class descriptor has to be the input header", what); h = x[0]; formats = h[3]
        need(len(h) == 13 + formats * h[12] and formats, "%s: the header has %d bytes, with %d formats it needs %d", what, len(h), formats, 13 + formats * h[12])
        need(u16(h, 4) == sum(map(len, x)), "%s: wTotalLength is %d, but the class descriptors have %d bytes", what, u16(h, 4), sum(map(len, x))); t = self.units.get(h[8])
        need(t and t.kind == 3 and t.terminal == 0x101, "%s: bTerminalLink is %d, but that is no output terminal of the type 0101", what, h[8])
        need(h[9] < 4 and h[10] < 2 and h[11] < 2 and not h[7] & 0xFE, "%s: bStillCaptureMethod %d, bTriggerSupport %d, bTriggerUsage %d, bmInfo %02X: one of them does not exist", what, h[9], h[10], h[11], h[7])
        s = Thing(number=number, endpoint=h[6], still=h[9], formats={}, sizes=[], settings={}); now = None
        for d in x[1:]:
            if d[2] in (4, 6):
                self.complete(what, now); need(len(d) == (27 if d[2] == 4 else 11), "%s: a format with %d bytes", what, len(d))
                need(d[3] == len(s.formats) + 1, "%s: format %d comes as number %d", what, d[3], len(s.formats) + 1); default = d[22] if d[2] == 4 else d[6]
                need(d[2] == 4 or not d[5] & 0xFE, "%s: format %d: bmFlags is %02X, only bit 0 exists", what, d[3], d[5])
                now = s.formats[d[3]] = Thing(number=d[3], jpeg=d[2] == 6, count=d[4], default=default, frames={}, colours=0)
                need(1 <= default <= d[4], "%s: format %d has %d sizes, size %d cannot be the default", what, d[3], d[4], default)
            elif d[2] in (5, 7):
                need(now and now.jpeg == (d[2] == 7), "%s: a size without a format of its kind", what)
                need(len(d) >= 26 and len(d) == 26 + (4 * d[25] if d[25] else 12), "%s: size %d has %d bytes, with %d intervals it needs %d", what, d[3], len(d), d[25] if len(d) > 25 else 0, 26 + (4 * d[25] if len(d) > 25 and d[25] else 12))
                need(d[3] == len(now.frames) + 1, "%s: size %d comes as number %d", what, d[3], len(now.frames) + 1)
                f = Thing(number=d[3], w=u16(d, 5), h=u16(d, 7), slowest=u32(d, 9), fastest=u32(d, 13), room=u32(d, 17), interval=u32(d, 21), intervals=[u32(d, i) for i in range(26, len(d), 4)], steps=not d[25])
                here = "%s, %d x %d" % (what, f.w, f.h); now.frames[d[3]] = f; s.sizes.append((f.w, f.h))
                need(f.w and f.h and f.room, "%s: width, height or dwMaxVideoFrameBufferSize is 0", here); need(not d[4] & 0xFC, "%s: bmCapabilities is %02X, only bits 1:0 exist", here, d[4])
                need(0 < f.slowest <= f.fastest, "%s: bit rates %d to %d", here, f.slowest, f.fastest); need(all(f.intervals) or f.steps, "%s: an interval of 0", here)
                need(f.interval in f.intervals if not f.steps else f.intervals[0] <= f.interval <= f.intervals[1], "%s: the default interval %d is not in the list %s", here, f.interval, f.intervals)
                need(f.steps or f.intervals == sorted(set(f.intervals)), "%s: the intervals have to begin with the shortest", here)
            elif d[2] == 13: need(now and not now.colours and len(d) == 6, "%s: a colour descriptor in the wrong place or with a wrong length", what); now.colours = 1
            elif d[2] == 3: need(now and len(d) >= 6, "%s: still pictures without a format", what)
            else: raise Mistake("%s: unknown class descriptor %s" % (what, d.hex(" ")))
        self.complete(what, now); need(len(s.formats) == formats, "%s: bNumFormats is %d, there are %d", what, formats, len(s.formats))
        need(not first.endpoints, "%s: setting 0 has an endpoint, it must not take any bandwidth", what)
        for i in settings[1:]:
            need(len(i.endpoints) == 1 and i.endpoints[0].address == s.endpoint and i.endpoints[0].kind == ISOCHRONOUS and i.endpoints[0].address & 0x80, "%s: setting %d needs exactly the isochronous endpoint %02X of the header", what, i.setting, s.endpoint)
            s.settings[i.setting] = i.endpoints[0]
        need(s.settings, "%s: no setting with an endpoint", what); sizes = [(e.size & 0x7FF) * (1 + (e.size >> 11)) for e in s.settings.values()]
        need(sizes == sorted(sizes), "%s: the packet sizes of the settings have to grow: %s", what, sizes); return s

    def complete(self, what, f): need(f is None or len(f.frames) == f.count, "%s: format %d has %d sizes, bNumFrameDescriptors says %d", what, f and f.number, f and len(f.frames), f and f.count)


class Webcam:
    """agrees on a picture (probe, commit), chooses the setting and puts the pictures together from the packets"""
    def __init__(self, pc):
        need(pc.ready, "the camera is not ready, first wait_ready()"); need(pc.video, "this device is no webcam: no interface with the class 0E 01")
        self.pc, self.m, self.video, self.stream = pc, pc.m, pc.video, pc.video.streams[0]; self.sizes = self.stream.sizes
        # pictures that nobody has fetched yet; ms when each one was complete
        self.length = 26 if self.video.version < 0x110 else 34; self.job = None; self.pictures = []; self.times = []; self.damaged = self.empty = self.full = 0; self.agreed = None
        self.controls = {c[0]: (u, c[1], c[2]) for u in self.video.units.values() for c in u.controls}

    # ------------------------------------------------------------ requests
    def _ask(self, request, selector, index, n):
        d = yield from self.pc._control(0xA1, request, selector << 8, index, n); need(len(d) == n, "%s: %d bytes have to come, not %d", self.pc.doing, n, len(d)); return d

    def _tell(self, selector, index, d): return self.pc._control(0x21, SET, selector << 8, index, d)

    def _agree(self, request, selector=PROBE):
        d = yield from self._ask(request, selector, self.stream.number, self.length); x = struct.unpack(WISH, d[:26]); what = self.pc.doing; f = self.stream.formats.get(x[1])
        need(f and x[2] in f.frames, "%s: format %d and size %d do not exist", what, x[1], x[2]); s = f.frames[x[2]]
        need(x[3] in s.intervals or s.steps and s.intervals[0] <= x[3] <= s.intervals[1], "%s: the interval %d is not in the descriptor (%s)", what, x[3], s.intervals); need(x[9], "%s: dwMaxVideoFrameSize is 0", what)
        most = max((e.size & 0x7FF) * (1 + (e.size >> 11)) for e in self.stream.settings.values())
        need(0 < x[10] <= most, "%s: dwMaxPayloadTransferSize is %d, the largest setting has %d", what, x[10], most); return d, x

    def _control_of(self, name):
        """a control with all its limits: (lowest, highest, step, default, now)"""
        u, selector, n = self.controls[name]; index = u.number << 8 | self.video.number; what = "%s, %s" % (u.title, name); i = yield from self._ask(INFO, selector, index, 1)
        need(i[0] & 1, "%s: GET_INFO says that it cannot be read", what)
        value = lambda d: int.from_bytes(d, "little", signed=name in ("brightness", "hue")); l = []
        for r in (LOWEST, HIGHEST, STEP, DEFAULT, GET) if n > 1 else (DEFAULT, GET):    # a control of one byte is a choice, it has no limits
            l.append(value((yield from self._ask(r, selector, index, n))))
        if n > 1: need(l[0] <= l[3] <= l[1] and l[0] <= l[4] <= l[1] and l[2] > 0, "%s: %d to %d in steps of %d, default %d, now %d: this does not fit together", what, *l)
        return tuple(l) if n > 1 else (None, None, None, *l)

    def limits(self, name): return self.pc.do(self._control_of(name), 5000)
    def get(self, name): return self.limits(name)[4]
    def set(self, name, v): u, selector, n = self.controls[name]; self.pc.do(self._tell(selector, u.number << 8 | self.video.number, v.to_bytes(n, "little", signed=v < 0)), 5000)

    def look(self):
        """what a system asks when a webcam appears: all controls, and what it can do. Returns the limits of the controls"""
        need(not self.job, "the webcam is running, first stop()")
        def steps():
            s = self.stream; yield from self.pc._control(1, 11, 0, s.number, 0); out = {}
            for name in self.controls: out[name] = yield from self._control_of(name)
            for selector in PROBE, COMMIT:                                      # these two may be missing, but then they have to be refused
                try:
                    n = yield from self._ask(LENGTH, selector, s.number, 2)
                    need(u16(n, 0) == self.length, "%s: %d bytes, with UVC %X.%02X it needs %d", self.pc.doing, u16(n, 0), self.video.version >> 8, self.video.version & 255, self.length)
                    i = yield from self._ask(INFO, selector, s.number, 1); need(i[0] & 3 == 3, "%s: %02X, it has to be possible to read and to write it", self.pc.doing, i[0])
                except Stall: pass
            for r in DEFAULT, LOWEST, HIGHEST: yield from self._agree(r)
            return out
        return self.pc.do(steps(), 10_000)

    # ------------------------------------------------------------ pictures
    def start(self, w, h, fps=None):
        """returns what has been agreed: format, size, interval, largest picture, largest packet, setting"""
        f, s = next(((f, s) for f in self.stream.formats.values() for s in f.frames.values() if (s.w, s.h) == (w, h)), (None, None))
        need(s, "the camera does not offer %d x %d, only %s", w, h, self.sizes); need(not self.job, "the webcam is already running")
        interval = min(s.intervals, key=lambda i: abs(i - 10_000_000 / fps)) if fps else s.interval
        def steps():
            wish = struct.pack(WISH, 1, f.number, s.number, interval, 0, 0, 0, 0, 0, 0, 0).ljust(self.length, b"\0")
            for _ in range(2 if self.pc.system == "windows" else 1): yield from self._tell(PROBE, self.stream.number, wish); wish, x = yield from self._agree(GET)
            need((x[1], x[2]) == (f.number, s.number), "%d x %d is format %d, size %d. The camera wants to send format %d, size %d", w, h, f.number, s.number, x[1], x[2])
            yield from self._tell(COMMIT, self.stream.number, wish)
            setting = next(n for n, e in self.stream.settings.items() if (e.size & 0x7FF) * (1 + (e.size >> 11)) >= x[10]); self.endpoint = self.stream.settings[setting]; self.limit = x[10]
            self.agreed = Thing(format=x[1], size=x[2], interval=x[3], picture=x[9], packet=x[10], setting=setting, w=w, h=h); yield from self.pc._control(1, 11, setting, self.stream.number, 0)
        self.pc.do(steps(), 10_000); self.bit = None; self.now = bytearray(); self.done = self.bad = False; self.stamp = None; self.pictures.clear(); self.job = Job(self._packets(), self.m.cycles)
        self.pc.jobs.append(self.job); return self.agreed

    def _packets(self):
        """one question in every microframe or frame. An isochronous packet that is damaged or missing never comes again"""
        pc, e = self.pc, self.endpoint; every = (125 if pc.fast else 1000) << e.interval - 1
        while True:
            d = pc.port.stream(pc.address, e.address & 15); pc.packets += 1
            if d: self.full += 1; self._take(d)
            else: self.empty += 1
            yield every

    def _take(self, d):
        need(len(d) <= self.limit, "a video packet of %d bytes, %d were agreed (dwMaxPayloadTransferSize)", len(d), self.limit)
        need(len(d) > 1 and 2 <= d[0] <= len(d) and d[1] & 0x80, "a video packet begins with %s, that is no header (UVC 1.0, 2.4.3.3)", d[:4].hex(" ")); n, bits = d[0], d[1]
        need(n >= 2 + 4 * (bits >> 2 & 1) + 6 * (bits >> 3 & 1), "the header of a video packet has %d bytes, but its bits %02X promise time stamps that need more", n, bits)
        if bits & 1 != self.bit:
            if self.now and not self.done: self._complete()                     # the end bit is optional: a new picture ends the last one, too
            self.bit, self.now, self.done, self.bad, self.stamp = bits & 1, bytearray(), False, False, None
        need(not self.done or len(d) == n, "video data after the end of the picture, but the picture bit has not changed")
        if bits & 4 and len(d) > n: need(self.stamp in (None, d[2:6]), "the time stamp of the picture (PTS) changes in the middle of the picture"); self.stamp = d[2:6]
        self.now += d[n:]; self.bad |= bool(bits & 0x40)
        if bits & 2 and self.now and not self.done: self.done = True; self._complete()               # an end without a picture is from before the last stop, nobody cares

    def _complete(self):
        d, a = bytes(self.now), self.agreed
        if self.bad: self.damaged += 1; return                                  # the camera says itself that something is missing
        need(d[:2] == b"\xFF\xD8", "a picture of %d bytes begins with %s, a JPEG with FF D8", len(d), d[:4].hex(" ")); need(b"\xFF\xD9" in d[-64:], "a picture of %d bytes has no end (FF D9)", len(d))
        need(len(d) <= a.picture, "a picture of %d bytes, at most %d were agreed (dwMaxVideoFrameSize)", len(d), a.picture)
        size = jpeg_size(d); need(size == (a.w, a.h), "%d x %d was agreed, but the JPEG is %s", a.w, a.h, "%d x %d" % size if size else "damaged"); self.pictures.append(d); self.times.append(self.m.ms)

    def picture(self, ms=1000):
        """the next complete picture, a JPEG file"""
        if not self.job: raise Silence("the webcam is not running, first start()")
        before = self.full; self.m.run(ms, until=lambda: self.pictures or self.job.over)
        if self.job.error: raise self.job.error
        if not self.pictures: raise Silence("no picture within %d ms, %d packets with data came%s" % (ms, self.full - before, ", but %d damaged pictures" % self.damaged if self.damaged else ""))
        return self.pictures.pop(0)

    def stop(self):
        if self.job: self.job.end(None); self.pc.jobs = [j for j in self.pc.jobs if j is not self.job]; self.job = None; self.pc.do(self.pc._control(1, 11, 0, self.stream.number, 0), 5000)


def jpeg_size(d):
    i = 2
    while i + 9 < len(d) and d[i] == 0xFF:
        if 0xC0 <= d[i + 1] <= 0xC2: return d[i + 7] << 8 | d[i + 8], d[i + 5] << 8 | d[i + 6]
        i += 2 + (d[i + 2] << 8 | d[i + 3])
