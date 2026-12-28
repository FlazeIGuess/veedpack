"""Photos, films, music and programs with the complete firmware in the model of the camera. Everything that arrives on the memory card is checked on the PC.

    python tests/test_media.py [PART [FOLDER]]      without a part: all of them; with a folder: pictures of what was seen go there"""
import io, os, re, struct, subprocess, sys, tempfile, zipfile
import numpy as np
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE]
from test_system import *
from parts_sound import Speaker
import test_avi

BARS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255)]              # in front of the lens of the model, parts_camera.py


def ready(files=(), chip=None, mb=64, card=Card):
    p = Person(chip or firmware(), card and card(fatimage.make(mb, dict(files)))).switch_on(); p.expects("Camera", 6000, "BLACK"); return p


def settings(p, lines):
    """opens the settings, presses RIGHT in every line until the value is there, goes back"""
    p.choose("Settings")
    for name, value in lines.items():
        p.choose(name, 20)
        for _ in range(12):
            if p.sees(value, 300, "BLACK"): break
            p.press("RIGHT")
        else: raise AssertionError("no value %r for %r" % (value, name))
        p.press("OK")
    p.press("POWER"); p.expects("Settings", 4000, "BLACK")                                  # the line of the first page, not the title of this one


def files(p): return {k.upper(): v for k, v in fatimage.read(p.m.card.image).items() if v is not None}          # without the folders; also looks for mistakes in the file system


def bars(im, x=.05, step=.14, y=(.65, .85), which=range(6)):
    """are the coloured bars where they belong? x, step: of the width of the picture"""
    im = im.convert("RGB"); w, h = im.size
    for i in which:
        got = np.asarray(im.crop((int(w * (x + i * step)), int(h * y[0]), int(w * (x + i * step + step / 3)), int(h * y[1])))).reshape(-1, 3).mean(0); assert np.abs(got - BARS[i]).max() < 60, (i, BARS[i], got.round().tolist())


def wide(im): bars(im, .162, .1047)                         # the same in a picture of the whole width of the sensor


def photo():
    p = ready(); p.choose("Camera"); p.m.run(1500); p.expects("960 x 720"); p.press("SHUTTER"); p.expects("VEED0001.JPG", 4000); p.m.run(500)
    d = files(p)["DCIM/100VEED/VEED0001.JPG"]; im = Image.open(io.BytesIO(d)); im.load(); assert im.size == (960, 720); bars(im); e = im.getexif(); assert e[271] == "VeedPack" and len(e[306]) == 19, dict(e)
    print("photo: %d x %d, %d bytes, colours right, %s" % (*im.size, len(d), e[306]))
    p.press("RIGHT"); p.m.run(600); p.expects("320 x 240"); p.press("SHUTTER"); p.expects("VEED0002.JPG", 4000); p.m.run(500); im = Image.open(io.BytesIO(files(p)["DCIM/100VEED/VEED0002.JPG"])); im.load(); assert im.size == (320, 240), im.size; print("photo with an effect: %d x %d, as many dots as the screen has" % im.size)
    p.press("POWER"); p.choose("Album"); p.m.run(1500); p.expects("320 x 240"); shown = p.m.screen().convert("RGB"); p.shot("album"); far = np.abs(np.asarray(shown, dtype=int)[40:200] - np.asarray(im.convert("RGB").resize((320, 240), Image.BOX), dtype=int)[40:200]).mean(); assert far < 14, far
    p.press("LEFT"); p.m.run(1500); p.expects("960 x 720"); p.shot("album, the first photo"); bars(p.m.screen().crop((0, 0, 320, 240))); print("album: shows the newest one first, then the one before")
    p.press("OK"); p.choose("Protect"); p.m.run(500); p.press("OK"); p.choose("Delete"); p.expects("It is protected"); p.press("OK"); p.m.run(300); assert sorted(files(p)) == ["DCIM/100VEED/VEED0001.JPG", "DCIM/100VEED/VEED0002.JPG"], sorted(files(p))
    p.press("RIGHT"); p.m.run(500); p.press("OK"); p.choose("Delete"); p.expects("Delete this photo?"); p.choose("Delete"); p.m.run(1000); assert list(files(p)) == ["DCIM/100VEED/VEED0001.JPG"], list(files(p)); print("album: protects and deletes")
    p.press("POWER", "POWER"); p.fine()


