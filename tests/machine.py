"""A model of the camera: runs the same image that is written to the chip.

Processor and memory come from the emulator Unicorn, everything else (timers, interrupts, screen, keys ...) is modelled here from docs/hardware/.
Time is virtual: it advances with the number of executed instructions and jumps ahead while the program only waits.

    from machine import Machine
    m = Machine(open("build/system.bin", "rb").read())
    m.run(500)                      # milliseconds of the camera's time
    m.screen().save("home.png")
    m.press("OK")                   # keys: OK PROJECTOR LEFT RIGHT POWER SHUTTER
    m.card = Card(bytearray(...))   # memory card in; None = out
    print(m.over, m.problems)       # "off", "watchdog" or None; everything the real parts would not have accepted

    m = Machine(flash=...); m.boot()    # starts like the real camera: the boot ROM loads the program from the flash chip
"""
import array, ctypes, struct
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_ALL, UC_PROT_READ, UC_PROT_NONE, UC_HOOK_MEM_UNMAPPED, UC_HOOK_MEM_PROT, UC_HOOK_INTR, UC_HOOK_INSN_INVALID
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12)

from parts import *
from parts import RAM_SIZE, FLASH_SIZE, CLOCK
from parts_camera import CAMERA
from parts_sound import SOUND
from parts_picture import PICTURE
from parts_usb import USB

CYCLES = 2                          # average clock cycles of one instruction; only a rough value
SLICE = 20_000                      # instructions between two looks at the hardware
STUB = 0xFFF00000                   # a page of the model, does not exist in the chip
REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
        UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC]


