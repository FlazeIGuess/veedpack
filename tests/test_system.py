"""The complete firmware in the model of the camera: it starts from the flash chip like the real one, somebody presses keys, puts in cards, and the power fails.

    python tests/test_system.py [PART [FOLDER]]     without a part: all of them at the same time; with a folder: pictures of what was seen go there"""
import contextlib, hashlib, io, os, random, struct, subprocess, sys, tempfile, time, traceback, types
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]
from machine import *
from parts import AlwaysOn
import card as card_tool, fatimage, look, make, pack, rescue

FOLDER = sys.argv[2] if len(sys.argv) > 2 else None
read = lambda name: open(os.path.join(ROOT, "build", name), "rb").read()
A, B, SIZE = pack.SLOT_A, pack.SLOT_A + pack.SLOT_SIZE, pack.CHIP


def firmware(version=make.VERSION, system=None, number=1):
    return pack.pack(read("recovery.bin"), (system or read("system.bin")).replace(make.VERSION.encode(), version.encode().ljust(len(make.VERSION))), version)


class Person:
    """somebody with a camera in the hands"""
    def __init__(self, chip, card=None):
        self.m = Machine(flash=chip); self.m.card = card; self.shots = 0

    def switch_on(self, *held, ms=1200):
        self.m.keys = {"POWER", *held}; self.m.boot(); self.m.run(ms); self.m.keys = set(); return self

    def restart(self): self.m.boot(); return self            # what the watchdog leads to; RAM keeps its content

    def shot(self, name):
        if FOLDER: self.m.screen().save(os.path.join(FOLDER, "%s %02d %s.png" % (sys.argv[1], self.shots, "".join(c for c in name if c not in '\\/:*?"<>|')))); self.shots += 1

    def sees(self, words, ms=3000, colour=None):
        """waits until these words are on the screen"""
        for _ in range(0, ms, 50):
            if self.m.light() and look.find(self.m.dots(), words, colour): return True
            if self.m.over: return False
            self.m.run(50)
        return False

    def log(self):
        """what the camera has written down"""
        d = self.m.read(0x7FF000 + 272, 3072); at = self.m.r32(0x7FF000 + 268) % 3072; return (d[at:] + d[:at]).replace(b"\0", b"").decode("latin-1")

    def expects(self, words, ms=3000, colour=None):
        if not self.sees(words, ms, colour): self.shot("instead of " + words); raise AssertionError("%r does not appear, %.0f ms, %s, %s\n%s" % (words, self.m.ms, self.m.over, self.m.problems[:3], self.log()[-700:]))
        self.shot(words)

    def press(self, *keys, ms=60):
        for k in keys: self.m.press(k, ms=ms, after=60)

    def choose(self, words, tries=20):
        """goes to a line and opens it"""
        for _ in range(tries):
            if self.sees(words, 350, "BLACK"): return self.press("OK")
            self.press("RIGHT")
        self.shot("no line " + words); raise AssertionError("there is no line %r" % words)

    def fine(self): assert not self.m.problems, self.m.problems[:5]


def symbols(): return make.symbols("system")
def starts(p): return p.m.r32(0x7FF004)


def pages():
    """switching on, all pages, switching off"""
    p = Person(firmware()).switch_on(); p.expects("Camera", 6000, "BLACK"); assert starts(p) == 1
    p.choose("Tools"); p.expects("Stopwatch"); p.press("POWER"); p.expects("Settings")
    p.choose("Extras"); p.expects("Music"); p.press("POWER")
    p.choose("Settings"); p.expects("Key sound"); p.choose("Update"); p.expects("No memory card"); p.press("OK")
    p.choose("About VeedPack"); p.expects("free software, written from zero"); p.press("RIGHT"); p.expects("Keys"); p.press("RIGHT"); p.expects("Live values"); p.press("POWER"); p.press("POWER")
    p.expects("Settings"); p.m.run(9000); assert starts(p) == 0                            # the recovery hears that everything is fine
    p.press("PROJECTOR", ms=900); assert p.m.lamp(); p.press("PROJECTOR", ms=900); assert not p.m.lamp()
    p.press("POWER", ms=1500); p.m.run(4000); assert p.m.over == "off", p.m.over; p.fine(); print("pages: all there, switched off after %.0f s" % (p.m.ms / 1000))