def last_photo(p): f = files(p); im = Image.open(io.BytesIO(f[max(n for n in f if n.endswith(".JPG"))])); im.load(); return im


def sizes():
    """16:9, zoom, self-timer, several photos with one press"""
    p = ready(); settings(p, {"Photo": "1280 x 720"}); p.choose("Camera"); p.m.run(1500); p.press("SHUTTER"); p.expects("VEED0001.JPG", 4000); p.m.run(500); im = last_photo(p); assert im.size == (1280, 720), im.size; wide(im)
    p.press("OK"); p.choose("Zoom"); p.press("RIGHT", "RIGHT"); p.expects("2 x"); p.press("OK", "POWER"); p.m.run(600); p.expects("640 x 360"); p.press("SHUTTER"); p.expects("VEED0002.JPG", 4000); p.m.run(500); im = last_photo(p); assert im.size == (640, 360), im.size
    bars(im, .162 * 2 - .5, .1047 * 2, (.80, .95), (2, 3)); print("photo: 1280 x 720; with zoom 2 x: %d x %d, the middle of it" % im.size); p.press("POWER")
    settings(p, {"Self-timer": "3 s", "Series": "3 photos"}); p.choose("Camera"); p.m.run(1500); p.press("SHUTTER"); t = p.m.ms; p.m.run(1500); p.shot("self-timer"); assert len(files(p)) == 2; p.expects("VEED0003.JPG", 4000); a = p.m.ms - t; p.expects("VEED0005.JPG", 6000); p.m.run(1000)
    assert 2700 < a < 4500 and len(files(p)) == 5, (a, sorted(files(p))); im = last_photo(p); assert im.size == (1280, 720), im.size; print("self-timer 3 s: first photo ready after %.1f s, three with one press, the last one after %.1f s" % (a / 1000, (p.m.ms - t - 1000) / 1000)); p.press("POWER"); p.fine()


def inside():
    """without a card: photos stay in the camera"""
    chip = firmware(); p = ready(chip=chip, card=None); p.choose("Camera"); p.m.run(1500)
    for n in 1, 2: p.press("SHUTTER"); p.expects("VEED000%d.JPG  in the camera" % n, 20000); p.m.run(300)
    p.press("POWER"); p.choose("Video"); p.m.run(1000); p.press("SHUTTER"); p.expects("No memory card", 3000); p.press("POWER"); p.expects("Camera"); p.fine(); now = bytes(p.m.flash); assert now[:0x400000] == chip.ljust(SIZE, b"\xFF")[:0x400000], "the firmware has changed"
    q = Person(now).switch_on(); q.expects("Camera", 6000, "BLACK"); q.choose("Album"); q.m.run(2500); q.shot("photo from the camera"); q.expects("2 / 2"); bars(q.m.screen()); q.press("OK"); q.choose("Delete all"); q.expects("Delete everything?"); q.choose("Delete"); q.expects("Settings", 20000)
    q.choose("Album"); q.expects("Photos and videos that you"); q.fine(); print("without a card: two photos in the camera, still there after switching off, all deleted")


