#!/usr/bin/env python3
"""Draws fonts and symbols and writes them to src/ui/assets.c (needs Pillow 10.1 or newer).

    python tools/make_assets.py [PREVIEW.png]

The letters come from Aileron by Sora Sagano, which is in the public domain (CC0) and built into
Pillow. The symbols are drawn below. Every dot has 4 bits of coverage, so edges look smooth."""
import os, sys
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = (("small", 13, 0.25), ("medium", 17, 0.35), ("large", 27, 0.7))                        # name, pixels, extra weight
TEXT = "".join(map(chr, range(32, 127))) + "\u00b7\u00b0"                                      # \x7F and \x80 in our strings
TIMES, DIVIDE = "\u00d7", "\u00f7"                                                              # \x81, \x82, not in the font: drawn here
NUMBERS = "./0123456789:"                                                                       # large ones for clocks, all digits equally wide
UP = 8                                                                                          # drawn larger, then reduced


def cover(im):
    """4 bit coverage, cut to the used part: (x, y, w, h, bytes)"""
    box = im.point(lambda v: 255 if v > 7 else 0).getbbox()
    if not box:
        return 0, 0, 0, 0, b""
    im = im.crop(box)
    px, out = im.load(), bytearray()
    for y in range(im.height):
        row = [min(15, (px[x, y] + 8) // 17) for x in range(im.width)] + [0]
        out += bytes(row[x] << 4 | row[x + 1] for x in range(0, im.width, 2))
    return box[0], box[1], im.width, im.height, bytes(out)


def letters(size, weight, chars):
    f = ImageFont.load_default(size * UP)
    up, down = f.getmetrics()
    out = []
    for c in chars:
        if c == TIMES:
            n = round(size * 0.38)
            im, w = Image.new("L", (n * UP, n * UP)), max(1.1, size / 13 + weight / 2) * UP
            for a in ((0, 0, n * UP, n * UP), (0, n * UP, n * UP, 0)):
                ImageDraw.Draw(im).line(a, fill=255, width=round(w))
            x, y, bw, bh, data = cover(im.resize((n, n), Image.BOX))
            out.append((c, n + 3, x + 1, y + round(size * 0.98) - n, bw, bh, data))
            continue
        if c == DIVIDE:
            n, t = round(size * 0.44), max(1.2, size / 11 + weight / 2) * UP
            im = Image.new("L", (n * UP, n * UP)); d = ImageDraw.Draw(im); mid = n * UP / 2
            d.rectangle((0, mid - t / 2, n * UP, mid + t / 2), fill=255)
            for cy in (t * 0.7, n * UP - t * 0.7): d.ellipse((mid - t * 0.7, cy - t * 0.7, mid + t * 0.7, cy + t * 0.7), fill=255)
            x, y, bw, bh, data = cover(im.resize((n, n), Image.BOX))
            out.append((c, n + 3, x + 1, y + round(size * 0.98) - n + round(size * 0.04), bw, bh, data))
            continue
        w = f.getlength(c)
        im = Image.new("L", (int(w) + 8 * UP, up + down + 4 * UP))
        ImageDraw.Draw(im).text((2 * UP, UP), c, font=f, fill=255, stroke_width=round(weight * UP / 2), stroke_fill=255)
        x, y, bw, bh, data = cover(im.resize((im.width // UP, im.height // UP), Image.BOX))
        out.append((c, round(w / UP + weight * 0.6), x - 2, y - 1, bw, bh, data))
    return out, round((up + down) / UP)


def equal_digits(glyphs):
    wide = max(g[1] for g in glyphs if g[0].isdigit())
    return [(c, wide, x + (wide - adv) // 2, y, w, h, b) if c.isdigit() else (c, adv, x, y, w, h, b) for c, adv, x, y, w, h, b in glyphs]


def wordmark(size, weight):
    f = ImageFont.load_default(size * UP)
    im = Image.new("L", (int(f.getlength("VeedPack")) + 8 * UP, sum(f.getmetrics()) + 4 * UP))
    ImageDraw.Draw(im).text((4 * UP, UP), "VeedPack", font=f, fill=255, stroke_width=round(weight * UP / 2), stroke_fill=255)
    x, y, w, h, data = cover(im.resize((im.width // UP, im.height // UP), Image.BOX))
    return "wordmark", w, 0, 0, w, h, data


def symbol(draw, w, h):
    im = Image.new("L", (w * UP, h * UP))
    draw(ImageDraw.Draw(im), lambda *v: tuple(a * UP for a in v))
    return cover(im.resize((w, h), Image.BOX))


def camera(d, s):
    d.rounded_rectangle(s(0, 3, 18, 14), 2.5 * UP, fill=255); d.polygon(s(5, 3, 7, 0.5, 11, 0.5, 13, 3), fill=255)
    d.ellipse(s(5.2, 4.7, 12.8, 12.3), fill=0); d.ellipse(s(7, 6.5, 11, 10.5), fill=255)
def video(d, s):
    d.rounded_rectangle(s(0, 2, 12, 13), 2.5 * UP, fill=255); d.polygon(s(13, 6, 18, 2.6, 18, 12.4, 13, 9), fill=255)
def card(d, s):
    d.polygon(s(0, 4, 4, 0, 11, 0, 11, 14, 0, 14), fill=255)
    for x in (4, 6.3, 8.6): d.rectangle(s(x, 1.8, x + 1.1, 5), fill=0)
def lamp(d, s):
    d.rounded_rectangle(s(0, 4, 9, 12), 2 * UP, fill=255); d.polygon(s(10, 6.5, 18, 1.5, 18, 14.5, 10, 9.5), fill=150)
def mic(d, s):
    d.rounded_rectangle(s(3, 0, 8, 9), 2.5 * UP, fill=255); d.arc(s(0.6, 2.6, 10.4, 12), 0, 180, fill=255, width=int(1.4 * UP)); d.rectangle(s(4.8, 11.5, 6.2, 14.5), fill=255)
def left(d, s): d.polygon(s(7, 0, 7, 12, 0, 6), fill=255)
def right(d, s): d.polygon(s(0, 0, 0, 12, 7, 6), fill=255)
def dot(d, s): d.ellipse(s(0.5, 0.5, 9.5, 9.5), fill=255)
def lock(d, s):
    d.rounded_rectangle(s(0, 6, 11, 14), 1.5 * UP, fill=255); d.arc(s(1.8, 0.4, 9.2, 11), 180, 360, fill=255, width=int(1.7 * UP))
SYMBOLS = (("camera", camera, 18, 15), ("video", video, 18, 15), ("card", card, 12, 15), ("lamp", lamp, 18, 16), ("mic", mic, 11, 15),
           ("left", left, 7, 12), ("right", right, 7, 12), ("dot", dot, 10, 10), ("lock", lock, 11, 14))


def comment(name):
    return "" if name in ("\\", "/", "*", " ") or len(name) == 1 and ord(name) > 126 else "  /* %s */" % name


def main():
    """every font has its own list of glyphs and its own dots, so that a program contains only what it uses"""
    small, medium, large = (letters(size, weight, TEXT + TIMES + DIVIDE) for _, size, weight in SIZES)
    numbers, line = letters(66, 1.2, NUMBERS)
    numbers = [(c, adv, x, y, 0, 0, b"") if c == "/" else (c, adv, x, y, w, h, b) for c, adv, x, y, w, h, b in equal_digits(numbers)]   # the slash only fills the gap between . and 0
    symbols = [(name, w + 2, *symbol(f, w, h)) for name, f, w, h in SYMBOLS]
    fonts = [("small", *small, 32), ("medium", *medium, 32), ("large", *large, 32), ("numbers", numbers, line, ord(NUMBERS[0])), ("symbols", symbols, 16, 0), ("wordmark", [wordmark(50, 2.4)], 60, 0)]
    out = ['/* Fonts and symbols of VeedPack. Made by tools/make_assets.py, do not edit.', ' * Letters: Aileron by Sora Sagano, public domain (CC0). */', '#include "gfx.h"']
    for name, glyphs, line, first in fonts:
        data = bytearray(); out += ["", "static const struct glyph %s_glyphs[] = {" % name]
        for c, adv, x, y, w, h, b in glyphs: out.append("    { %d, %d, %d, %d, %d, %d }," % (len(data), adv, x, y, w, h) + comment(c)); data += b
        out += ["};", "static const u8 %s_dots[] = {" % name, *("    " + ",".join(map(str, data[i:i + 32])) + "," for i in range(0, len(data), 32)), "};",
                "const struct font font_%s = { %s_glyphs, %s_dots, %d, %d, %d };" % (name, name, name, first, len(glyphs), line)]
        print("%-9s %3d glyphs, %5d bytes of dots, line height %d" % (name, len(glyphs), len(data), line))
    with open(os.path.join(ROOT, "src", "ui", "assets.c"), "w", encoding="utf-8", newline="\n") as f: f.write("\n".join(out) + "\n")
    if len(sys.argv) > 1:
        im = Image.new("L", (900, 520))
        y = 4
        for name, glyphs, line, _ in fonts:
            x = 4
            for g in glyphs:
                adv, gx, gy, w, h, b = g[1:]
                if x + adv > 890: x, y = 4, y + line
                for j in range(h):
                    for i in range(w):
                        v = b[j * ((w + 1) // 2) + i // 2]
                        im.putpixel((min(899, x + gx + i if x + gx + i >= 0 else 0), y + gy + j), (v >> 4 if i % 2 == 0 else v & 15) * 17)
                x += adv
            y += line + 6
        im.save(sys.argv[1])


if __name__ == "__main__":
    main()