class Machine:
    BLOCKS = [Timers, Interrupts, Pins, Display, Rotator, Flash, System, AlwaysOn, Converter, Cache, Dma, CardPort, *CAMERA, *SOUND, *PICTURE, *USB]

    def __init__(self, image=b"", flash=None, address=0, blocks=()):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.ram = ctypes.create_string_buffer(RAM_SIZE + 4096)
        at = ctypes.addressof(self.ram) + 4095 & ~4095; self.ram_at = at
        for a in (0, 0x20000000, 0x80000000, 0xA0000000): u.mem_map_ptr(a, RAM_SIZE, UC_PROT_ALL, at)               # the last two: past the cache
        chip = ctypes.create_string_buffer(FLASH_SIZE + 4096); self._chip = chip; fat = ctypes.addressof(chip) + 4095 & ~4095
        self.flash = memoryview((ctypes.c_ubyte * FLASH_SIZE).from_address(fat)).cast("B"); self.flash[:] = bytes(flash or b"").ljust(FLASH_SIZE, b"\xFF")
        for a in (0x30000000, 0xB0000000): u.mem_map_ptr(a, FLASH_SIZE, UC_PROT_READ, fat)
        u.mem_map(0xF8000000, 0x10000, UC_PROT_ALL); u.mem_map(0xF8400000, 0x1000, UC_PROT_ALL)          # RAM inside of the chip
        u.mem_map(STUB, 0x1000, UC_PROT_ALL); u.mem_write(STUB, struct.pack("<3I", 0xE321F0D2, 0xE16FF000, 0xE1A00000))      # msr cpsr_c, #0xd2 ; msr spsr, r0 ; nop
        self.cycles, self.log, self.idle, self.stop_reason, self.strict = 0, [], False, None, False
        self.panel, self.problems, self.torn = Panel(self), [], 0                    # problems: things that the real parts would not accept
        self.keys, self.battery, self.usb, self.card = set(), 490, 0, None           # what is around the chip; battery: raw value without a key; usb: 1 = plugged in
        self.battery_part, self.battery_time, self.over = {}, 0, None                # always-on part; over: why the program does not run any more
        self.waits = None                                                            # since when an interrupt is not allowed
        self.flash_asleep = False                                                    # the flash chip sleeps, a restart does not wake it
        self.computer = None                                                         # at the other end of the USB cable, see computer.py; without one usb = 1 is a charger
        self.scene, self.brightness = None, 1.0                                      # in front of the camera, see parts_camera.py
        self.parts, self._asked = {}, None
        for c in [*self.BLOCKS, *blocks]: self.parts[c.base] = c(self)
        for region in range(0xC0000000, 0xC0300000, 0x10000), range(0xD0000000, 0xD1500000, 0x10000), (0xFF000000,):
            for b in region:
                p = self.parts.setdefault(b, None) or self.parts.__setitem__(b, Block(self)) or self.parts[b]
                p.base = b; u.mmio_map(b, 0x10000, self._read, p, self._write, p)
        u.hook_add(UC_HOOK_MEM_UNMAPPED | UC_HOOK_MEM_PROT, self._unmapped); u.hook_add(UC_HOOK_INTR, self._intr)
        u.hook_add(UC_HOOK_MEM_READ, lambda *_: None, None, 0xFFFFFFF0, 0xFFFFFFFF)      # never called. Without it unicorn translates the code so that the checks of the cache, which come later, would not be asked
        self.unknown = {}
        u.mem_write(address, image); self._start(address)

    def _start(self, address):
        self.u.mem_write(0xF840001C, bytes([0, 7, int("POWER" in self.keys) | self.usb << 2 | 0x20]))
        self.u.reg_write(UC_ARM_REG_CPSR, 0xD3); self.u.reg_write(UC_ARM_REG_SP, 0xF8000F00); self.pc = address

    def boot(self, held=False):
        """switching on or a restart: all parts begin again, the boot ROM loads the program from the flash chip (hardware/flash.md). RAM keeps its content. held: somebody holds a pin of the flash chip"""
        for h in (*self.part(Cache).stale.values(), *self.part(Cache).fresh.values()): self.u.hook_del(h)
        for a in (0x30000000, 0xB0000000): self.u.mem_protect(a, FLASH_SIZE, UC_PROT_READ)
        self.u.ctl_flush_tb()                                                         # after an instruction that does not exist the emulator would find it again and again, whatever is written there
        for p in self.parts.values(): p.__init__(self) if type(p) is not Block else p.r.clear()
        self.panel = Panel(self); self.over = None
        magic, source, target, start, length, check = struct.unpack_from("<6I", self.flash)
        if magic != 0x49495053 or check != source ^ magic or self.flash_asleep or held:               # the ROM waits on USB, and the chip is only half connected (hardware/boot-rom.md)
            self.over = "usb"; self.part(Flash).held = held; self.part(Pins).write(0x6C, 0); self.u.mem_write(0xF840001C, bytes([0, 0, self.usb << 2 | 0x20])); return
        for i in range(self.flash[0x19]):                                             # the list: registers that the ROM writes, among them the watchdog
            o, v = struct.unpack_from("<2I", self.flash, 0x20 + i * 8)
            if o == 0xD0667802: self.cycles += v * CLOCK // 1000
            elif o >> 12 != 0xD0667 and o & 0xFFFF0000 in self.parts: self.parts[o & 0xFFFF0000].write(o & 0xFFFF, v)
        self.write(target & 0x7FFFFF, bytes(self.flash[source & 0x7FFFFF:][:(length & 0x7FFFFFFF) + 3 & ~3])); self._start(start)

    def finish(self, why): self.over = self.over or why

    def press(self, *names, ms=100, after=100):
        """holds keys for some time, then lets them go"""
        self.keys |= set(names); self.run(ms); self.keys -= set(names); self.run(after)

    def part(self, cls): return next(p for p in self.parts.values() if isinstance(p, cls))

    # --- registers -------------------------------------------------------------------------
    def _read(self, u, o, size, p):
        v = p.read(o & ~3)
        if type(p) is Block: self.unknown.setdefault(p.base + (o & ~3), [0, 0])[0] += 1
        return v >> (o & 3) * 8 & (1 << size * 8) - 1

    def _write(self, u, o, size, v, p):
        if type(p) is Block: self.unknown.setdefault(p.base + (o & ~3), [0, 0])[1] += 1
        p.write(o & ~3, v & 0xFFFFFFFF)

    def _unmapped(self, u, kind, a, size, v, _):
        self.stop_reason = "access to %08X, which does not exist or cannot be used now (pc %08X, lr %08X)" % (a, u.reg_read(UC_ARM_REG_PC), u.reg_read(UC_ARM_REG_LR)); return False

    def _intr(self, u, n, _):
        self.stop_reason = "exception %d at %08X" % (n, u.reg_read(UC_ARM_REG_PC)); u.emu_stop()

    # --- interrupts ------------------------------------------------------------------------
    def irq(self, n): self.part(Interrupts).waiting.add(n)

    def irq_still(self, n):
        """does the part still ask? A source disappears when the program has cleared its flag"""
        t = self.part(Timers)
        if n in t.IRQ:
            k = t.IRQ.index(n)
            if t.r.get(k * 32, 0) & 0xC000 != 0xC000: self.part(Interrupts).waiting.discard(n); return False
            return True
        for p in self.parts.values():
            f = getattr(p, "irq_active", None)
            if f and n in getattr(p, "IRQ", ()):
                if not f(n): self.part(Interrupts).waiting.discard(n); return False
                return True
        return True

    def _take_irq(self):
        u = self.u; cpsr = u.reg_read(UC_ARM_REG_CPSR)
        if cpsr & 0x80 or not self.part(Interrupts).first(): return
        r0 = u.reg_read(UC_ARM_REG_R0); u.reg_write(UC_ARM_REG_R0, cpsr)
        u.emu_start(STUB, STUB + 8, count=2)                 # a guest instruction has to change the mode, else the emulator mixes up the banks
        u.reg_write(UC_ARM_REG_R0, r0); u.reg_write(UC_ARM_REG_LR, self.pc + 4); self.pc = 0x18

    # --- time ------------------------------------------------------------------------------
    @property
    def ms(self): return self.cycles * 1000 / CLOCK

    def nothing_to_do(self):
        """called by a part when the program says that it only waits (hardware/system.md, watchdog)"""
        self.idle = True; self.u.emu_stop()

    def _busy(self):
        """only few parts do something by themselves, the others need not be asked"""
        if self._asked != len(self.parts):
            self._asked = len(self.parts); own = lambda name: [p for p in self.parts.values() if getattr(type(p), name) is not getattr(Block, name)]; self._ticking, self._timed = own("tick"), own("next")

    def _hardware(self):
        self._busy()
        for p in self._ticking: p.tick()

    def _soon(self, end): self._busy(); return min([x for x in (p.next() for p in self._timed) if x is not None] + [end])

    def _patience(self):
        """instructions until the next look. If an interrupt waits because the program does not allow it: look often, then less and less often"""
        if not self.part(Interrupts).first() or not self.u.reg_read(UC_ARM_REG_CPSR) & 0x80: self.waits = None; return SLICE
        if self.waits is None: self.waits = self.cycles
        return min(SLICE, 50 + int((self.cycles - self.waits) / CYCLES) // 8)

    def run(self, ms, until=None):
        """runs for some milliseconds of the camera's time; until: function that ends it earlier. Returns True if until was true. Ends when the camera is off or restarts"""
        end = self.cycles + int(ms * CLOCK / 1000)
        while self.cycles < end and not self.over:
            self._take_irq()
            soon = self._soon(end)
            n = max(16, min(self._patience(), int((soon - self.cycles) / CYCLES) + 1))
            try: self.u.emu_start(self.pc | self.u.reg_read(UC_ARM_REG_CPSR) >> 5 & 1, 0xFFFFFFFC, count=n)            # bit 0: goes on in Thumb code
            except UcError as e:
                self.pc = self.u.reg_read(UC_ARM_REG_PC); raise RuntimeError("%s at %08X, %.1f ms: %s\n%s" % (e, self.pc, self.ms, self.stop_reason, self.registers())) from None
            self.pc = self.u.reg_read(UC_ARM_REG_PC)
            if self.stop_reason: r, self.stop_reason = self.stop_reason, None; raise RuntimeError("%s, %.1f ms\n%s" % (r, self.ms, self.registers()))
            if self.idle:
                self.idle = False; self.pc += 4               # the emulator stops at the store that has fed the watchdog; it has been executed
                if until and until(): return True
                if self.part(Interrupts).first() and not self.u.reg_read(UC_ARM_REG_CPSR) & 0x80: self.cycles += 200      # an interrupt has waited until just now
                else: self.cycles = max(self.cycles + 200, int(self._soon(end)) + 1)        # look again: the program may have started a timer just now
            else: self.cycles += n * CYCLES
            self._hardware()
            if until and until(): return True
        return False

    # --- for tests -------------------------------------------------------------------------
    def problem(self, what):
        what = "%.1f ms: %s (pc %08X)" % (self.ms, what, self.u.reg_read(UC_ARM_REG_PC)); self.problems.append(what)
        if self.strict: self.stop_reason = what; self.u.emu_stop()

    def picture(self):
        """what is in the memory of the panel, upright, 320 x 240"""
        from PIL import Image
        a = array.array("H", self.panel.memory); a.byteswap(); out = bytearray(320 * 240 * 3)
        for x in range(320):
            for y, c in enumerate(reversed(a[x * 240:x * 240 + 240])):
                i = (y * 320 + x) * 3; out[i] = (c >> 11) * 255 // 31; out[i + 1] = (c >> 5 & 63) * 255 // 63; out[i + 2] = (c & 31) * 255 // 31
        return Image.frombytes("RGB", (320, 240), bytes(out))

    def dots(self):
        """the same for look.py: 240 rows of 320 dots, RGB565, low byte first"""
        a = array.array("H", self.panel.memory); a.byteswap()
        return [array.array("H", a[239 - y::240]).tobytes() for y in range(240)]

    def light(self): return self.part(Pins).output(0x25)
    def lamp(self): return self.part(Pins).output(0x26)

    def screen(self):
        """what a person sees"""
        from PIL import Image
        return self.picture() if self.panel.on and self.light() else Image.new("RGB", (320, 240))

    def registers(self):
        v = [self.u.reg_read(r) for r in REGS]
        return " ".join("%s=%08X" % (n, x) for n, x in zip("r0 r1 r2 r3 r4 r5 r6 r7 r8 r9 r10 r11 r12 sp lr pc".split(), v)) + " cpsr=%08X" % self.u.reg_read(UC_ARM_REG_CPSR)

    def read(self, a, n): return bytes(self.u.mem_read(a, n))
    def write(self, a, d): self.u.mem_write(a, bytes(d))
    def r32(self, a): return struct.unpack("<I", self.read(a, 4))[0]
    def w32(self, a, v): self.write(a, struct.pack("<I", v & 0xFFFFFFFF))