def strange():
    """files from somewhere else, good ones and bad ones"""
    def jpg(size, colour, **how): b = io.BytesIO(); im = Image.new("RGB", size, colour); im.paste((0, 0, 0), (0, 0, size[0] // 8, size[1])); im.save(b, "JPEG", **{"quality": 90, **how}); return b.getvalue()
    red, green, blue, yellow = (200, 40, 40), (40, 160, 60), (60, 70, 200), (210, 190, 60); large = jpg((4000, 3000), green, subsampling="4:2:0")
    good = {"A444.JPG": (jpg((800, 600), red, subsampling="4:4:4"), red), "B422.jpg": (jpg((1024, 768), blue, subsampling="4:2:2"), blue), "Holiday in the mountains 2024.jpeg": (large, green), "D TALL.JPG": (jpg((600, 1200), yellow, subsampling="4:2:0"), yellow)}
    grey = io.BytesIO(); Image.open(io.BytesIO(jpg((1000, 700), (150, 150, 150)))).convert("L").save(grey, "JPEG", quality=90)
    good.update({"J 1080.jpg": (jpg((1080, 1350), yellow, subsampling="4:4:4"), yellow), "K grey.jpg": (grey.getvalue(), (150, 150, 150))})              # the decoder alone cannot do these two
    bad = {"E progressive.jpg": jpg((640, 480), red, progressive=True), "F half.jpg": jpg((640, 480), red)[:300], "G text.jpg": b"this is not a photo" * 20, "H empty.jpg": b"", "I noise.avi": b"RIFF" + os.urandom(3000)}
    p = ready({**{"DCIM/100TEST/" + k: v for k, (v, _) in good.items()}, **{"DCIM/100TEST/" + k: v for k, v in bad.items()}}); p.choose("Album"); order = sorted([*good, *bad], key=str.upper)
    for i, name in reversed(list(enumerate(order))):
        p.expects("%d / %d" % (i + 1, len(order)), 4000); p.m.run(1200); p.shot(name)
        if name in good: got = np.asarray(p.m.screen().crop((150, 60, 190, 180))).reshape(-1, 3).mean(0); assert np.abs(got - good[name][1]).max() < 14, (name, got)
        else: assert p.sees("This file cannot be shown", 100), name
        p.press("LEFT")
    p.press("POWER"); p.expects("Camera"); p.fine(); print("%d photos from somewhere else are shown, up to 4000 x 3000; %d damaged files do no harm" % (len(good), len(bad)))


def shows():
    """slide show and effect show"""
    def one(c): b = io.BytesIO(); Image.new("RGB", (640, 480), c).save(b, "JPEG", quality=90); return b.getvalue()
    def corner(d):
        im = Image.open(io.BytesIO(d)).convert("RGB")
        for x, y in ((0, 0), (0, 400), (460, 150), (300, 350), (150, 20)): im.paste((250, 250, 250), (x, y, x + 60, y + 60))
        b = io.BytesIO(); im.save(b, "JPEG", quality=90); return b.getvalue()
    colours = {"P1.JPG": (200, 40, 40), "P2.JPG": (40, 60, 200)}; p = ready({"DCIM/100TEST/" + k: corner(one(c)) for k, c in colours.items()}); p.choose("Album"); p.m.run(1000); p.press("OK"); p.choose("Slide show"); seen = []
    for _ in range(24): p.m.run(500); c = np.asarray(p.m.screen().crop((100, 60, 220, 160))).reshape(-1, 3).mean(0); seen.append(min(colours, key=lambda k: np.abs(c - colours[k]).max()) if min(np.abs(c - v).max() for v in colours.values()) < 14 else "?")
    changes = sum(a != b for a, b in zip(seen, seen[1:])); assert "?" not in seen[1:] and changes == 2, seen; p.press("POWER"); p.press("OK"); p.choose("Effect show"); p.m.run(1500); p.shot("effect show"); a = p.m.dots(); p.m.run(700); assert p.m.dots() != a, "nothing moves"; p.shot("effect show later")
    p.m.run(5000); p.press("POWER"); p.expects("2 / 2" if p.sees("2 / 2", 500) else "1 / 2"); p.press("POWER"); p.fine(); print("slide show: every 5 s the next photo; effect show moves")


def riff(d):
    """(picture, sound) of a film, simply read from the start to the end"""
    assert d[:4] == b"RIFF" and d[8:12] == b"AVI "; at = 12; pictures, sound, head = [], [], {}
    def walk(at, end):
        while at + 8 <= end:
            k, n = d[at:at + 4], struct.unpack_from("<I", d, at + 4)[0]
            if k == b"LIST": walk(at + 12, at + 8 + n)
            elif k == b"avih": head["us"], head["frames"], head["w"], head["h"] = (struct.unpack_from("<I", d, at + 8 + o)[0] for o in (0, 16, 32, 36))
            elif k == b"strf" and n < 40: head["rate"] = struct.unpack_from("<I", d, at + 12)[0]
            elif k[2:] == b"dc": pictures.append(d[at + 8:at + 8 + n])
            elif k[2:] == b"wb": sound.append(d[at + 8:at + 8 + n])
            at += 8 + n + (n & 1)
    walk(12, min(len(d), 8 + struct.unpack_from("<I", d, 4)[0])); return head, pictures, b"".join(sound)


def look_at(d, seconds, size):
    head, pictures, sound = riff(d); full = [x for x in pictures if x]; assert (head["w"], head["h"]) == size and head["frames"] == len(pictures), (head, len(pictures))
    for x in full[::7] + full[-1:]: im = Image.open(io.BytesIO(x)); im.load(); assert im.size == size
    ms = len(pictures) * head["us"] / 1000; heard = len(sound) / 2 / head["rate"] * 1000 if "rate" in head else 0; assert abs(ms - seconds * 1000) < 700 and (abs(heard - ms) < 150 or not heard), (ms, heard)
    return "%d x %d, %d pictures (%d empty), %.2f s, sound %.2f s, %.1f MB" % (*size, len(pictures), len(pictures) - len(full), ms / 1000, heard / 1000, len(d) / 1e6), full


def film():
    p = ready(mb=128); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); p.m.run(4000); p.shot("recording"); p.press("SHUTTER"); p.expects("Saved, 0:0", 5000); p.m.run(500); d = files(p)["DCIM/100VEED/VEED0001.AVI"]
    text, full = look_at(d, 4.1, (960, 720)); bars(Image.open(io.BytesIO(full[20]))); print("film:", text); empty = text.split("(")[1].split()[0]; assert int(empty) < 4, text
    p.press("RIGHT"); p.m.run(500); p.press("SHUTTER"); p.m.run(2500); p.press("SHUTTER"); p.expects("Saved, 0:0", 5000); p.m.run(500); print("with an effect:", look_at(files(p)["DCIM/100VEED/VEED0002.AVI"], 2.6, (320, 240))[0])
    p.press("POWER"); p.choose("Album"); p.m.run(1500); p.press("LEFT"); p.m.run(1000); p.press("OK"); p.choose("Play"); start = p.m.ms; p.m.run(2500); p.shot("playing"); bars(p.m.screen())
    p.press("OK"); p.m.run(300); still = p.m.dots(); p.m.run(500); assert p.m.dots()[30:200] == still[30:200], "the pause moves"; p.press("OK"); p.m.run(3500); p.shot("after the film"); p.fine(); print("playing: pictures right, pause stands still")


def films():
    """the other sizes, without sound, and a slow card"""
    p = ready(mb=128, card=SlowCard); settings(p, {"Video": "1280 x 720"}); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); p.m.run(3500); p.press("SHUTTER"); p.expects("Saved, 0:0", 6000); p.m.run(500); text, full = look_at(files(p)["DCIM/100VEED/VEED0001.AVI"], 3.6, (1280, 720)); wide(Image.open(io.BytesIO(full[20])))
    assert p.m.card.pauses > 1 and int(text.split("(")[1].split()[0]) < 3, (p.m.card.pauses, text); print("film on a card that stops for a quarter of a second %d times: %s" % (p.m.card.pauses, text)); p.press("POWER")
    settings(p, {"Video": "640 x 480", "Video sound": "off"}); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); p.m.run(1800); p.press("SHUTTER"); p.expects("Saved, 0:0", 6000); p.m.run(500); d = files(p)["DCIM/100VEED/VEED0002.AVI"]; text, full = look_at(d, 1.9, (640, 480)); bars(Image.open(io.BytesIO(full[20]))); assert not riff(d)[2]; print("small and without sound:", text)
    p.press("OK"); p.choose("Zoom"); p.press("RIGHT", "RIGHT", "RIGHT"); p.expects("3 x"); p.press("OK", "POWER"); p.m.run(600); p.expects("320 x 240"); p.press("SHUTTER"); p.m.run(1800); p.press("SHUTTER"); p.expects("Saved, 0:0", 6000); p.m.run(500)
    text, full = look_at(files(p)["DCIM/100VEED/VEED0003.AVI"], 1.9, (320, 240)); p.press("POWER"); p.fine(); print("with zoom 3 x only the dots of the part that is seen:", text)


