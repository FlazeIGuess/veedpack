"""An artificial scene for testing picture effects: a person waving in a room, RGB565, 320 x 240."""
import math, os, struct
from PIL import Image, ImageDraw, ImageFilter

W, H, K = 320, 240, 3


def picture(t):
    """t in seconds"""
    im = Image.new("RGB", (W * K, H * K))
    d = ImageDraw.Draw(im)
    for y in range(H * K):                                  # wall and floor
        f = y / (H * K)
        c = (150 - 50 * f, 130 - 40 * f, 120 - 30 * f) if f < 0.72 else (110 - 40 * f, 80 - 30 * f, 60 - 20 * f)
        d.line((0, y, W * K, y), fill=tuple(int(v) for v in c))
    def r(x0, y0, x1, y1, fill): d.rectangle((x0 * K, y0 * K, x1 * K, y1 * K), fill=fill)
    def e(x, y, a, b, fill): d.ellipse(((x - a) * K, (y - b) * K, (x + a) * K, (y + b) * K), fill=fill)
    def limb(pts, w, fill):
        d.line([(x * K, y * K) for x, y in pts], fill=fill, width=w * K, joint="curve")
        for x, y in pts:
            e(x, y, w / 2, w / 2, fill)
    r(18, 24, 88, 96, (235, 235, 225)), r(22, 28, 84, 92, (120, 175, 225))           # window
    r(51, 28, 54, 92, (235, 235, 225)), e(70, 44, 9, 9, (255, 240, 170))
    r(248, 60, 300, 172, (96, 62, 40))                                                 # shelf with books
    for i, c in enumerate(((200, 60, 50), (60, 130, 90), (230, 180, 60), (70, 90, 170), (180, 90, 150))):
        r(252 + i * 9, 72, 259 + i * 9, 108, c), r(252 + i * 9, 122, 259 + i * 9, 160, c[::-1])
    s = math.sin(t * 2.2) * 8
    x = 165 + s
    limb([(x - 12, 170), (x - 16, 236)], 17, (50, 60, 95)), limb([(x + 12, 170), (x + 17, 236)], 17, (45, 55, 88))
    d.rounded_rectangle(((x - 28) * K, 96 * K, (x + 28) * K, 178 * K), 12 * K, fill=(205, 60, 60))
    a = math.sin(t * 6) * 0.5
    limb([(x + 24, 106), (x + 50, 92), (x + 50 + 28 * math.sin(a), 92 - 34 * math.cos(a))], 13, (215, 70, 66))
    e(x + 50 + 31 * math.sin(a), 92 - 40 * math.cos(a), 8, 8, (232, 184, 150))
    limb([(x - 24, 106), (x - 40, 134), (x - 34, 160)], 13, (190, 52, 54)), e(x - 34, 165, 7, 7, (228, 180, 146))
    e(x, 70, 22, 26, (236, 190, 156)), d.pieslice(((x - 24) * K, 40 * K, (x + 24) * K, 92 * K), 180, 360, fill=(70, 44, 30))
    e(x - 8, 70, 3, 3, (30, 30, 40)), e(x + 8, 70, 3, 3, (30, 30, 40))
    d.arc(((x - 10) * K, 70 * K, (x + 10) * K, 86 * K), 20, 160, fill=(150, 60, 60), width=2 * K)
    return im.resize((W, H), Image.LANCZOS)


def to565(im):
    return struct.pack("<%dH" % (im.width * im.height), *((r >> 3) << 11 | (g >> 2) << 5 | b >> 3 for r, g, b in im.convert("RGB").getdata()))


def frame(n, fps=20):
    """picture number n as RGB565, kept in the build folder"""
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", "scene%d" % fps)
    p = os.path.join(d, "%03d.raw" % n)
    if not os.path.isfile(p):
        os.makedirs(d, exist_ok=True)
        data = to565(picture(n / fps))
        with open(p + str(os.getpid()), "wb") as f:
            f.write(data)
        os.replace(p + str(os.getpid()), p)
    with open(p, "rb") as f:
        return f.read()


def from565(raw, w=W, h=H):
    im = Image.new("RGB", (w, h))
    im.putdata([((p >> 11) * 255 // 31, (p >> 5 & 63) * 255 // 63, (p & 31) * 255 // 31) for p in struct.unpack("<%dH" % (w * h), raw)])
    return im
