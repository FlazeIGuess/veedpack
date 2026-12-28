# Writing a driver of your own

A driver turns registers into functions. This page shows how, with three examples that run: a timer that dims the LED, a thread that sleeps until a unit has finished, and a DMA transfer.
What the registers do stands in the [pages about the hardware](../hardware/README.md); the [overview](../hardware/overview.md#address-map) leads to the right one.

[Registers](#registers) · [Waiting](#waiting) · [Interrupts](#interrupts) · [A thread that waits for a unit](#a-thread-that-waits-for-a-unit) · [DMA and the cache](#dma-and-the-cache) · [The parts of a driver](#the-parts-of-a-driver) ·
[Traps of this chip](#traps-of-this-chip) · [A unit for the model](#a-unit-for-the-model)

## Registers

A register is a place in the address range that is not memory but a part of a unit. Writing starts something, reading asks something. In C it is a pointer to a number that may change at any time:

```c
#define REG(address) (*(volatile u32 *)(address))
```

`volatile` tells the compiler to do every access, in the order in which it is written. The macro is in `kernel.h`. All registers have 32 bits and lie at multiples of 4.

Names make a driver readable. The project writes them like this, here for timer 2 in [fade.c](../../examples/fade.c):

```c
#define TIMER(o) REG(0xC0020040 + (o))                      /* timer 2: nobody else uses it */
enum { CONTROL = 0x00, RELOAD = 0x08 };
enum { RUN = 1 << 13, INTERRUPT = 1 << 14, OVERFLOW = 1 << 15, SOURCE = 0x60 };     /* CONTROL; SOURCE: SYSCLK / 2 = 72 MHz */
```

| What you want | How | Why |
|---|---|---|
| write the whole register | `TIMER(RELOAD) = 0x10000 - 7200;` | |
| change some bits | `reg_change(address, clear, set)` | it reads, changes and writes without an interrupt in between. Many registers are shared: pins, clock gates, voltages, request numbers of the DMA |
| clear a flag that is **cleared by writing 1** ("w1c" in the tables) | write a 1 to exactly this bit | with `reg_change` or `\|=` all other flags that happen to be 1 would be cleared, too, and events get lost |
| keep bits that nobody knows | read the register once, change only what you know | the start values in the check lists of the pages were measured |

All clocks of the units are switched on by `system_init`. If your driver switches one off to save power: reading a register of a unit without its clock can hang the chip ([boot-rom.md](../hardware/boot-rom.md#usb-rescue-mode)).

## Waiting

Most units need some time. **Never wait without a limit:** a loop like `while (!(REG(FLAGS) & READY)) ;` stops everything when a part is broken, missing, or not started correctly. And while you are developing, that is the normal case.

`reg_wait(address, bits, before, limit_ms)` waits until one of the bits is **not** as in `before`:

| Wait until | |
|---|---|
| READY becomes 1 | `reg_wait(FLAGS, READY, 0, 100)` |
| BUSY becomes 0 | `reg_wait(STATUS, BUSY, BUSY, 100)` |

False means that the time is over. It looks without a pause for 50 µs, then it sleeps between the looks, so other threads can work.

If a unit wants a fixed pause: `delay_us(20)` for microseconds, `sleep_ms(120)` for more.

After a time limit the unit is in an unknown state. Reset it before you return the error, so that the next call has a chance.

## Interrupts

With an interrupt the unit calls the program. The list of all numbers: [overview.md](../hardware/overview.md#interrupts).

[fade.c](../../examples/fade.c) lets timer 2 interrupt 10 000 times per second. The handler switches the LED on for a part of 100 steps, so it looks dimmed:

```c
static volatile u32 brightness;                             /* 0 ... STEPS. A single word: an interrupt sees either the old or the new value */

static void led_interrupt(void)                             /* runs with interrupts off: short, and without waiting */
{
    static u32 step;
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT | OVERFLOW;   /* writing 1 clears the flag. Without this the interrupt would never end */
    pin_write(PIN_LED, step < brightness);
    step = (step + 1) % STEPS;
}

static void led_start(void)
{
    TIMER(CONTROL) = 0;
    TIMER(RELOAD) = 0x10000 - 7200;                         /* counts of 72 MHz: 0.1 ms */
    TIMER(CONTROL) = OVERFLOW;                              /* an old flag */
    irq_set(TIMER_IRQ, led_interrupt);                      /* first the handler, then the permission */
    irq_enable(TIMER_IRQ);
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT;
}
```

With `--pins` one sees how it gets brighter. The LED is on for 0.1 ms, later for 0.2 ms, 0.3 ms and so on, every 10 ms:

```
> python examples/run.py fade --pins -s 0.6
build/examples/fade.bin: 12968 bytes, 19712 in RAM
0.001 started by a restart (83)
     111.4 ms  LED on
     111.5 ms  LED off
     121.4 ms  LED on
     121.5 ms  LED off
...
     171.4 ms  LED on
     171.6 ms  LED off
...
```

Rules for a handler:

| | |
|---|---|
| **It clears the cause in its unit.** | The interrupt controller has nothing to acknowledge; the number disappears when the unit does not ask any more. If the cause stays, the kernel calls the handler again and again and after 1000 times stops the program: `interrupt 2a does not end` |
| It never waits. | No `sleep_ms`, no mutex, no `sem_wait` with a time. `sem_post`, `queue_put` and `log_line` are allowed |
| It is short. | All other interrupts wait meanwhile, also the time of the kernel. Some microseconds are fine, a picture is not |
| It uses little stack. | All handlers share 4 KB |
| Variables that it shares with a thread are `volatile`. | If a thread changes more than one word: between `irq_off()` and `irq_restore(state)` |

What happens in between: the processor jumps to address 0x18, `start.S` saves the registers of the thread on its stack and changes to the stack for interrupts, `irq_run` in [irq.c](../../src/kernel/irq.c) asks the controller for the number
and calls the handler, until the number is 0. Then the most urgent thread goes on, which may be another one than before.

## A thread that waits for a unit

The usual pattern: a function starts a job and sleeps. The interrupt wakes it. [nap.c](../../examples/nap.c) does it with timer 2, for pauses that are too short for `sleep_ms`:

```c
static struct sem over;

static void timer_interrupt(void)
{
    TIMER(CONTROL) = SOURCE | OVERFLOW;                     /* stops the timer and clears its flag: the cause of the interrupt is gone */
    sem_post(&over);                                        /* the thread goes on */
}
```

```c
static int nap(u32 us)                                      /* 1 ... 900 */
{
    while (sem_wait(&over, 0)) ;                            /* left over from a job that was given up */
    TIMER(RELOAD) = 0x10000 - us * 72;                      /* it stands still, so the counter gets this value, too */
    TIMER(CONTROL) = SOURCE | RUN | INTERRUPT;
    if (sem_wait(&over, 10)) return 0;                      /* the other threads work meanwhile */
    TIMER(CONTROL) = 0;                                     /* it does not answer: back into a known state */
    return E_TIMEOUT;
}
```

```
> python examples/run.py nap
build/examples/nap.bin: 10184 bytes, 16704 in RAM
0.001 started by a restart (83)
0.001 nap(50): 0, it took 51 us
0.001 nap(250): 0, it took 251 us
0.002 nap(900): 0, it took 901 us
---- 3 ms: the program has given the camera back
```

If several threads may call the function, put a mutex around everything: `mutex_lock` at the start, `mutex_unlock` at each end.

## DMA and the cache

DMA moves data while the processor does something else. For most cases there are functions:

| Function | |
|---|---|
| `dma_copy(to, from, bytes)` | copies in the RAM or from the flash window. The calling thread sleeps. Everything a multiple of 4, faster with 32 |
| `dma_start(channel, kind, to, from, count, request)` | one transfer. `count` counts units of data, not bytes |
| `dma_wait(channel, limit_ms)` | sleeps until it is over. `E_TIMEOUT` = nothing has moved for so long, the transfer has been given up |
| `dma_stop(channel)` | |
| `dma_handler(channel, handler)`, `dma_next(channel, to, from, count)` | endless streams like sound: the interrupt calls `handler` after every piece, and it hands over the piece after the next one |

| Argument | |
|---|---|
| `channel` | there are four, and each has its user: `DMA_FOR_CARD`, `DMA_FOR_COPY`, `DMA_FOR_SOUND`, `DMA_FOR_MICROPHONE`. In a program of your own you may take the channel of a driver that you do not use |
| `kind` | `DMA_COPY`, `DMA_FILL`, `DMA_FROM_UNIT`, `DMA_TO_UNIT`, plus the size of one unit of data: `DMA_BYTES`, `DMA_HALF_WORDS`, `DMA_WORDS` |
| `request` | the unit that sets the pace, from [this list](../hardware/overview.md#dma-requests); `REQUEST_NONE` for copies in the RAM |

**The cache does not know what DMA and the other units do.** It keeps copies of the memory for the processor. Two things can go wrong, and both only happen sometimes, which makes them hard to find:

| | What goes wrong | What to do |
|---|---|---|
| a unit **reads** what the processor has written | the last words may still be on their way in the write buffer | `cache_flush()` before the unit starts |
| the processor **reads** what a unit has written | the cache may still contain what was there before | `cache_forget(p, bytes)` after the unit has finished |

- `cache_forget` works with whole lines of 16 bytes. If something else lies in the first or the last line, the processor may lose what it has just written there. So buffers for units start at a multiple of 32 and have a length that is
  a multiple of 32: `mem_alloc` gives such memory, for variables there is `static u8 ALIGN(32) buffer[512];`.
- Forgetting **before** the unit starts is enough only if nobody reads the range while the unit is working.
- New program code is data, too: after copying it, forget the range before you jump there.
- The functions above do all this. You need it for units that write into the RAM by themselves, or if you program the DMA registers directly.

[copy.c](../../examples/copy.c) does it by hand, with the four registers of a channel:

```c
static int copy_by_hand(u32 *to, const u32 *from, u32 bytes, bool mistake)
{
    int r = 0;
    dma_stop(DMA_FOR_MICROPHONE);                           /* channel empty, old flag cleared */
    DMA(FROM) = (u32)from;
    DMA(TO) = (u32)to;
    DMA(LEFT) = bytes / 4;
    cache_flush();                                          /* before: what the processor has written has to be in the RAM and not only on the way there */
    DMA(CONTROL) = 0x22101;                                 /* on; words, 8 at once, no interrupt */
    if (!reg_wait(FLAGS, READY, 0, 100)) r = E_TIMEOUT;     /* never wait without a limit */
    dma_stop(DMA_FOR_MICROPHONE);
    if (!mistake) cache_forget(to, bytes);                  /* after: the cache may still know what was there before */
    return r;
}
```

```
> python examples/run.py copy
build/examples/copy.bin: 14996 bytes, 22944 in RAM
0.001 started by a restart (83)
0.215 memcpy: 279 us, meanwhile 0 rounds of the other thread. All right
0.224 dma_copy: 0, 913 us, meanwhile 14900 rounds of the other thread. All right
0.225 copy_by_hand: 0. All right
---- 225 ms: the program has given the camera back
```

DMA is not there to copy faster but to keep the processor free: while it worked, the other thread got 14 900 rounds done. (The times are those of the model, see [what it cannot tell](model.md#what-it-cannot-tell).)

**The model finds a missing `cache_forget`.** It looks at every single read of the processor and complains if a unit has written there and nobody has told the cache. Hold LEFT in this example and see:
[model.md](model.md#what-it-finds).

## The parts of a driver

The drivers of the project are built in this order; [dma.c](../../src/drivers/dma.c) and [rtc.c](../../src/drivers/rtc.c) are short enough to read them as examples.

| | |
|---|---|
| 1 | a comment: what it does, which page describes the registers, what is special |
| 2 | registers and bits as macros and `enum`, with a word about bits that nobody understands |
| 3 | an `init` that brings the unit into a known state. The program before yours may have left it running |
| 4 | the jobs: lock, start, wait with a limit, look for errors, cache, unlock |
| 5 | after an error: reset, so that the next job works |
| 6 | the functions for others in `drv.h`, with one line that says what they do, what they return, how long they take |
| 7 | the unit in the [model](#a-unit-for-the-model), and a test in `tests/` |

Only the driver knows registers. If a second file needs one of them, a function is missing in the driver.

## Traps of this chip

What is different here from what one would expect. The page behind each line has the details.

| Trap | What happens | So |
|---|---|---|
| [cache](../hardware/system.md#cache) | old data, sometimes | see above. Also: the RAM is visible at 0x00000000 and at 0x20000000, and the cache takes both for different memory. Use only the first one |
| flags that are cleared by writing 1 | `\|=` clears all of them | write only the bit that you mean |
| [interrupt controller](../hardware/system.md#controller-base-0xd0100000) | a number without a handler never goes away | block it: `irq_disable`. The kernel stops with `interrupt ... has no handler` |
| [watchdog](../hardware/system.md#watchdog) | runs already before the first instruction. Its control register ignores a write without two keys before it | feed it at once, and at least every 50 ms. With the kernel you have nothing to do |
| [0xD0000064](../hardware/system.md#system-block-0xd0000000) bit 0 | 0 = the camera is off | only with `reg_change`, and never clear this bit |
| [timers](../hardware/system.md#timers) | SYSCLK / 256 gives 562.5 counts for a millisecond, so no exact one. A new reload value of a running timer takes effect at an unknown time | use SYSCLK / 2 for exact times. Stop the timer before you write the reload value |
| [DMA](../hardware/system.md#dma) with an old flag | the next transfer looks finished at once | clear the flag before you start |
| DMA with a unit that stops asking | it waits for ever, for example when the card has been pulled out | time limit, then `dma_stop` |
| [flash chip](../hardware/flash.md#rules-while-writing) | while a command runs, nobody may read the window at 0x30000000 and 0xB0000000: no code, no data, no DMA, no interrupt (*derived*) | read it only with `flash_read`, which waits its turn, or with `flash_peek`, which tells you |
| [always-on part](../hardware/power.md#always-on-part) | slow; a second transfer destroys the first one | only with `always_on_read` and `always_on_write` |
| [converter](../hardware/power.md#converter) | the registers from +0x40 on belong to the microphone | never clear the whole unit |
| [lists of the I²C unit](../hardware/camera.md#what-the-unit-really-does) | only the first list after a reset arrives correctly (*measured*) | reset the unit before every list |
| [colour processor](../hardware/camera-isp.md#dead-dots-noise-edges) | with bits 7:5 of +0x180 = 0 it delivers one picture and stands still (*measured*) | leave the filter for noise switched on |
| [screen](../hardware/display.md#one-picture) | commands to the panel while a picture is being sent become dots | wait for the end of the picture |
| [rotator](../hardware/display.md#rotator) | source and target must be two buffers, starting at multiples of 64 | |
| [scaler](../hardware/scaler.md#formats) | cannot read RGB565: it ends early with the flags 0x32 and has read nothing (*measured*) | convert with the processor: `picture_from_rgb` |
| [scaler](../hardware/scaler.md#into-a-part-of-a-larger-picture), size and place of the result | the width is rounded up to a multiple of 8, so the lines shift; the lowest two bits of the start address are ignored (*measured*) | width a multiple of 8, address a multiple of 4 |
| **[JPEG](../hardware/jpeg.md#smaller-pictures-window-420-in-lines), grey file with bit 7 of the control register, 0x040000C0** | **the whole chip stops** (*measured*), only the watchdog helps | **never write this value.** Grey files only as a plane |
| [JPEG](../hardware/jpeg.md#control-0x23c0), decoding without bit 26 | the unit writes nothing and hangs (*measured*) | always set it. To get a hanging unit back: control = 0, then the [reset](../hardware/jpeg.md#reset) |
| [JPEG](../hardware/jpeg.md#end-and-errors), damaged file | the decoder makes a complete picture out of anything; its error flag says nothing (*measured*) | check the header before, and be ready for a wrong picture |
| [microphone](../hardware/sound.md#microphone-left-or-right) | it is on the left or on the right channel, by chance | add both, one of them is always 0 |
| words at odd addresses | the processor reads something wrong and does not stop | words at multiples of 4, half words at multiples of 2. Read data from files byte by byte |

## A unit for the model

The model knows the units that the firmware uses. If your driver uses another one, its registers only remember what was written, and nothing happens. So the driver cannot be tested, until the unit is there, too.

A unit is a small Python class. As an example time base A, a slow timer that the firmware does not need: control register 0xC0030000 with the rate in the bits 3:0, bit 13 = on, bit 14 = interrupt, bit 15 = flag, interrupt 0x22
([system.md](../hardware/system.md#timers)). This is [examples/timebase.py](../../examples/timebase.py):

```python
from parts import Block, CLOCK


class TimeBase(Block):
    """hardware/system.md, "Timers". The rates are INVENTED: they only show whether the program finds them. Nobody has measured the real ones yet"""
    base, IRQ = 0xC0030000, (0x22,)
    HZ = {0: 1, 1: 2, 2: 16, 3: 1024}

    def __init__(self, m):
        super().__init__(m); self.due = None                # time of the next flag in cycles; None = it does not run

    def write(self, o, v):
        if o: return super().write(o, v)                    # the time bases B and C: only remember
        self.r[0] = v & 0x7FFF | self.r.get(0, 0) & 0x8000 & ~v                     # writing 1 to bit 15 clears it, writing 0 leaves it
        hz = self.HZ.get(v & 15) if v & 0x2000 else None
        self.due = None if not hz else self.due or self.m.cycles + CLOCK // hz

    def next(self): return self.due

    def tick(self):
        while self.due and self.due <= self.m.cycles:
            self.due += CLOCK // self.HZ[self.r[0] & 15]
            self.r[0] |= 0x8000
            if self.r[0] & 0x4000: self.m.irq(self.IRQ[0])

    def irq_active(self, n): return self.r.get(0, 0) & 0xC000 == 0xC000
```

| | |
|---|---|
| `base` | first address of the unit; it gets the 64 KB from there on |
| `read(o)`, `write(o, v)` | the processor reads or writes the register with the offset `o`, always as a whole word. `Block` itself remembers the values in `self.r` |
| `next()` | the moment in cycles at which something will happen here; `None` = nothing. The model jumps there when the program only waits |
| `tick()` | called again and again while time passes. Here the flag gets set |
| `IRQ`, `irq_active(n)` | the numbers of the interrupts that belong to this unit; whether it still asks. When the program has cleared the flag, the answer is no, and the interrupt disappears |
| `self.m` | the camera: `m.cycles` (144 million per second), `m.irq(number)`, `m.read(address, bytes)` and `m.write(address, data)` for the RAM |
| `self.m.problem("text")` | **the most useful line.** Write it for everything that the real part would not accept: a job while the last one is still running, an address that is not a multiple of what the unit wants. A wrong driver is found on the PC then |

`-u` gives the unit to the model. [timebase.c](../../examples/timebase.c) switches on one rate after the other and counts the interrupts:

```
> python examples/run.py timebase -s 20 -u examples/timebase.py
build/examples/timebase.bin: 10140 bytes, 16672 in RAM
0.001 started by a restart (83)
0.001 the register reads 0
1.002 rate 0: 1 in one second
2.002 rate 1: 2 in one second, one every 500.000 ms
3.002 rate 2: 16 in one second, one every 62.500 ms
4.002 rate 3: 1024 in one second, one every 0.976 ms
5.002 rate 4: 0 in one second
...
```

The program finds exactly the rates that the class contains, so it works. What the real rates are is another question: [finding-out.md](finding-out.md).

If two units need each other, `self.m.part(Pins)` gives you the other one. A unit with the address of one that exists already takes its place. When a unit is good enough for everybody, it moves to `tests/parts.py`.

Next: [a program without the kernel](bare-chip.md), or [finding something out about the hardware](finding-out.md).
