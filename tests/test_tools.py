"""The calculator against the decimal numbers of Python, the calendar against the calendar of Python"""
import datetime, os, random, shutil, subprocess, sys, tempfile
from decimal import Decimal, ROUND_HALF_UP, getcontext
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from machine import Machine, Block
getcontext().prec = 40
FLAGS = "--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft -Os -ffreestanding -fno-builtin -Wall -Wextra -Werror".split()
LINK = "ENTRY(start) SECTIONS { . = 0; .text : { *(.text.start) *(.text*) *(.rodata*) } .data : { *(.data*) *(.bss*) } /DISCARD/ : { *(.ARM.*) *(.comment) } }"


def build():
    d = tempfile.mkdtemp(); at = lambda n: os.path.join(d, n)
    with open(at("t.ld"), "w") as f: f.write(LINK)
    for s in ("tests/tools_test.c", "src/kernel/fast.S"): subprocess.run(["clang", *FLAGS, "-c", os.path.join(HERE, "..", s), "-o", at(os.path.basename(s) + ".o")], check=True)
    subprocess.run([shutil.which("ld.lld"), "-T", at("t.ld"), at("tools_test.c.o"), at("fast.S.o"), "-o", at("t.elf")], check=True)
    subprocess.run(["llvm-objcopy", "-O", "binary", at("t.elf"), at("t.bin")], check=True)
    with open(at("t.bin"), "rb") as f: image = f.read()
    shutil.rmtree(d); return image


class Mail(Block):
    base = 0xC0290000
    def __init__(self, m): super().__init__(m); self.orders = []; self.answers = []
    def read(self, o): return self.orders.pop(0) if self.orders else 0
    def write(self, o, v): self.answers.append(v)


def run(orders):
    m = Machine(IMAGE, blocks=[Mail]); b = m.part(Mail); b.orders = list(orders)
    while b.orders: m.run(50)
    m.run(1); return b.answers


class Model:
    """what a person expects from a calculator with 9 digits"""
    def __init__(self): self.shown, self.first, self.op, self.typed, self.error = Decimal(0), Decimal(0), "", None, False

    def fit(self, v):
        for places in range(8, -1, -1):
            r = v.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
            if abs(int(r.scaleb(places))) < 10 ** 9: return r
        self.error = True; return Decimal(0)

    def work(self, a, op, b):
        if op == "/" and b == 0: self.error = True; return a
        return self.fit({"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "/": lambda: a / b, "": lambda: b}[op]())

    def key(self, c):
        if self.error and c != "C": return
        if c in "0123456789.":
            if self.typed is None: self.typed = ""
            if c == "." and "." in self.typed: return
            digits = self.typed.replace(".", "").lstrip("0-")
            if c != "." and (len(digits) >= 9 or ("." in self.typed and len(self.typed.split(".")[1]) >= 8)): return
            self.typed += c; self.shown = Decimal(self.typed.rstrip(".") or "0") if self.typed != "." else Decimal(0); return
        if c == "C": self.__init__(); return
        if c == "%":
            v = self.shown
            if self.op in ("+", "-") and self.op: v = self.fit(v * self.first)
            if not self.error: self.shown = self.fit(v / 100)
            self.typed = None; return
        if self.op and (self.typed is not None or c == "="): self.shown = self.work(self.first, self.op, self.shown)
        self.first = self.shown; self.op = "" if c == "=" else c; self.typed = None

    def text(self):
        if self.error: return "!"
        s = format(self.shown.normalize(), "f"); return "0" if s in ("-0", "0") else s


def test_calculator():
    r = random.Random(1); orders, expected, typed = [], [], []
    def play(keys):
        m = Model(); orders.append(1 << 24 | ord("C"))
        for i, c in enumerate(keys):
            orders.append(1 << 24 | ord(c)); m.key(c)
            if c not in "0123456789.": orders.append(2 << 24); expected.append(m.text()); typed.append(keys[:i + 1])
    for k in ("0.1+0.2=", "1/3=*3=", "999999999+1=", "5/0=", "50+10%=", "50*10%=", "200-15%=", "2*3+4=", "7+=", "12.50*3=", "0.00000001*0.1=", "1234567890=", "100/7=", "8-9="): play(k)
    for _ in range(1500):
        k = ""
        for _ in range(r.randint(1, 5)):
            n = "".join(r.choice("0123456789") for _ in range(r.choice((1, 2, 3, 5, 9)))); k += n if r.random() < 0.5 else n[:len(n) // 2] + "." + n[len(n) // 2:]
            if r.random() < 0.1: k += "%"
            k += r.choice("+-*/=")
        play(k + "=")
    got = "".join(map(chr, run(orders))).split("\0")[:-1]; got = ["0" if g == "-0" else g.rstrip("0").rstrip(".") if "." in g else g for g in got]
    bad = [(t, e, g) for t, e, g in zip(typed, expected, got) if e != g]
    assert len(got) == len(expected) and not bad, (len(bad), bad[:8])
    print("calculator: %d results are the same as in Python" % len(got)); return dict(zip(typed, got))


def test_calendar():
    orders, expected = [], []
    d = datetime.date(2000, 1, 1)
    while d.year < 2100: orders.append(3 << 24 | (d.year - 2000) << 16 | d.month << 8 | d.day); expected.append(d.weekday()); d += datetime.timedelta(1)
    for y in range(100):
        for mo in range(1, 13): orders.append(4 << 24 | y << 16 | mo << 8); expected.append(((datetime.date(2000 + y + mo // 12, mo % 12 + 1, 1)) - datetime.date(2000 + y, mo, 1)).days)
    assert run(orders) == expected; print("calendar: %d days and 1200 months are right" % (len(expected) - 1200))


if __name__ == "__main__":
    IMAGE = build(); test_calendar(); r = test_calculator()
    for k in ("0.1+0.2=", "1/3=*3=", "50+10%=", "100/7=", "5/0="): print("   ", k, r[k])
