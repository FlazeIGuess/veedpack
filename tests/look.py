"""Reads what is written on the screen, so that tests can look for words instead of dots and survive a new layout.

    from look import find
    find(m.dots(), "Settings")                  # (x, y, colour, font) or None
    find(m.dots(), "Settings", colour="BLACK")  # black on the white bar: the chosen line"""
import os, re

HERE = os.path.dirname(os.path.abspath(__file__))
COLOURS = {"WHITE": 0xFFFF, "BLACK": 0, "AMBER": 0xFE08, "ORANGE": 0xFBC5, "RED": 0xDA05}
_fonts, _shapes = {}, {}


def fonts():
    """the fonts of the firmware: name -> (glyphs, dots)"""
    if not _fonts:
        with open(os.path.join(HERE, "..", "src", "ui", "assets.c"), encoding="utf-8") as f: source = f.read()
        numbers = lambda kind, name: [int(n, 0) for n in re.findall(r"-?\b(?:0x[0-9A-Fa-f]+|\d+)\b", re.sub(r"/\*.*?\*/", "", re.search(r"static const %s %s_%s\[\] = \{(.*?)\n\};" % (kind[0], name, kind[1]), source, re.S)[1]))]
        for name in ("small", "medium", "large"):
            g = numbers(("struct glyph", "glyphs"), name); _fonts[name] = [tuple(g[i:i + 6]) for i in range(0, len(g), 6)], bytes(numbers(("u8", "dots"), name))
    return _fonts


def shape(words, font):
    """the dots of a text: list of (y, pattern for one row) and its left edge; the row that says most comes first"""
    if (words, font) not in _shapes:
        glyphs, dots = fonts()[font]; rows, x = {}, 0
        for c in words:
            at, advance, gx, gy, w, h = glyphs[ord(c) - 32]
            for j in range(h):
                for i in range(w):
                    a = dots[at + j * ((w + 1) // 2) + i // 2]; a = a & 15 if i & 1 else a >> 4
                    if a: rows.setdefault(gy + j, {})[x + gx + i] = max(a, rows.get(gy + j, {}).get(x + gx + i, 0))
            x += advance
        left = min(min(r) for r in rows.values()); right = max(max(r) for r in rows.values())
        lines = sorted(rows, key=lambda y: -sum(a == 15 for a in rows[y].values()))
        _shapes[words, font] = left, [(y, re.compile(b"".join({None: b"0", 15: b"1"}.get(rows[y].get(i), b".") for i in range(left, right + 1)))) for y in lines]
    return _shapes[words, font]


def find(dots, words, colour=None, font=None):
    """dots: 240 rows of 320 dots, RGB565, two bytes each, low byte first"""
    for c in [colour] if colour else COLOURS:
        dot = COLOURS[c].to_bytes(2, "little"); rows = [bytes(49 if r[i:i + 2] == dot else 48 for i in range(0, 640, 2)) for r in dots]
        for f in [font] if font else ("large", "medium", "small"):
            left, lines = shape(words, f); top, first = lines[0]
            for y in range(240 - top):
                for hit in first.finditer(rows[y + top]):
                    if all(y + t < 240 and p.match(rows[y + t], hit.start()) for t, p in lines[1:]): return hit.start() - left, y, c, f
    return None