class SlowCard(Card):
    """like many cheap cards: now and then a write takes a quarter of a second"""
    times = pauses = 0
    @property
    def busy_ms(self): self.times += 1; long = self.times % 30 == 0; self.pauses += long; return 250 if long else 2
    @busy_ms.setter
    def busy_ms(self, v): pass


def full():
    """the card becomes full while a film of noise is being recorded, the hardest picture there is"""
    p = ready({"BIG.BIN": bytes(49 << 20)}); r = np.random.default_rng(1); noise = [r.integers(0, 256, (720, 1280, 3), np.uint8) for _ in range(3)]; p.m.scene = lambda ms: noise[int(ms / 33) % 3]
    settings(p, {"Video": "1280 x 720"}); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); t = p.m.ms; p.expects("The card is full", 25000); seconds = (p.m.ms - t) / 1000; p.m.run(500); d = files(p)["DCIM/100VEED/VEED0001.AVI"]; head, pictures, sound = riff(d); empty = sum(not x for x in pictures)
    assert head["frames"] == len(pictures) and abs(len(pictures) / 25 - len(sound) / 2 / head["rate"]) < .3, (head, len(pictures), len(sound)); print("full card: film of %.1f s, ends by itself after %.1f s; %d of %d pictures empty, %.1f MB, %d KB for a picture" % (len(pictures) / 25, seconds, empty, len(pictures), len(d) / 1e6, len(d) / 1024 / max(1, len(pictures) - empty)))
    p.press("SHUTTER"); p.expects("The card is full", 4000); p.press("POWER"); p.choose("Album"); p.m.run(1500); p.press("OK"); p.choose("Play"); p.m.run(2000); assert not p.m.over; p.press("POWER"); p.press("POWER"); p.fine()