def quick():
    """SHUTTER leads from every page to the camera; the camera can be switched off there, too"""
    p = Person(firmware()).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.expects("Key sound"); p.press("SHUTTER"); p.expects("no card"); p.press("POWER"); p.expects("Settings", 3000, "BLACK")
    p.choose("Tools"); p.expects("Stopwatch"); p.press("SHUTTER"); p.expects("no card"); p.press("POWER", ms=1500); p.m.run(4000); assert p.m.over == "off", p.m.over; p.fine(); print("from two pages to the camera with SHUTTER, switched off there")


def update():
    """a new version from the card, then the one before"""
    old, new = firmware(), firmware("0.1.1-test"); files = {"VEEDPACK.BIN": new, "text.txt": b"hello"}
    p = Person(old, Card(fatimage.make(64, files))).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.choose("Update"); p.expects("VeedPack 0.1.1-test"); p.press("OK")
    p.expects("Install VeedPack?"); p.choose("Install"); p.expects("Done", 60000); p.press("OK"); p.m.run(1500); assert p.m.over == "watchdog", p.m.over
    chip = bytes(p.m.flash); assert chip[:B] == old.ljust(B, b"\xFF"); assert chip[B + 0x1000:][:len(new) - A - 0x1000] == new[A + 0x1000:]; p.fine()
    p.restart(); p.expects("VeedPack 0.1.1-test", 6000); print("update: installed, the new version runs")
    broken = bytearray(chip); broken[B + 0x5000] ^= 4; p = Person(bytes(broken)).switch_on(); p.expects("VeedPack " + make.VERSION, 6000); print("update: if the new version is damaged, the one before starts")
    crash = firmware("0.1.2-test", system=struct.pack("<I", 0xE7F000F0) * 64)                          # a version that dies at once
    p = Person(old, Card(fatimage.make(64, {"new.bin": crash}))).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.choose("Update"); p.expects("VeedPack 0.1.2-test"); p.press("OK")
    p.choose("Install"); p.expects("Done", 60000); p.press("OK"); p.m.run(1500)
    for n in range(6):
        p.restart()
        try:
            if p.sees("VeedPack " + make.VERSION, 6000): break
        except RuntimeError: pass                           # the model stops at the bad instruction, the real one is restarted by the watchdog
    else: raise AssertionError("the broken version is started again and again")
    print("update: a version that crashes at once is given up after %d starts" % n)


def recovery():
    """the menu that works without a system"""
    p = Person(firmware()).switch_on("SHUTTER"); p.expects("VeedPack recovery"); p.choose("Start VeedPack"); p.expects("Camera", 8000, "BLACK"); p.fine()
    chip = bytearray(firmware()); chip[A + 0x3000] ^= 1; new = firmware("0.1.1-test"); p = Person(bytes(chip), Card(fatimage.make(64, {"new.bin": new}))).switch_on()
    p.expects("Recovery"); p.press("OK"); p.expects("Install from card", 2000, "BLACK"); p.press("OK"); p.expects("VeedPack 0.1.1-test"); p.press("OK"); p.choose("Install"); p.expects("Done", 60000); p.press("OK"); p.m.run(1500)
    p.restart(); p.expects("VeedPack 0.1.1-test", 6000); p.fine(); print("recovery: repairs a camera without a working system")
    card = Card(fatimage.make(64, {})); old = bytes(p.m.flash); p = Person(old, card).switch_on("SHUTTER"); p.expects("VeedPack recovery"); p.choose("Save the chip"); p.expects("Writes a copy"); p.choose("Save"); p.expects("Saved", 90000)
    assert fatimage.read(card.image)["CHIP-BACKUP.BIN"] == old; p.fine(); print("recovery: the copy of the chip is exact")
    p.press("OK"); p.choose("Switch off"); p.m.run(1500); assert p.m.over == "off", p.m.over


def broken():
    """nothing works any more: the system crashes at every start, then the recovery, too"""
    death = struct.pack("<I", 0xE7F000F0)                                                               # an instruction that does not exist
    def tries(p):                                                                                       # starts until the camera does something else than crashing
        for n in range(1, 12):
            try:
                if not p.m.run(3000, until=lambda: p.m.over or p.m.light() or 0x7E0000 <= p.m.u.reg_read(UC_ARM_REG_PC) < 0x7F0000) or p.m.over: raise AssertionError((p.m.over, hex(p.m.u.reg_read(UC_ARM_REG_PC))))
                return n
            except RuntimeError: p.restart()
        raise AssertionError("it crashes for ever")
    p = Person(firmware(system=death * 64)); p.m.keys = {"POWER"}; p.m.boot(); p.m.run(40); p.m.keys = set(); n = tries(p); p.expects("The system crashes"); print("a system that crashes at once: the menu of the recovery after %d starts" % n)
    chip = bytearray(firmware()); at = 0x200 + make.symbols("recovery")["power_init"]; chip[at:at + 4] = death
    p = Person(bytes(chip)); p.m.keys = {"POWER"}; p.m.boot(); n = tries(p); assert 0x7E0000 <= p.m.u.reg_read(UC_ARM_REG_PC) < 0x7F0000, hex(p.m.u.reg_read(UC_ARM_REG_PC)); print("a recovery that crashes at once: the PC can help after %d starts" % n)


