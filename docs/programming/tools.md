# Tools and building

What you need on the PC, how a program is built, and what is in the result. After this page you can build everything in this project.

[What you need](#what-you-need) · [First try](#first-try) · [What comes out](#what-comes-out) · [The flags](#the-flags) · [Where everything lies](#where-everything-lies) · [What is missing on purpose](#what-is-missing-on-purpose) ·
[Looking inside](#looking-inside) · [The header for the boot ROM](#the-header-for-the-boot-rom) · [Building a program of your own](#building-a-program-of-your-own) · [Error messages](#error-messages)

## What you need

| | For |
|---|---|
| Python 3.10 or newer | everything: the build script, the model of the camera, the tools |
| `clang`, `ld.lld`, `llvm-objcopy` | compiling and linking. The Android NDK contains all three; tried with NDK 28 (clang 19). Another clang needs the ARM part, too, which nearly every one has |
| Python packages `unicorn`, `numpy`, `Pillow` | only for the [model](model.md), so for the examples and the tests: `python -m pip install unicorn numpy Pillow` |

You do **not** need: a compiler that was made for this chip, a programmer, a soldering iron, the manufacturer's tools, or a camera. Everything up to [on-the-camera.md](on-the-camera.md) happens on the PC.

`make.py` searches the three programs in one folder, in this order: the folder in the environment variable `VEEDPACK_CLANG`, the folders in `PATH`, the Android NDK at its usual place on Windows.

## First try

In the main folder of the project:

```
> python make.py
build/system.bin: 249144 bytes, 299776 in RAM
build/recovery.bin: 90044 bytes, 106720 in RAM
build/loader.bin: 1900 bytes
build/veedpack-0.1.0-beta.bin: 385024 bytes
    boot header: 90048 bytes from 200 to 20000000, start at 0
    recovery: VeedPack 0.1.0-beta, 90048 bytes, number 1, undamaged
    system: VeedPack 0.1.0-beta, 249144 bytes, number 1, undamaged
```

| | |
|---|---|
| `system` | the firmware. It grows while the project grows |
| `recovery` | the first program of the flash chip: checks the system and starts it, installs, repairs |
| `loader` | a small program that starts other programs in the RAM of the camera, see [on-the-camera.md](on-the-camera.md) |
| `veedpack-VERSION.bin` | recovery and system together, as they belong into the flash chip: the file that is [installed](../install.md). `tools/pack.py FILE` tells what is in such a file |

The original firmware installs only a file with the name `xno_upgrade.bin`, **and does it without asking.** It has the same bytes as `veedpack-VERSION.bin`. `tools/card.py` puts it onto a memory card, together with a copy of the original.

And an example, which is built and then runs in the model:

```
> python examples/run.py threads
build/examples/threads.bin: 10188 bytes, 16768 in RAM
0.010 first: 1234 -> 10, sum 10
...
```

If both work, all tools are complete. `python make.py test` builds everything and runs all tests, which takes a while. Each file `tests/test_*.py` is also a program of its own.

## What comes out

| File | |
|---|---|
| `build/NAME.bin` | the program exactly as it lies in the RAM from address 0 on. There is no head and nothing to unpack. The boot ROM, `tools/ram.py` and the model all load this |
| `build/NAME.elf` | the same with names, for tools like `llvm-objdump` |
| `build/NAME.map` | a list of all functions and variables with address and size |
| `build/NAME/` | the single compiled files |

The examples are in `build/examples/`. The folder `build` can be deleted at any time.

What is in the 41 344 bytes of the example [hello.c](../../examples/hello.c)?

| | Bytes |
|---|---|
| letters and symbols (`src/ui/assets.c`) | 22 403 |
| kernel | 7 776 |
| drivers for screen, keys, clock, supply | 7 737 |
| drawing | 1 812 |
| the example itself | 404 |
| texts and gaps | 1 212 |

Without letters it is much less: [threads.c](../../examples/threads.c) has 10 172 bytes, and a program without the kernel can be as small as [280 bytes](bare-chip.md).

## The flags

They are at the top of `make.py`.

| Flag | Why |
|---|---|
| `--target=armv4t-none-eabi` | the architecture of the processor, without an operating system |
| `-mcpu=arm7tdmi` | this processor: the compiler knows its instructions, and that it cannot read a word from an odd address |
| `-marm` | ARM code, instructions of 32 bits. Thumb code would be smaller, but memory is not short here, and mixing both kinds has traps on this processor (`pop {pc}` does not change back to ARM code) |
| `-mfloat-abi=soft` | there is no floating point unit |
| `-ffreestanding` | there is no C library and no `main` |
| `-fno-builtin` | the compiler does not replace loops with calls of `memcpy` and the like. Otherwise `memcpy` itself would become a call of `memcpy` |
| `-fno-strict-aliasing` | a driver may look at the same memory as bytes and as words |
| `-fomit-frame-pointer` | one more register for the work |
| `-ffunction-sections`, `-fdata-sections`, linker: `--gc-sections` | what nobody calls is left out. So a program can be built with all drivers and contains only those that it uses |
| `-std=c11`, `-Wall -Wextra` | plain C11, and no warnings: a new one is usually a mistake |
| `-Os` | small code. The [cache](../hardware/system.md#cache) has only 16 KB for code and data together, so small is often fast, too |
| `-O2` | for the few files where the time is spent: copying, drawing, effects (`FAST` in `make.py`) |

## Where everything lies

The linker script `src/system.ld` decides about it. The program is linked for the address at which it is loaded, 0. So nothing has to be moved at the start.

```
0x000000   vectors          8 instructions: the processor jumps here after a start, an interrupt or a mistake
0x000024   .text .rodata    code and constants                                                                    in the file
           .data            variables with a start value                                                          in the file
           .loader          only in programs with a rescue mode: the loader, which is copied to 0x7E0000          in the file
           .bss             variables that begin with 0, and the stacks for interrupts and exceptions             cleared at the start
heap_start                  from here on mem_alloc gives memory away, also for the stacks of all threads
0x7E0000   heap_end         nobody; while you develop, the loader is here
0x7FF000                    4 KB that nobody clears: log and reason of the last crash
0x800000                    end of the RAM
```

For `hello` the heap begins at 48 096, so 8017 KB are left for it. The program can write into its own code by mistake; nothing protects it. That is why the kernel looks for damage in many places, see [kernel.md](kernel.md#when-something-goes-wrong).

What happens between the first instruction and your `main_thread`: [first-program.md](first-program.md#before-main_thread).

## What is missing on purpose

| | Instead |
|---|---|
| the C library | `src/kernel/lib.c`: `memcpy`, `memmove`, `memset`, `memcmp`, `strlen`, `strcmp`, `fmt` (like `snprintf`), `crc32`. That is all |
| `malloc`, `free` | `mem_alloc`, `mem_free` of the [kernel](kernel.md#memory) |
| `printf` | `log_line`, see [kernel.md](kernel.md#log) |
| `float`, `double` | integers: 65536 stands for 1.0, for example. Sine and square root: `src/ui/maths.c` |
| division as an instruction | the compiler calls a function in `src/kernel/fast.S`. It works for all sizes, but it is slow. Not in the inner loop of a picture: 76 800 divisions are a lot. Division by a constant is a multiplication and fast |
| files with parts of the program that are loaded later | the whole program is in the RAM all the time. For more there are [programs on the card](card-programs.md) |

## Looking inside

The first instructions of the example `hello` (`llvm-objdump` is in the same folder as clang):

```
> llvm-objdump -d --no-show-raw-insn build/examples/hello.elf
...
000041d4 <main_thread>:
    41d4:       sub     sp, sp, #56
    41d8:       bl      0x3464 <power_init>
    41dc:       bl      0x21d4 <input_init>
    41e0:       bl      0x2764 <lcd_init>
    41e4:       mov     r0, #153600
    41e8:       bl      0x154 <mem_alloc>
```

The addresses are those in the RAM of the camera. After a crash the log names an address; `build/NAME.map` tells which function it belongs to, and `examples/run.py` does that by itself.

## The header for the boot ROM

To start out of the flash chip, a program needs 512 bytes in front of it: a magic number, length, addresses, and some registers that the boot ROM writes first. The table is in [flash.md](../hardware/flash.md#boot-header),
`tools/pack.py` makes it: `boot_header(length)`. The ROM then copies the program to address 0 and jumps there. It does not compare anything.

| Way | Header | For |
|---|---|---|
| `tools/ram.py` loads the program into the RAM | none | **trying programs.** The flash chip stays as it is |
| `examples/run.py NAME --chip` | put in front of the program | the same start as on the camera, in the model |
| `tools/pack.py`: recovery + system in one file | yes | the finished firmware, see [design.md](../design.md) |

**Do not write a program to the start of the flash chip in order to try it.** The boot ROM only looks at the header. If the program behind it does not work, the camera starts the broken program again and again, and the
[way back over USB](../hardware/boot-rom.md#usb-rescue-mode) is closed until somebody opens the camera.

## Building a program of your own

| | |
|---|---|
| a file in `examples/` | `python examples/run.py NAME -b` builds it, without `-b` it also runs. The script sees from the `#include` lines which parts are needed: kernel and drivers always, drawing with `ui/gfx.h`, files with `files/files.h`, services with `services/...` |
| from Python | `make.build("NAME", ["src/drivers/*", "my/program.c"])` makes `build/NAME.bin`. The kernel is always added |
| for ever | a line in `PROGRAMS` in `make.py` |
| for the memory card | `tools/program.py`, see [card-programs.md](card-programs.md) |

## Error messages

| Message | |
|---|---|
| `clang, ld.lld and llvm-objcopy not found. Set VEEDPACK_CLANG to their folder.` | all three have to be in the same folder |
| `undefined symbol: main_thread` | the program has no function with this name, or it is misspelled |
| `undefined symbol: __aeabi_fmul` or another `__aeabi_f...`, `__aeabi_d...` | a `float` or a `double` somewhere, also in a constant like `1.5` |
| `undefined symbol: lcd_init` or another function of the project | its file is not among the sources |
| `the program is too large` | program and variables do not end below 0x7E0000 |
| `ModuleNotFoundError: No module named 'unicorn'` | the Python packages are missing, or another Python has them |

Next: [the first program](first-program.md).