def avi(seconds, fps, picture, hz, rate=22050):
    """a film made on the PC; picture(second) -> image"""
    chunk = lambda k, d: k + struct.pack("<I", len(d)) + d + b"\0" * (len(d) & 1); block = lambda k, d: chunk(b"LIST", k + d); movi, index = b"", b""; n = seconds * fps; t = np.arange(rate // fps * n) / rate; sound = (np.sin(2 * np.pi * hz * t) * 9000).astype("<i2"); w, h = picture(0).size
    for i in range(n):
        b = io.BytesIO(); picture(i / fps).save(b, "JPEG", quality=85, subsampling="4:2:0")
        for k, d in (b"00dc", b.getvalue()), (b"01wb", sound[rate // fps * i:rate // fps * (i + 1)].tobytes()): index += k + struct.pack("<3I", 16, 4 + len(movi), len(d)); movi += chunk(k, d)
    video = chunk(b"strh", b"vidsMJPG" + struct.pack("<10I4H", 0, 0, 0, 1, fps, 0, n, 100000, 0xFFFFFFFF, 0, 0, 0, w, h)) + chunk(b"strf", struct.pack("<IIIHH4s5I", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0))
    audio = chunk(b"strh", b"auds" + bytes(4) + struct.pack("<10I4H", 0, 0, 0, 2, rate * 2, 0, len(sound), 8192, 0xFFFFFFFF, 2, 0, 0, 0, 0)) + chunk(b"strf", struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16))
    head = chunk(b"avih", struct.pack("<14I", 1000000 // fps, 0, 0, 0x110, n, 0, 2, 100000, w, h, 0, 0, 0, 0)); d = block(b"hdrl", head + block(b"strl", video) + block(b"strl", audio)) + block(b"movi", movi) + chunk(b"idx1", index); return b"RIFF" + struct.pack("<I", len(d) + 4) + b"AVI " + d


def jumps():
    """a film from somewhere else; moving inside of it. The grey of the picture tells the second"""
    p = ready({"DCIM/100TEST/FILM.AVI": avi(50, 5, lambda s: Image.new("RGB", (320, 240), (40 + int(s) * 4,) * 3), 800)}); p.choose("Album"); p.m.run(1500); p.expects("0:50"); p.press("OK"); p.choose("Play"); start = p.m.ms
    def at(): return (np.asarray(p.m.screen().crop((20, 40, 300, 90))).mean() - 40) / 4                                # above the sign of the pause
    p.m.run(2500); a = at(); assert 1.5 < a < 3.1, a; p.press("RIGHT"); p.m.run(1000); b = at(); assert a + 10 < b < a + 13, (a, b); p.press("LEFT"); p.m.run(800); c = at(); assert 1 < c - a + 1 < 4.5, (a, c); t = p.m.ms; p.m.run(1500); hz, _, _ = heard(p, t - 1000); assert abs(hz - 800) < 8, hz
    p.press("RIGHT", ms=2500); p.m.run(800); d = at(); assert d > c + 16, (c, d); p.press("OK"); p.m.run(400); e = at(); p.m.run(1500); assert abs(at() - e) < .3, "the pause moves"; p.press("RIGHT"); p.m.run(700); p.shot("moved in the pause"); p.press("OK"); print("film from somewhere else: %.0f s, + 10 s: %.0f, - 10 s: %.0f, held: %.0f" % (a, b, c, d))
    for _ in range(9): p.press("RIGHT"); p.m.run(150)
    p.expects("0:50", 9000); p.press("POWER"); p.fine()


def loop():
    """loop recording: a new file every minute, the oldest ones make room. Nobody waits for a minute here: the counter of the camera is set forward. The card has clusters of 4 KB like those of 8 GB"""
    old = {"BIG.BIN": bytes(100 << 20), **{"DCIM/100VEED/VEED000%d.AVI" % i: bytes(20 << 20) for i in (1, 2, 3)}, "DCIM/100VEED/MINE.AVI": bytes(3 << 20)}
    p = Person(firmware(), Card(fatimage.make(300, old, 4096))).switch_on(); p.expects("Camera", 6000, "BLACK"); settings(p, {"Loop video": "1 min", "Video": "640 x 480"}); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); start = p.m.ms
    with open(os.path.join(ROOT, "build", "system.map")) as f: at, size = max(((int(m[1], 16), int(m[2], 16)) for m in re.finditer(r"^ *([0-9a-f]+) +[0-9a-f]+ +([0-9a-f]+) +\d+ +film$", f.read(), re.M)), key=lambda x: x[1])
    counter = at + size - 16; assert p.m.run(4000, lambda: p.m.r32(counter) >= 30), "nothing is recorded"; late = p.m.ms - start - 30 * 40; assert p.m.r32(counter) == p.m.r32(counter + 4) == 30         # pictures of this file, then of all: src/services/film.c
    p.m.write(counter, struct.pack("<I", 60 * 25 - 20)); p.m.run(4000); p.press("SHUTTER"); p.expects("Saved, 0:0", 6000); p.m.run(500); f = files(p); films = sorted(k.split("/")[-1] for k in f if k.endswith(".AVI"))
    assert films == ["MINE.AVI", "VEED0003.AVI", "VEED0004.AVI", "VEED0005.AVI"], films                             # two had to go so that a minute has room
    first, second = (riff(f["DCIM/100VEED/VEED000%d.AVI" % i])[1] for i in (4, 5)); assert len(first) == 50 and all(first) and all(second), "pictures are missing where the second file begins"
    print("loop recording: starts after %.1f s, %d and %d pictures, not one is missing between the two files" % (late / 1000, len(first), len(second))); p.press("POWER"); p.fine()


def power():
    """the power fails while a film is being recorded: it is repaired as soon as it is played. Films of others stay as they are"""
    name = "DCIM/100VEED/VEED0001.AVI"; p = ready(mb=128); p.choose("Video"); p.m.run(1500); p.press("SHUTTER"); p.m.run(8000); card, chip = bytearray(p.m.card.image), bytes(p.m.flash); p.fine()
    q = Person(chip, Card(card)).switch_on(); before = files(q)[name]; assert b"idx1" not in before, "it has been closed properly"; q.expects("Camera", 6000, "BLACK"); q.choose("Album"); q.m.run(3000); q.shot("the film that was cut off")
    assert files(q)[name] == before, "looking at it must not change it"; q.press("OK"); q.choose("Play"); q.m.run(2500); q.shot("playing it"); bars(q.m.screen()); head, pictures, sound = riff(files(q)[name]); seconds = head["frames"] * head["us"] / 1e6
    assert seconds > 4 and head["frames"] == len(pictures) and b"idx1" in files(q)[name], (head, len(pictures)); q.m.run(int(seconds * 1000)); q.fine(); print("power failure after 8 s of recording: %.1f s can be played, %d pictures in the index" % (seconds, head["frames"]))
    q = ready({"DCIM/100MEDIA/MOVI0001.AVI": before}, mb=128); q.choose("Album"); q.m.run(3000); q.press("OK"); q.choose("Play"); q.m.run(2500); bars(q.m.screen()); assert files(q)["DCIM/100MEDIA/MOVI0001.AVI"] == before; q.fine(); print("the same film from another camera: plays, and not one byte changes")


def heard(p, since, low=300, high=6000):
    """the loudest tone in Hz from the speaker since then"""
    s = [(ms, rate, volume, d[max(0, int((since - ms) * rate / 1000)):]) for ms, rate, volume, d in p.m.part(Speaker).sound() if volume]; s = [x for x in s if len(x[3]) > 2000]; assert s, "nothing is heard"
    ms, rate, volume, d = max(s, key=lambda x: len(x[3])); d = d[:int(rate)] / 32768; f = np.abs(np.fft.rfft(d * np.hanning(len(d)))); hz = np.fft.rfftfreq(len(d), 1 / rate); f[(hz < low) | (hz > high)] = 0; return hz[f.argmax()], len(s), rate


def wav(hz, seconds, rate=44100, channels=2):
    t = np.arange(int(rate * seconds)) / rate; d = (np.sin(2 * np.pi * hz * t) * 9000).astype("<i2").repeat(channels).tobytes()
    return b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * 2 * channels, 2 * channels, 16) + b"data" + struct.pack("<I", len(d)) + d


def music():
    p = ready({"MUSIC/one.wav": wav(1000, 6), "MUSIC/two.wav": wav(700, 6, 22050, 1)}); p.choose("Extras"); p.choose("Music"); p.expects("one.wav", 4000); p.shot("music"); p.press("OK"); t = p.m.ms; p.m.run(2500); p.shot("playing")
    hz, _, rate = heard(p, t); assert abs(hz - 1000) < 8, hz; print("WAV 44100, stereo: %.0f Hz is heard as %.0f Hz with %d samples per second" % (1000, hz, rate)); p.press("POWER"); p.fine()


def mp3():
    """MP3 with title and artist, then the next file by itself, the volume, moving"""
    with zipfile.ZipFile(os.path.join(HERE, "data", "mp3_streams.zip")) as z: tone = z.read("44100_1_sine_160.mp3")               # 997 Hz, 0.18 s
    text = lambda k, s: k + struct.pack(">I", len(s) + 1) + b"\0\0\0" + s; tag = text(b"TIT2", b"Test tone") + text(b"TPE1", b"Somebody"); head = b"ID3\3\0\0" + bytes(len(tag) >> n & 127 for n in (21, 14, 7, 0)) + tag
    p = ready({"MUSIC/a.mp3": head + tone * 30, "MUSIC/b.wav": wav(600, 12)}); p.choose("Extras"); p.choose("Music"); p.expects("a.mp3", 4000); p.press("OK"); t = p.m.ms; p.m.run(1500); p.expects("Test tone"); p.expects("Somebody"); p.expects("0:05", 6000)
    hz, _, rate = heard(p, t); assert abs(hz - 997) < 8, hz; p.press("SHUTTER"); p.expects("Volume"); p.press("LEFT", "LEFT"); p.m.run(600); v = [x[2] for x in p.m.part(Speaker).sound()]; assert v[-1] < v[-3], v[-5:]; p.m.run(2500); p.press("OK"); p.expects("Pause"); p.press("OK"); p.m.run(3500)
    hz2, _, _ = heard(p, p.m.ms - 700); assert abs(hz2 - 600) < 8, hz2; p.press("POWER"); p.press("POWER"); p.fine(); print("MP3: 997 Hz is heard as %.0f Hz with %d samples per second; the next file begins by itself: %.0f Hz" % (hz, rate, hz2))


def programs():
    out = os.path.join(tempfile.mkdtemp(), "SNAKE.VPP"); subprocess.run([sys.executable, os.path.join(ROOT, "tools", "program.py"), os.path.join(ROOT, "programs", "snake.c"), "-n", "Snake", "-o", out], check=True, stdout=subprocess.DEVNULL)
    p = ready({"VEEDPACK/SNAKE.VPP": open(out, "rb").read()}); p.choose("Extras"); p.choose("Programs"); p.expects("Snake", 4000); p.press("OK"); p.m.run(2500); p.shot("snake"); a = p.m.dots(); p.m.run(1000); assert p.m.dots() != a, "nothing moves"
    p.press("POWER"); p.m.run(500); p.fine(); print("program from the card: runs and ends")


def cable():
    """a computer at the other end of the cable: the camera notices it by itself, the computer puts an update on the card and uses the webcam, then somebody pulls the cable out"""
    from computer import Computer
    some = {"MUSIC/NOISE.BIN": random.Random(5).randbytes(300_000)}; p = ready(some); m = p.m; before = bytes(m.card.image); pc = m.computer = Computer(m)
    p.expects("Photos and videos for the computer", 5000); p.choose("USB drive"); p.expects("Memory card"); pc.wait_ready(5000); drive = pc.drive(); found = drive.start_like_windows()
    assert found.blocks * 512 == len(before) and found.first == before[:512] and not found.protected, vars(found); t = m.ms; assert drive.read(0, 4096) == before[:4096 * 512]; reading = 2048 / (m.ms - t) * 1000 / 1024
    after = fatimage.make(64, {**some, "NEW.BIN": firmware("0.1.1-test")}); changed = [i for i in range(len(before) // 512) if before[i * 512:i * 512 + 512] != after[i * 512:i * 512 + 512]]; runs = []
    for i in changed:
        if runs and i <= runs[-1][1] + 8: runs[-1][1] = i
        else: runs.append([i, i])
    t = m.ms; [drive.write(a, after[a * 512:b * 512 + 512]) for a, b in runs]; writing = sum(b - a + 1 for a, b in runs) / 2 / (m.ms - t) * 1000 / 1024
    drive.command([0x1B, 0, 0, 0, 2, 0]); p.expects("Ejected"); assert bytes(m.card.image) == after; print("drive: reads %.1f MB/s, writes %.1f MB/s in %d pieces, the card is exactly what the computer wanted" % (reading, writing, len(runs)))
    p.press("POWER"); p.expects("Photos and videos for the computer"); p.choose("Webcam"); pc.wait_ready(5000); cam = pc.webcam(); cam.look()
    for size in (640, 480), (1280, 720), (320, 240):
        cam.start(*size); got = []
        for _ in range(12): im = Image.open(io.BytesIO(cam.picture(3000))); im.load(); assert im.size == size; got.append(m.ms)
        (wide if size[0] == 1280 else bars)(im); cam.stop(); print("webcam %d x %d: %.1f pictures/s, the colours are right" % (*size, 9 / (got[-1] - got[2]) * 1000))
    p.press("POWER"); p.expects("With all effects"); p.choose("USB drive"); pc.wait_ready(5000); assert pc.drive().inquiry(); m.computer = None; p.expects("Camera", 6000, "BLACK"); print("cable pulled out: back to the first page by itself")
    p.choose("Settings"); p.choose("Update"); p.expects("VeedPack 0.1.1-test"); p.fine()


PARTS = {f.__name__: f for f in (full, film, films, power, photo, sizes, inside, strange, shows, jumps, music, mp3, programs, cable, loop)}
if __name__ == "__main__":
    if len(sys.argv) > 1: PARTS[sys.argv[1]]()
    else:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("VP_JOBS", 4))) as pool: sys.exit(max(pool.map(lambda n: subprocess.run([sys.executable, "-u", __file__, n]).returncode, PARTS)))