def original():
    """something like the firmware that the camera is sold with: a header, a program, pictures, its own settings, in the whole chip"""
    r = random.Random(5); return (pack.boot_header(300000).ljust(0x200, b"\0") + r.randbytes(6100000)).ljust(0x7F0000, b"\xFF") + r.randbytes(0x10000)


def foreign():
    """the way back to another firmware: nothing of ours is left"""
    other = original(); image = fatimage.make(64, {"original.bin": other, "xno_upgrade.bin": firmware()}); p = Person(firmware(), Card(bytearray(image))).switch_on(); p.expects("Camera", 6000, "BLACK")
    p.choose("Settings"); p.press("RIGHT", "OK", "RIGHT", "OK", "POWER"); p.expects("Camera", 3000); a = p.m.part(AlwaysOn).a; assert p.m.flash[0x410000] != 0xFF and a[2] == 0x15, "there should be something that has to go"
    p.choose("Settings"); p.choose("Back to the original"); p.choose("original.bin"); p.expects("Replace everything?"); p.choose("Replace"); p.expects("Done", 200000); assert bytes(p.m.flash) == other; assert "XNO_UPGRADE.BIN" not in fatimage.read(p.m.card.image)
    p.m.run(3000); p.press("OK"); p.m.run(1500); assert p.m.over == "watchdog", p.m.over; assert bytes(p.m.flash) == other, "somebody has written into it afterwards"; assert (a[2], a.get(0x50, 0), a.get(0xA8, 0)) == (0xA5, 0, 0), {hex(k): hex(v) for k, v in a.items()}
    assert not any(p.m.read(0x7FF000, 272)); p.fine(); print("way back: the chip is exactly the file, the clock counts as never set, nothing in the memory that survives a restart, %.0f s" % (p.m.ms / 1000))


def first():
    """the first installation from the memory card. The firmware that is in the camera does it: it erases the chip, writes blocks of 4 KB from the second one on, and the first one last"""
    file = firmware(); assert len(file) % 4096 == 0, "the last block would be only a part of one"; chip = bytearray(b"\xFF" * SIZE); steps = [*range(4096, len(file), 4096), 0]
    for at in steps[:-1]: chip[at:at + 4096] = file[at:at + 4096]
    assert not rescue.starts(bytes(chip)), "the power fails before the last step: then the boot ROM has to wait on USB, not to start a half program"
    chip[:4096] = file[:4096]; card = Card(fatimage.make(64, {"xno_upgrade.bin": file})); p = Person(bytes(chip), card).switch_on(); p.expects("Camera", 6000, "BLACK"); p.m.run(12000); assert starts(p) == 0; now = bytes(p.m.flash); p.fine()
    assert now[:0x400000] == bytes(chip)[:0x400000], "it has installed something"; print("first installation from the card: %d blocks, starts, and leaves the file on the card alone" % len(steps))


