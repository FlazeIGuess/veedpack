#!/usr/bin/env python3
"""Builds VeedPack.

    python make.py          build/NAME.bin, .elf and .map for every program in PROGRAMS, and build/veedpack-VERSION.bin, the file for the camera.
                            build/xno_upgrade.bin is the same once more: the original firmware installs only a file with this name
    python make.py test     builds everything and runs all tests; they need the package unicorn. VP_JOBS = number of processes, usually 4

Besides Python only clang, ld.lld and llvm-objcopy are needed. They are searched in the folder VEEDPACK_CLANG, in PATH and in the
Android NDK."""
import concurrent.futures, glob, os, re, subprocess, sys, time

VERSION = "0.1.0-beta"                                      # the only place where it is written

ROOT = os.path.dirname(os.path.abspath(__file__))
JOBS = int(os.environ.get("VP_JOBS", 4))                    # so many processes may work at the same time
COMMON = ["src/kernel/*", "src/drivers/system.c"]           # part of every program that has no linker script of its own
PROGRAMS = {"system": ["src/drivers/*", "src/files/*", "src/services/*", "src/ui/*", "src/main.c"],
            "recovery": ["src/drivers/*", "src/files/*", "src/services/image.c", "src/services/storage.c", "src/ui/ui.c", "src/ui/gfx.c", "src/ui/maths.c", "src/ui/assets.c",
                         "src/ui/panic.c", "src/ui/install.c", "src/recovery/*"],
            "loader": ["src/loader.ld", "src/drivers/rescue.c"]}
FAST = ["src/kernel/lib.c", "src/ui/gfx.c", "src/ui/loop.c", "src/services/mp3_synth.c"]  # these with -O2, everything else as small as possible
TARGET = "--target=armv4t-none-eabi -mcpu=arm7tdmi -marm -mfloat-abi=soft".split()
FLAGS = """-std=c11 -ffreestanding -fno-builtin -fno-strict-aliasing -fomit-frame-pointer -ffunction-sections -fdata-sections
           -Wall -Wextra""".split()


def tools():
    """the folder with the three tools"""
    names = [n + ".exe" * (os.name == "nt") for n in ("clang", "ld.lld", "llvm-objcopy")]
    ndk = glob.glob(os.environ.get("LOCALAPPDATA", "") + "/Android/Sdk/ndk/*/toolchains/llvm/prebuilt/*/bin")
    ndk.sort(key=lambda p: [int(n) for n in re.findall(r"\d+", p.replace("\\", "/").split("/ndk/")[1].split("/")[0])], reverse=True)
    for folder in [os.environ.get("VEEDPACK_CLANG", ""), *os.environ["PATH"].split(os.pathsep), *ndk]:
        if folder and all(os.path.isfile(os.path.join(folder, n)) for n in names): return folder
    sys.exit("clang, ld.lld and llvm-objcopy not found. Set VEEDPACK_CLANG to their folder.")


def run(tool, *args):
    if subprocess.run([os.path.join(TOOLS, tool), *args], cwd=ROOT).returncode: sys.exit(1)


def build(name, sources):
    """compiles and links one program: build/NAME.elf, .bin and .map"""
    script = [s for s in sources if s.endswith(".ld")]
    files = [f.replace("\\", "/") for s in (sources if script else COMMON + sources) for f in sorted(glob.glob(s, root_dir=ROOT)) if f.endswith((".c", ".S"))]
    files = list(dict.fromkeys(files))                      # each of them only once
    os.makedirs(os.path.join(ROOT, "build", name), exist_ok=True)

    def compile(source):
        o = "build/%s/%s.o" % (name, source.replace("/", "_"))
        run("clang", *TARGET, *FLAGS, "-O2" if source in FAST else "-Os", '-DVERSION="%s"' % VERSION, "-c", source, "-o", o)
        return o

    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool: objects = list(pool.map(compile, files))
    out = "build/" + name
    run("ld.lld", "-T", *(script or ["src/system.ld"]), "--gc-sections", "-Map=%s.map" % out, "-o", out + ".elf", *objects)
    run("llvm-objcopy", "-O", "binary", out + ".elf", out + ".bin")
    return os.path.join(ROOT, out + ".bin")


def symbols(name):
    """addresses of the functions and variables of a program"""
    with open(os.path.join(ROOT, "build", name + ".map")) as f:
        return {m[2]: int(m[1], 16) for m in re.finditer(r"^ *([0-9a-f]+) +[0-9a-f]+ +[0-9a-f]+ +\d+ +([\w.]+)(?: = .*)?$", f.read(), re.M)}


def firmware():
    """recovery and system in one file: for the first installation, for updates, and for tools/rescue.py"""
    sys.path.insert(0, os.path.join(ROOT, "tools")); import pack
    parts = []
    for name in "recovery", "system":
        with open(os.path.join(ROOT, "build", name + ".bin"), "rb") as f: parts.append(f.read())
    image = pack.pack(*parts, VERSION); names = ["build/veedpack-%s.bin" % VERSION, "build/xno_upgrade.bin"]
    for name in names:
        with open(os.path.join(ROOT, name), "wb") as f: f.write(image)
    lines, good = pack.look(image); print("%s: %d bytes\n    %s" % (" = ".join(names), len(image), "\n    ".join(lines)))
    if not good: sys.exit(1)


def test():
    """every tests/test_*.py is a program of its own that ends with 0 if everything is fine. Two run at the same time, each with half of the processes"""
    env = dict(os.environ, PATH=TOOLS + os.pathsep + os.environ["PATH"], VP_JOBS=str(max(1, JOBS // 2)), PYTHONUTF8="1")
    sys.stdout.reconfigure(errors="replace"); start = time.time()                       # what goes wrong may contain any characters

    def one(path):
        r = subprocess.run([sys.executable, path], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        print("---- %s: %s, %.0f s\n%s" % (os.path.basename(path), "FAILED" if r.returncode else "ok", time.time() - start, r.stdout), flush=True)
        return r.returncode

    with concurrent.futures.ThreadPoolExecutor(min(JOBS, 2)) as pool: failed = sum(map(bool, pool.map(one, sorted(glob.glob(ROOT + "/tests/test_*.py")))))
    print("%d failed" % failed if failed else "all tests passed")
    return failed


TOOLS = tools()
if __name__ == "__main__":
    for name, sources in PROGRAMS.items():
        size = os.path.getsize(build(name, sources)); ram = symbols(name).get("heap_start")
        print("build/%s.bin: %d bytes" % (name, size) + (", %d in RAM" % ram if ram else ""))
    firmware()
    if sys.argv[1:] == ["test"]: sys.exit(1 if test() else 0)
