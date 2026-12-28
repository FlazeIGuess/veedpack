# Without the kernel: programs for the bare chip

For everybody who wants to write a firmware of their own, or wants to know what the kernel does before `main_thread` begins. Three complete programs, each in one file: an LED in assembler, an interrupt, a picture on the screen in C.

[What the chip gives you](#what-the-chip-gives-you) · [What a program has to do](#what-a-program-has-to-do) · [blink.S: one pin](#blinks-one-pin) · [ticks.c: an interrupt](#ticksc-an-interrupt) ·
[bare.c: a picture](#barec-a-picture) · [In C without a library](#in-c-without-a-library) · [How it ends](#how-it-ends) · [Out of the flash chip](#out-of-the-flash-chip) · [What is still missing](#what-is-still-missing)

## What the chip gives you

The boot ROM has copied the program to address 0 of the RAM and jumps there. In this moment:

| | | |
|---|---|---|
| Processor | ARM code, at address 0. Mode and stack are undefined for you | *derived* |
| Clock | 144 MHz, the RAM works | *measured* |
| Cache | off, so everything is slow | *derived* |
| Interrupts | all blocked | *derived* |
| Supply | stays on when POWER is released | *derived* |
| **Watchdog** | **runs already.** Somebody has to feed it, or the camera starts again | *derived* |
| Variables | contain anything; nobody has cleared them | |

A program that is loaded over USB with [tools/ram.py](on-the-camera.md) starts in the same state, only that USB is still switched on.

The complete list: [system.md](../hardware/system.md#state-at-the-first-instruction).

## What a program has to do

| | Step | If it is missing |
|---|---|---|
| 1 | eight instructions at address 0: the vectors. The first one jumps to the start | the program does not start |
| 2 | feed the watchdog: 0xA005 to 0xD000002C, and from then on at least every 50 ms | restart after some time. *How long it takes was not measured* |
| 3 | supervisor mode, interrupts off, a stack | with the first function call the program writes anywhere |
| 4 | set the variables without a start value to 0 | C programs rely on it |
| 5 | clock gates, voltages: the [start order](../hardware/system.md#start-order) | a unit without a clock does not work, and reading its registers can hang the chip. Which steps are really necessary was not tried |
| 6 | switch the cache on | it works, but slowly |
| 7 | start a timer that runs freely | no time |

Then the units, each with the page that describes it: "Shortest way to a picture" in [display.md](../hardware/display.md#shortest-way-to-a-picture), [camera.md](../hardware/camera.md#shortest-way-to-a-picture) and so on.

## blink.S: one pin

[examples/blink.S](../../examples/blink.S), 280 bytes, no stack and no variables. The LED is pin 0x27, that is bit 7 of port C at 0xC0000040.

| Part | |
|---|---|
| `_start` | the eight vectors. All but the first one are endless loops: if one of them is reached, nobody feeds the watchdog any more, and it restarts the camera |
| `start` | supervisor mode with interrupts off. Feeds the watchdog and switches it on, for the case that somebody else has started the program |
| pin | first the level, then attribute and direction. So the pin never has a wrong level, not even for a moment |
| timer | timer 3 counts from 0 to 65535 again and again, 562 500 steps per second |
| `loop` | feeds, adds up the steps that have passed, and switches the LED after 281 250 of them |

The heart of it:

```asm
loop:
    str     r1, [r0, #0x2C]                 @ watchdog
    ldr     r4, [r3, #0x10]
    sub     r6, r4, r5                      @ the counter starts again after 65536 counts = 0.116 s. The difference is right all the same ...
    mov     r5, r4
    mov     r6, r6, lsl #16                 @ ... if only its 16 bits are used
    add     r7, r7, r6, lsr #16
    cmp     r7, r9
    blo     loop
```

```
> python examples/run.py blink --pins -s 12
build/examples/blink.bin: 280 bytes, 288 in RAM
     500.0 ms  LED on
    1000.0 ms  LED off
    1500.0 ms  LED on
    2000.0 ms  LED off
...
    9500.0 ms  LED on
   10000.0 ms  LED off
---- 10000 ms: the program has given the camera back
```

Feeding the watchdog in a waiting loop has a second meaning in the [model](model.md#how-it-works): "I have nothing to do", so it can jump to the next event. A loop that waits without feeding is calculated instruction by instruction, which takes
very long.

## ticks.c: an interrupt

[examples/ticks.c](../../examples/ticks.c), 472 bytes. Timer 0 interrupts 2000 times per second and counts the time; the program switches the LED. Three things are new.

**A stack for the mode IRQ.** The processor changes the mode with an interrupt, and this mode has a stack pointer of its own:

```asm
    msr     cpsr_c, #0xD2                   @ the mode for interrupts has a stack pointer of its own
    ldr     sp, =heap_end
    msr     cpsr_c, #0xD3                   @ supervisor mode, interrupts still off
    ldr     sp, =heap_end - 4096
```

**The way into C and back.** The vector at 0x18 jumps here:

```asm
interrupt:
    sub     lr, lr, #4                      @ where the program has to go on
    stmdb   sp!, {r0-r3, r12, lr}           @ the registers that a C function may change
    bl      interrupts
    ldmia   sp!, {r0-r3, r12, pc}^          @ ^: the old mode comes back, too
```

**The controller.** It tells the number of the interrupt that waits. There is nothing to acknowledge; the number disappears when the flag in the unit is cleared:

```c
__attribute__((used)) void interrupts(void)
{
    u32 n;
    while ((n = REG(0xD0100028))) {                         /* the number of an interrupt that waits, 0 = none */
        if (n != TIMER_0_IRQ) for (;;) ;                    /* nobody has allowed it: a mistake, let the watchdog come */
        TIMER_0(0x00) = SOURCE | RUN | INTERRUPT | OVERFLOW;                        /* clears the flag, and with it the number disappears */
        halves++;
    }
}
```

To switch it on: block all sources in the controller, prepare the unit, allow its number, start the unit, and then allow interrupts in the processor.

```c
    REG(0xD0100054) = 0xFFFFFFFF;                           /* interrupt controller: everything blocked ... */
    REG(0xD0100030) = 0xFFFFFFFF;
    REG(0xD0100034) = 0xF;
    REG(0xD0100038) = 0;
    TIMER_0(0x00) = 0;
    TIMER_0(0x08) = 0x10000 - 36000;                        /* 72 MHz / 36000 = 2000 per second. 72000 for a whole millisecond do not fit into 16 bits */
    TIMER_0(0x00) = OVERFLOW;
    REG(0xD0100030) = ~(1u << (0x40 - TIMER_0_IRQ));        /* ... except timer 0 */
    TIMER_0(0x00) = SOURCE | RUN | INTERRUPT;
    __asm__ volatile("msr cpsr_c, #0x53");                  /* supervisor mode, interrupts on */
```

```
> python examples/run.py ticks --pins
build/examples/ticks.bin: 472 bytes, 512 in RAM
     500.0 ms  LED on
    1000.0 ms  LED off
    1500.0 ms  LED on
    2000.0 ms  LED off
---- 2000 ms: the program has given the camera back
```

This is enough for a firmware with a main loop. If a handler shall change to another thread, it gets longer: [src/kernel/start.S](../../src/kernel/start.S).

## bare.c: a picture

[examples/bare.c](../../examples/bare.c), 2036 bytes: the start in ten lines of assembler, everything else in C. It switches the screen on and shows coloured bars.

| Function | Does | Described in |
|---|---|---|
| `start` | stack at the end of the RAM, variables to 0 | |
| `chip_start` | watchdog, clock gates, voltages, cache, timer | [system.md](../hardware/system.md#start-order) |
| `wait_ms` | adds up the steps of the timer and feeds the watchdog meanwhile | [system.md](../hardware/system.md#timers) |
| `output`, `set` | pins | [system.md](../hardware/system.md#pins) |
| `to_panel` | sends one byte to the panel by switching eight data lines and four control lines | [display.md](../hardware/display.md#by-switching-the-pins) |
| `screen_start` | the start sequence of the panel, then the display block of the chip takes over the lines | [display.md](../hardware/display.md#start-sequence) |
| `dot` | the panel is mounted sideways: the dot (x, y) of the upright picture lies at `x * 240 + 239 - y` | [display.md](../hardware/display.md#rotator) |
| `screen_show` | empties the write buffer, starts the display block, waits for its flag | [display.md](../hardware/display.md#one-picture) |

```
> python examples/run.py bare -s 6 --pins -p 1000:bare.png
build/examples/bare.bin: 2036 bytes, 155648 in RAM
     460.0 ms  light on
    5480.0 ms  light off
---- 5480 ms: the program has given the camera back
```

![The screen: eight vertical bars in black, red, green, yellow, blue, magenta, cyan and white, darker towards the bottom](images/bare.png)

The rotator of the chip could turn the picture, and the pulse of the panel could prevent that parts of two pictures are visible. `src/drivers/lcd.c` does both. For a picture that stands still neither is needed.

## In C without a library

`examples/run.py` and `make.build` compile such a program with the same [flags](tools.md#the-flags) as everything else and link it with `src/system.ld`. A file without `main_thread` is built alone.

| The linker script expects or offers | |
|---|---|
| section `.vectors`, symbol `_start` | they come to address 0 |
| `bss_start`, `bss_end` | the variables that have to be set to 0; both are multiples of 32 |
| `heap_start`, `heap_end` | the free memory behind the program, up to 0x7E0000 |

| The compiler sometimes needs functions that are not there | |
|---|---|
| `__aeabi_uidiv`, `__aeabi_idiv` | for a division by a variable. A division by a constant needs none. Write another formula, or add `src/kernel/fast.S` |
| `__aeabi_memcpy4`, `__aeabi_memclr4` and the like | for copying or clearing a large `struct`. Add `src/kernel/lib.c` and `src/kernel/fast.S`, or do it with a loop |
| `__aeabi_fmul` and the like | there is a `float` somewhere |

`__attribute__((used))` keeps functions that are only called from assembler.

## How it ends

| | |
|---|---|
| back to the loader | if the word at 0x7FF000 is 0x56504B31, the word at 0x7FFD10 is the address of the [loader](on-the-camera.md#what-happens-inside), 0 = there is none. Interrupts and cache off, then jump there, in ARM code. All three programs do that, so `tools/ram.py` can load the next one |
| restart | an endless loop without feeding. The watchdog restarts the chip, and the boot ROM loads the firmware from the flash chip |
| switching off | bit 0 of 0xD0000064 = 0, but only after POWER has been released: [power.md](../hardware/power.md#switching-off) |

## Out of the flash chip

A firmware of your own needs a [boot header](../hardware/flash.md#boot-header) in front of it. `tools/pack.py` makes it:

```python
import sys
sys.path.insert(0, "tools")
import pack

program = open("build/examples/bare.bin", "rb").read()
image = pack.boot_header(len(program) + 31 & ~31).ljust(pack.PROGRAM_AT, b"\0") + program
open("build/bare-chip-image.bin", "wb").write(image)
```

This file would begin at offset 0 of the flash chip. `python examples/run.py bare --chip` starts it in the model in the same way.

**Before you write something like that to a camera:**

1. Let it run out of the RAM first, on the camera, many times.
2. **Build in a way back.** The boot ROM only waits for a PC if the header is missing. With a good header and a broken program behind it, the camera starts the broken program for ever, and somebody has to open it. So the first thing in your
   firmware should be: a certain key is down → start the [rescue mode](../hardware/boot-rom.md#ways-into-it), before anything else that could fail. `src/drivers/rescue.c` does it, `src/recovery/` is a whole small program for this purpose.
3. Save the content of the chip before: [install.md](../install.md#first-of-all-do-you-want-a-way-back).

## What is still missing

What the kernel and the drivers of this project do on top, and where to read it if you build it yourself:

| | |
|---|---|
| threads, time, waiting | `src/kernel/thread.c`, 450 lines |
| exceptions that show what has happened | `src/kernel/start.S`, `log.c` |
| cache rules for all units that use the RAM | [own-driver.md](own-driver.md#dma-and-the-cache) |
| time limits for everything | [own-driver.md](own-driver.md#waiting) |
| all other units | `src/drivers/`, 20 to 850 lines each. They call only a few functions of the kernel (`sem_wait`, `sem_post`, `mutex_lock`, `sleep_ms`, `now_ms`, `irq_...`), so they can be moved to another system |

All three programs have run in the model only so far, not on a real camera.

Next: [programs for the memory card](card-programs.md).