def prepared():
    """tools/card.py: no installation file without a good copy of the original. Then the whole circle: installed from the card, and back with the copy that is on it"""
    old, new = original(), firmware(); other = bytearray(old); other[0x300000] ^= 1; known = pack.ORIGINALS
    with tempfile.TemporaryDirectory() as d:
        def run(copies, *options, before=None):
            """(what it says, files on the card)"""
            folder = tempfile.mkdtemp(dir=d); target = os.path.join(folder, "card"); os.mkdir(target); names = [os.path.join(folder, "veedpack.bin")]; open(names[0], "wb").write(new); out = io.StringIO(); argv = sys.argv
            for i, c in enumerate(copies): names.append(os.path.join(folder, "copy%d.bin" % i)); open(names[-1], "wb").write(c)
            for n, c in (before or {}).items(): open(os.path.join(target, n), "wb").write(c)
            sys.argv = ["card.py", *names, *options, target]
            try:
                with contextlib.redirect_stdout(out): card_tool.main()
            except SystemExit as e: out.write(str(e.code))
            finally: sys.argv = argv
            return out.getvalue(), {n: open(os.path.join(target, n), "rb").read() for n in os.listdir(target)}
        try:
            pack.ORIGINALS = []
            for copies, why in (([old], "a second time"), ([old, bytes(other)], "are different"), ([old[:-1]], "not a copy of the whole chip"), ([b"\xFF" * SIZE] * 2, "no firmware in this copy"), ([new.ljust(SIZE, b"\xFF")] * 2, "with VeedPack"), ([], "Prepares")):
                said, files = run(copies); assert why in said and not files, (why, said, list(files))
            said, files = run([old, old]); assert files == {"original-firmware.bin": old, "xno_upgrade.bin": new}, said
            pack.ORIGINALS = [(0x5C9000, hashlib.sha256(old[:0x5C9000]).hexdigest(), "TEST")]
            said, files = run([bytes(other)]); assert "a second time" in said and not files, said
            said, files = run([old], before={"original-firmware.bin": b"another"}); assert files == {"original-firmware.bin": b"another", "original-firmware-2.bin": old, "xno_upgrade.bin": new}, said
            said, files = run([old], before={"xno_upgrade.bin": b"another"}); assert "Delete it first" in said and len(files) == 1, said
            said, files = run([], "--without-copy"); assert files == {"xno_upgrade.bin": new} and "no way back" in said, said
            said, files = run([old]); assert files == {"original-firmware.bin": old, "xno_upgrade.bin": new} and "undamaged: TEST" in said, said
        finally: pack.ORIGINALS = known
    print("tools/card.py: refuses six kinds of bad copies, and never writes over a file")
    p = Person(files["xno_upgrade.bin"].ljust(SIZE, b"\xFF"), Card(bytearray(fatimage.make(64, files)))).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.choose("Update"); p.expects("VeedPack " + make.VERSION); assert not p.sees("original-firmware.bin", 300)
    p.press("POWER"); p.choose("Back to the original"); p.expects("original-firmware.bin"); assert not p.sees("VeedPack " + make.VERSION, 300); p.press("OK"); p.expects("Replace everything?"); p.choose("Replace"); p.expects("Done", 200000); assert bytes(p.m.flash) == old
    names = fatimage.read(p.m.card.image); assert "XNO_UPGRADE.BIN" not in names and names["ORIGINAL-FIRMWARE.BIN"] == old; p.press("OK"); p.m.run(1500); assert p.m.over == "watchdog", p.m.over; assert bytes(p.m.flash) == old; p.fine()
    p = Person(firmware(), Card(fatimage.make(64, {}))).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.choose("Back to the original"); p.expects("No copy found"); p.fine(); print("the whole circle: copy, card, installed, and back to exactly the original")


class Rom:
    """the boot ROM while it waits on USB: what tools/rescue.py talks to (docs/hardware/boot-rom.md)"""
    def __init__(self, m): self.m, self.steps = m, []
    def close(self): pass

    def send(self, c, direction, data=b"", n=0):
        m, (number, at) = self.m, struct.unpack_from(">HI", c)
        if number == 0xF0F0: return struct.pack(">H", sum(c[2:9]) ^ 0x4750)
        if number in (0xFF6D, 0xFF68, 0xFF69, 0xFF62): self.steps.append(number)
        if number in (0xFF28, 0xFF2A) and at < 0x800000: assert self.steps[-4:] == [0xFF6D, 0xFF68, 0xFF69, 0xFF62], "the RAM is off, and the tool touches it"
        if number == 0xFF28 and at >= rescue.WINDOW: m.part(Flash).connected(); return bytes(m.flash[at - rescue.WINDOW:][:n]) if m.part(Flash).open else b"\xFF" * n          # nobody answers: all ones
        if number == 0xFF28: return m.read(at, n)
        if number == 0xFF2A: m.write(at, data)
        if number == 0xFD28: return m.read(at, 4)[::-1] if at >> 24 == 0xF8 else struct.pack(">I", m.parts[at & 0xFFFF0000].read(at & 0xFFFF))
        if number == 0xFD2A: m.parts[at & 0xFFFF0000].write(at & 0xFFFF, *struct.unpack(">I", data))
        if number == 0xFFFF: cause = m.read(0xF840001C, 4); m.over = None; m._start(at); m.write(0xF840001C, cause)
        return b""


