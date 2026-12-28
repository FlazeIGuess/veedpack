"""Somebody who presses keys without looking: does anything crash, hang or do what the real parts would not accept? The complete firmware in the model of the camera, with a card full of things.

    python tests/test_monkey.py [SEED [MINUTES [FOLDER]]]       default: 1, one minute of the camera's time; with a folder: a picture of what was seen last goes there if something is wrong

The same seed always presses the same keys, so a mistake can be repeated."""
import io, random, sys
SEED, MINUTES, PLACE = int((sys.argv + ["1"])[1]) if len(sys.argv) > 1 else 1, float(sys.argv[2]) if len(sys.argv) > 2 else 1, sys.argv[3] if len(sys.argv) > 3 else None
sys.argv[1:] = ["monkey %d" % SEED] + [PLACE] * bool(PLACE)
from test_media import *

KEYS = {"OK": 30, "RIGHT": 25, "LEFT": 10, "POWER": 14, "SHUTTER": 13, "PROJECTOR": 8}
CRASHES = 0x7FF008


def jpeg(w, h, **how):
    d = io.BytesIO(); y, x = np.mgrid[:h, :w]; Image.fromarray(np.stack([x * 255 // w, y * 255 // h, (x ^ y) & 255], -1).astype(np.uint8)).save(d, "JPEG", **how); return d.getvalue()


def things():
    photo = jpeg(960, 720)
    return {"DCIM/100VEED/VEED0001.JPG": photo, "DCIM/100VEED/VEED0002.JPG": photo[:20000], "DCIM/101OTHER/IMG_0001.JPG": jpeg(1080, 1920, subsampling=0), "DCIM/101OTHER/IMG_0002.JPG": jpeg(1600, 1200, progressive=True),
            "DCIM/101OTHER/IMG_0003.JPG": b"no photo at all", "MUSIC/HIGH.WAV": wav(880, 6), "MUSIC/LOW.WAV": wav(440, 4, 22050, 1), "MUSIC/BROKEN.MP3": random.Random(1).randbytes(30000), "readme.txt": b"hello"}


def alive(p):
    """leads POWER back to the first page, wherever the camera is?"""
    for _ in range(25):
        if p.m.over: return
        if p.sees("VeedPack " + make.VERSION, 200) or any(p.sees(w, 50, "BLACK") for w in ("Camera", "Video", "Album", "Extras", "Tools", "Settings")): return
        p.press("POWER"); p.m.run(300)
    raise AssertionError("POWER does not lead back to the first page")


def main():
    r = random.Random(SEED); p = ready(things()); m = p.m; pressed, ends, begin = [], {}, m.ms
    try:
        while m.ms - begin < MINUTES * 60000:
            k, ms, after = r.choices(list(KEYS), KEYS.values())[0], r.choice((40, 60, 60, 120, 120, 900)), r.choice((20, 60, 200, 500, 1500)); pressed.append("%.0f %s%s" % (m.ms, k, " long" * (ms > 500))); m.press(k, ms=ms, after=after)
            if len(pressed) % 40 == 0: alive(p)
            p.fine(); assert not m.r32(CRASHES) or m.r32(0x7FF000) != 0x56504B31, "it has crashed"
            if m.over: ends[m.over] = ends.get(m.over, 0) + 1; pressed.append("-- " + m.over); m.usb = 0; p.restart() if m.over == "watchdog" else p.switch_on(); assert p.sees("Camera", 8000, "BLACK") or p.sees("960 x 720", 3000), "it does not start again after " + pressed[-1]
        alive(p); p.fine()
    except Exception: print("seed %d, the last keys: %s\n%s" % (SEED, ", ".join(pressed[-25:]), p.log()[-1500:])); p.shot("seed %d" % SEED); raise
    if not m.over: files(p)                                                                             # is the file system still in order?
    print("seed %d: %d keys in %.1f minutes, nothing wrong. Ends: %s" % (SEED, sum(not x.startswith("--") for x in pressed), (m.ms - begin) / 60000, ends or "none"))


if __name__ == "__main__": main()
