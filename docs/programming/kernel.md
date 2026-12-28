# The kernel

Threads, time, waiting, memory, the log, and what happens after a mistake. All functions are declared in [src/kernel/kernel.h](../../src/kernel/kernel.h); `drv.h` and `gfx.h` include it. The kernel is always part of a program, nothing has to be started.

[Threads](#threads) · [Time](#time) · [Waiting for something](#waiting-for-something) · [An example](#an-example-with-everything) · [Interrupts](#interrupts) · [Memory](#memory) · [Log](#log) ·
[When something goes wrong](#when-something-goes-wrong) · [Small library](#small-library) · [Numbers](#numbers)

## Threads

A thread is a function with a stack of its own. Several threads seem to run at the same time; in fact the only processor always works for the most urgent thread that has something to do.
`main_thread` is a thread, too. Small programs need no other one, but the drivers have some of their own, for example the one that looks at the keys.

| Function | |
|---|---|
| `thread_start(name, run, arg, prio, stack_bytes)` | starts `run(arg)` in a new thread. 0 = not enough memory. The thread ends when `run` returns; its stack is given back then |
| `thread_self()` | the current thread |
| `thread_yield()` | lets others with the same priority go first. Also the way to say "I am still alive" in a very long calculation |
| `thread_get_info(index, &info)` | name, priority, size of the stack, how much of it was **never** used so far, time on the processor, state. false = there is no thread with this index |

```c
static void blink(void *none)
{
    (void)none;
    for (;;) {
        pin_write(PIN_LED, 1);
        sleep_ms(100);
        pin_write(PIN_LED, 0);
        sleep_ms(900);
    }
}
```

```c
thread_start("blink", blink, 0, PRIO_BACKGROUND, 1024);
```

| Priority | | Who |
|---|---|---|
| `PRIO_IDLE` | 0 | the idle thread, for the time when nobody wants to work |
| `PRIO_BACKGROUND` | 2 | work that may take long |
| `PRIO_MAIN` | 4 | `main_thread` |
| `PRIO_FILES` | 5 | writing files while the main thread works |
| `PRIO_CAMERA` | 7 | kept free for the camera; its driver manages without a thread at the moment |
| `PRIO_INPUT` | 9 | keys |
| `PRIO_USB` | 10 | kept free for USB |
| `PRIO_SOUND` | 12 | sound: a gap can be heard at once |

- **A larger number is more urgent.** A thread runs until it waits for something or until a more urgent one has something to do. Threads with the same priority take turns every 10 ms.
- So a thread that never waits keeps all less urgent ones from working. That is why everything waits by sleeping.
- The switch can happen between any two instructions. What two threads share needs a [lock](#waiting-for-something).
- **The size of the stack:** at least 512 bytes; 1024 are enough for simple work, `log_line` needs about 300 of them. Look at `stack_free` after a test and leave some hundred bytes. The main thread has 16 KB.

## Time

| Function | |
|---|---|
| `now_ms()` | milliseconds since the start. Starts again at 0 after 49 days |
| `now_us()` | microseconds, for short distances. Starts again at 0 after 71 minutes |
| `sleep_ms(ms)` | lets the others work for at least this long |
| `delay_us(us)` | keeps the processor busy. For the few microseconds that a unit wants between two steps. Also works with interrupts off |

Always compare **differences**, then it does not matter when the counter starts again:

```c
u32 start = now_ms();
while (now_ms() - start < 500) {
    if (queue_get(&key_queue, &k, 20)) break;               /* half a second, or a key */
}
```

The time comes from a counter with 562 500 steps per second that is never corrected, so it is as exact as the crystal of the camera. A program must not keep interrupts off for more than 116 ms, or the clock loses time.

## Waiting for something

All of these let the thread sleep until somebody wakes it. Times are in milliseconds, `FOREVER` is allowed, 0 means: only look, do not wait.

| | For | Functions |
|---|---|---|
| **semaphore** | "it has happened". A counter: `sem_post` adds one, `sem_wait` takes one away or waits | `sem_init(&s, count)`, `sem_wait(&s, ms)` (false = the time is over), `sem_post(&s)` |
| **mutex** | a lock around something that only one thread may use at a time. The same thread may lock it several times and unlock it as often | `mutex_init(&m)`, `mutex_lock(&m)`, `mutex_unlock(&m)` |
| **queue** | messages of 32 bits, one after the other. The storage belongs to the program | `queue_init(&q, storage, entries)`, `queue_put(&q, message)` (false = full, it never waits), `queue_get(&q, &message, ms)` (false = the time is over) |

- `sem_post` and `queue_put` are also allowed in interrupts. Everything that waits is not.
- A semaphore or a mutex that is a `static` variable needs no `..._init`: all 0 means "count 0" and "not locked". A queue always needs its storage.
- If several threads wait for the same thing, the most urgent one gets it.
- While a less urgent thread has a lock that a more urgent one wants, it works with the priority of the other one. So nobody in between can hold both up.
- Waiting for a mutex has no time limit. Keep it locked for a short time, and never while you wait for a key.

## An example with everything

[threads.c](../../examples/threads.c): two workers take numbers out of a queue, a lock protects the sum, a semaphore tells the main thread when everything is done. The heart of it:

```c
static void worker(void *name)                              /* ends when it returns; its stack is given back */
{
    u32 n;
    while (queue_get(&orders, &n, 100)) {                   /* false = nothing has come for 100 ms */
        u32 result = digits(n);
        sleep_ms(result);                                   /* as if it was hard work; the other threads run meanwhile */
        mutex_lock(&lock);
        sum += result;
        log_line("%s: %u -> %u, sum %u", (const char *)name, n, result, sum);
        mutex_unlock(&lock);
        sem_post(&done);
    }
    log_line("%s has nothing to do any more", (const char *)name);
}
```

```
> python examples/run.py threads
build/examples/threads.bin: 10188 bytes, 16768 in RAM
0.010 first: 1234 -> 10, sum 10
0.020 second: 2468 -> 20, sum 30
0.023 first: 3702 -> 12, sum 42
0.038 first: 6170 -> 14, sum 56
0.043 second: 4936 -> 22, sum 78
0.054 first: 7404 -> 15, sum 93
0.054 everything is done after 54 ms, the sum is 93
0.054 idle     prio  0, stack  1024, never used   960, 54 ms, ready
0.055 main     prio  4, stack 16384, never used 16096, 0 ms, running
0.055 first    prio  2, stack  1024, never used   728, 0 ms, ready
0.055 second   prio  2, stack  1024, never used   728, 0 ms, waiting
0.144 second has nothing to do any more
0.155 first has nothing to do any more
---- 256 ms: the program has given the camera back
```

Six orders that take 93 ms are done after 54 ms, because the two workers sleep at the same time.

## Interrupts

| Function | |
|---|---|
| `irq_off()`, `irq_restore(state)` | no interrupts in between, and no other thread either: `irq_off` returns the state before, `irq_restore` puts it back. For a few lines, at most some microseconds |
| `irq_set(source, handler)` | who is called when this [number](../hardware/overview.md#interrupts) comes |
| `irq_enable(source)`, `irq_disable(source)` | allows and blocks one number |

```c
u32 state = irq_off();
count++;                                                    /* a handler changes it, too */
irq_restore(state);
```

A handler clears the cause itself, is short, and never waits. How it is done: [own-driver.md](own-driver.md#interrupts). The functions around the cache, `cache_flush`, `cache_forget`, `cache_on` and `cache_off`, are explained [there](own-driver.md#dma-and-the-cache), too.

## Memory

| Function | |
|---|---|
| `mem_alloc(bytes)` | memory whose address is a multiple of 32. It is **not** empty. 0 = there is no piece that is large enough |
| `mem_free(p)` | gives it back. 0 is allowed |
| `mem_available()` | sum of all free bytes |
| `mem_largest()` | the largest free piece |

- Each piece has 32 bytes of its own in front of it, and the size is rounded up to a multiple of 32. So pieces never share a line of the cache, and DMA may write into each of them.
- Get large pieces at the start and keep them. Many small ones that come and go cut the memory into small pieces.
- If somebody writes behind the end of his piece, the next `mem_free` notices it and stops the program.

## Log

`log_line("%u pictures", n)` writes one line of at most 127 characters into a ring of 3072 bytes at a fixed place in the RAM. In front of it stands the time since the start in seconds. It never waits and is allowed everywhere, also in interrupts.

Nobody clears this memory at the start, so the last lines are still there **after a crash or a restart**, but not after the camera was off. *Whether the RAM keeps its content over a restart by the watchdog was not measured yet; after a jump
back into the [loader](on-the-camera.md) it does (measured).*

| Read it | |
|---|---|
| in the model | `examples/run.py` prints every new line |
| on the camera | `python tools/ram.py log` |
| in a program | `SURVIVOR->log`, `SURVIVOR->log_at` |

## When something goes wrong

`panic("text %u", n)` ends the program: it stores the text, shows it on the screen, waits 10 seconds and calls `system_restart()`. The kernel calls it by itself when it notices that something is wrong. Use it for things that must not happen,
and results (`E_...`) for things that can happen, for example a missing card.

[crash.c](../../examples/crash.c) makes four mistakes on purpose. OK calls a function that does not exist:

```
> python examples/run.py crash -k 1000:OK -p crash.png
build/examples/crash.bin: 40996 bytes, 47776 in RAM
0.001 started by a restart (83)
1.045 main: call of address 0
pc 00000000 lr 00004050
sp 0000fed0 cpsr 60000053
r0 00000000 0000fee0 0000b9bc 00000000
r4 0000f
---- 1120 ms: the program has stopped. The camera would start again after 10 seconds
    main: call of address 0
    pc 00000000 lr 00004050
    sp 0000fed0 cpsr 60000053
    r0 00000000 0000fee0 0000b9bc 00000000
    r4 0000ff60 0000b9ac 0000fedc 00000101
    r8 0000433c 000040f4 0000ba34 00000400
    r12 00000001
    lr = main_thread + 164
```

![The screen: VeedPack has stopped, It starts again in a few seconds, call of address 0 and the registers](images/crash.png)

| | |
|---|---|
| `main:` | the thread. `interrupt in main:` = a handler was at work |
| `pc` | where it happened |
| `lr` | mostly the place from which the function was called. Here it helps: the call was made in `main_thread` |
| `lr = main_thread + 164` | `run.py` has looked the address up. For yourself: search it in `build/NAME.map`, or see the instructions with `llvm-objdump -d build/NAME.elf` |

The other keys of the example:

| Key | Mistake | Text |
|---|---|---|
| LEFT | `mem_free` twice | `main: mem_free(ff60) from 406c: not in use` |
| RIGHT | too little stack for a thread | `small: the stack is too small (1024 bytes)` |
| SHUTTER | its own `panic` | `main: SHUTTER was pressed after 1045 ms` |

**All texts of the kernel and what they mean**

| Text | |
|---|---|
| `call of address 0` | a pointer to a function was 0 |
| `undefined instruction` | the program has jumped into data, or a stack or the code was overwritten |
| `access to a bad address`, `jump to a bad address` | the processor was told that the address does not exist. *Whether this chip reports that for every such address is unknown* |
| `hangs, pc ... lr ...` | the thread has been busy for 10 seconds without ever waiting. A calculation that really takes so long calls `thread_yield()` from time to time |
| `the stack is too small (... bytes)` | give this thread more in `thread_start`, or take large variables off its stack |
| `mem_free(...) from ...: not in use` | given back twice, or it was never a piece of memory |
| `mem_free(...) from ...: somebody has written behind its end` | an array was too short |
| `free memory at ... has been written to` | somebody still uses memory that he has given back |
| `waiting is only possible in a thread` | `sleep_ms`, `sem_wait` or `queue_get` in an interrupt |
| `mutex in an interrupt`, `mutex_unlock without mutex_lock` | what it says |
| `deadlock with ...` | two threads each have a lock that the other one wants |
| `interrupt ... has no handler` | `irq_enable` without `irq_set` |
| `interrupt ... does not end` | the handler does not clear its cause |
| `interrupt ... needs too much stack` | handlers share 4 KB |

What nobody notices: a wrong pointer that hits memory in use. If strange things happen, look at arrays first.

**After the restart** the text is still there. A program can show it:

```c
if (SURVIVOR->crash[0]) log_line("the last crash was: %s", SURVIVOR->crash);
SURVIVOR->crash[0] = 0;
```

| `struct survivor`, at 0x7FF000 | |
|---|---|
| `magic` | 0x56504B31 = the rest is ours |
| `starts` | counts starts that have not lasted for ten seconds; the recovery program uses it |
| `crashes` | number of calls of `panic` |
| `crash` | the last text |
| `log_at`, `log` | the ring of the log and the place for the next character |
| `loader` | who gets the camera after `system_restart()`, 0 = nobody |

`panic_screen(text)` draws the page. If a program does not include `src/ui/panic.c`, the screen stays as it is, and the rest works in the same way.

If even the kernel is dead, for example in an endless loop with interrupts off, nobody feeds the watchdog any more, and it restarts the chip after some time. *How long that takes was not measured.*

## Small library

| Function | |
|---|---|
| `memcpy`, `memmove`, `memset`, `memcmp`, `strlen`, `strcmp` | as in every C library |
| `fmt(out, size, "%s: %d", ...)` | writes a text into `out`, never more than `size` bytes, always with a 0 at the end. Returns the length |
| `fmt_list(out, size, f, list)` | the same with a `va_list`, for functions of your own with `...` |
| `crc32(0, data, bytes)` | the usual checksum (zip, png). Several pieces: `crc = crc32(crc, next, bytes)` |

`fmt` and `log_line` know `%d` `%u` `%x` `%c` `%s` `%%`, a width (`%5u`), leading zeros (`%05u`, `%08x`) and left-aligned (`%-10s`). There is no `%f` and no `%l`.

`kernel.h` also contains the types `u8` `s8` `u16` `s16` `u32` `s32` `u64` `s64`, the macros `COUNT(array)`, `MIN`, `MAX`, `ALIGN(n)`, `REG(address)`, and the errors:

| | | |
|---|---|---|
| `E_TIMEOUT` | −1 | it took too long |
| `E_NO_MEMORY` | −2 | |
| `E_HARDWARE` | −3 | a part does not answer or answers nonsense |
| `E_NOT_THERE` | −4 | no card, no such file |
| `E_BAD_DATA` | −5 | damaged, or not in the expected format |
| `E_FULL` | −6 | no room |
| `E_BUSY` | −7 | somebody else is using it |

## Numbers

| | |
|---|---|
| tick of the kernel | about 1 ms (timer 0). It ends waiting, feeds the watchdog and looks for threads that hang |
| clock | timer 3, runs freely |
| timers that nobody uses | 2, 6, 7. Timer 1 is used while switching off, 4 by the speaker, 5 by the boot ROM |
| stack for interrupts | 4 KB, for exceptions 2 KB |
| stack of the main thread | 16 KB |
| size of the kernel | about 8 KB of code |

How it is made: [design.md](../design.md#kernel). Next: [the drivers](drivers.md).