def tool(m, new, *options):
    """tools/rescue.py at a camera that waits in the rescue mode: (what it says, the file that it has saved). Whoever holds a pin of the flash chip lets it go when the tool says so"""
    here = os.getcwd(); argv = sys.argv; out = io.StringIO(); flash = m.part(Flash)
    def sleep(seconds): assert "let it go now" in out.getvalue(); flash.held = False
    rescue.find = lambda seconds, sorry=None: rescue.Camera(Rom(m)); rescue.time = types.SimpleNamespace(monotonic=time.monotonic, sleep=sleep)
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d); open("veedpack.bin", "wb").write(new); sys.argv = ["rescue.py", *(options or ["veedpack.bin"])]
        try:
            with contextlib.redirect_stdout(out): rescue.main()
            return out.getvalue(), os.path.exists("original-firmware.bin") and open("original-firmware.bin", "rb").read()
        finally: os.chdir(here); sys.argv = argv


def usb():
    """the first installation from a PC while the original is still in the chip: it is saved before anything else happens, by the tool and by the recovery"""
    old, new = original(), firmware(); p = Person(old, Card(bytearray(fatimage.make(64, {"veedpack.bin": new})))); m = p.m; m.usb = 1
    m.flash_asleep = True; m.boot(); assert m.over == "usb"; said, saved = tool(m, new, "--save", "original-firmware.bin"); assert saved == old and "let it go" not in said; print("tools/rescue.py: wakes a chip that sleeps and saves it")
    m.boot(held=True); assert m.over == "usb"; said, saved = tool(m, new); assert saved == old and "do not give it to others" in said and "let it go" in said; print("tools/rescue.py: has saved the original first")
    p.expects("Another firmware is in the chip", 6000); assert m.light(); p.press("OK"); p.expects("Save the chip", 2000, "BLACK"); p.choose("Install from card"); p.expects("VeedPack " + make.VERSION); p.press("OK")
    p.expects("Save the old one first"); p.choose("Cancel"); p.expects("VeedPack " + make.VERSION); assert bytes(m.flash) == old; p.press("OK"); p.expects("Save the old one first"); p.choose("Save"); p.expects("Saved", 90000); assert fatimage.read(m.card.image)["ORIGINAL-FIRMWARE.BIN"] == old and bytes(m.flash) == old; print("recovery: has saved it to the card, too, and not one byte of the chip has changed")
    p.press("OK"); p.expects("Install VeedPack?"); p.choose("Cancel"); m.boot(held=True); tool(m, new); p.expects("Another firmware is in the chip", 6000); p.press("OK"); p.choose("Install from card"); p.choose("VeedPack " + make.VERSION); p.choose("Save"); p.expects("Saved", 90000)
    assert not [n for n in fatimage.read(m.card.image) if "-2" in n], "the same copy twice"; print("recovery: started once more, it finds the copy on the card, compares it, and does not make a second one")
    p.press("OK"); p.expects("Install VeedPack?"); p.choose("Install"); p.expects("Done", 120000); assert bytes(m.flash) == new.ljust(SIZE, b"\xFF"); p.press("OK"); m.run(1500); assert m.over == "watchdog", m.over; p.fine()
    m.flash_asleep = True; m.boot(); assert m.over == "usb"; said, _ = tool(m, new, "--restart"); assert "restarts." in said; m.run(3000); assert m.over == "watchdog", m.over
    p.switch_on(); p.expects("Camera", 6000, "BLACK"); p.fine(); print("installed over USB: VeedPack starts from the chip, also after --restart with a chip that sleeps")


def power():
    """the power fails while an update is being installed"""
    old, new = firmware(), firmware("0.1.1-test"); card = fatimage.make(64, {"new.bin": new}); random.seed(int(os.environ.get("SEED", 1)))
    for n in range(4):
        p = Person(old, Card(bytearray(card))).switch_on(); p.expects("Camera", 6000, "BLACK"); p.choose("Settings"); p.choose("Update"); p.expects("VeedPack 0.1.1-test"); p.press("OK"); p.choose("Install")
        p.m.run(random.randrange(100, 5000)); p = Person(bytes(p.m.flash)).switch_on(); assert p.sees("VeedPack " + make.VERSION, 6000) or p.sees("VeedPack 0.1.1-test", 100); p.fine()
    print("power failure while installing: %d times, the camera always starts" % (n + 1))


PARTS = {f.__name__: f for f in (pages, quick, first, prepared, update, recovery, broken, foreign, usb, power)}
if __name__ == "__main__":
    if len(sys.argv) > 1: PARTS[sys.argv[1]]()
    else:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool: sys.exit(max(pool.map(lambda n: subprocess.run([sys.executable, "-u", __file__, n]).returncode, PARTS)))
