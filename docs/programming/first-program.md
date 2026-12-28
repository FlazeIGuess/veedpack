# The first program, step by step

Words on the screen, a line in the log, an answer to a key. It runs on the PC, in the [model of the camera](model.md); the same file also runs on the [real camera](on-the-camera.md).
You need the [tools](tools.md) and some C. You do not need to know anything about the chip.

[Step 1: a sign of life](#step-1-a-sign-of-life) · [Step 2: the screen](#step-2-the-screen) · [Step 3: a key](#step-3-a-key) · [Before main_thread](#before-main_thread) · [How a program ends](#how-a-program-ends) · [Five rules](#five-rules) ·
[It does not work](#it-does-not-work)

## Step 1: a sign of life

Write this into a new file, `examples/mine.c`:

```c
#include "../src/drivers/drv.h"

void main_thread(void *none)
{
    (void)none;
    log_line("Hello, this is number %d", 1);
    system_restart();
}
```

Build it and run it:

```
> python examples/run.py mine
build/examples/mine.bin: 8316 bytes, 14784 in RAM
0.000 Hello, this is number 1
---- 0 ms: the program has given the camera back
```

| | |
|---|---|
| `drv.h` | all functions of the [drivers](drivers.md). It includes `kernel.h`, so the [kernel](kernel.md) is there, too |
| `main_thread` | every program has this function. The kernel calls it when everything is ready |
| `(void)none;` | the parameter is not used. Without this line the compiler warns |
| `log_line` | writes a line into the log, a piece of memory that even survives a restart. The number in front is the time since the start in seconds |
| `system_restart` | the end: the camera starts again, or the program that has started this one takes over |

The last line comes from `run.py`: when and how the program has ended.

## Step 2: the screen

```c
#include "../src/ui/gfx.h"

void main_thread(void *none)
{
    u16 *p;
    (void)none;
    power_init();
    lcd_init();
    p = mem_alloc(W * H * 2);
    if (!p) panic("no memory for a picture");
    clear(p);
    text_center(p, W / 2, 80, "Hello", LARGE, WHITE);
    lcd_show(p);
    lcd_wait();
    light_set(true);
    sleep_ms(2000);
    system_restart();
}
```

`python examples/run.py mine -p 1500:mine.png` also saves the screen after 1500 ms as a picture.

| Line | Why |
|---|---|
| `gfx.h` | the drawing functions. They only calculate dots in memory, they know nothing about the screen |
| `power_init` | while POWER is pressed, the key itself supplies the camera. This call makes sure that the camera also stays on afterwards. (The boot ROM has probably done it already, *derived*; do not rely on it) |
| `lcd_init` | starts the screen. It takes about 0.2 s, because the panel wants to be left alone for a while after it has woken up |
| `mem_alloc(W * H * 2)` | a picture is a plain array: 320 × 240 dots with 16 bits each. The dot in column x of line y is `p[y * W + x]`. Red has the upper 5 bits, green the 6 in the middle, blue the lower 5: `RGB(255, 128, 0)` puts them together |
| `if (!p)` | 0 means: not enough memory. `panic` stops the program and shows the text |
| `clear` | the memory is not empty at the beginning |
| `text_center` | picture, x of the middle, y of the upper edge, text, font, colour. More: [drivers.md](drivers.md#drawing) |
| `lcd_show` | sends the picture. It comes back while the picture is still on its way |
| `lcd_wait` | waits until the picture is there |
| `light_set` | only now the light goes on. Before, one would see what was in the memory of the panel by chance |

## Step 3: a key

The complete program is [examples/hello.c](../../examples/hello.c). This is the new part:

```c
input_init();
...
for (;;) {
    queue_get(&key_queue, &k, FOREVER);                 /* sleeps until something happens with a key */
    if (k == (KEY_PRESS | KEY_POWER)) break;
    if (k != (KEY_CLICK | KEY_OK)) continue;
    fmt(s, sizeof s, "OK: %u", ++clicks);
    log_line("%s", s);
    box(p, 0, 170, W, 24, BLACK);
    text_center(p, W / 2, 170, s, MEDIUM, ORANGE);
    lcd_show(p);
    lcd_wait();                                         /* before p is changed again */
}
```

| | |
|---|---|
| `input_init` | starts a thread that looks at the keys 100 times per second. A program does not ask the keys, it gets messages |
| `key_queue` | in these messages: one number, made of an event and a key. `KEY_CLICK \| KEY_OK` = OK was pressed and released again |
| `FOREVER` | `queue_get` lets the program sleep until a message comes. It needs no processor time meanwhile |
| `fmt` | writes a text into `s`, like `snprintf` |
| `lcd_wait` | the picture is being sent from `p` itself. Who draws into it too early sees half of the change |

`-k 1000:OK` presses OK after 1000 ms, `2000:POWER` presses POWER after 2000 ms:

```
> python examples/run.py hello -k 1000:OK 2000:POWER -p hello.png
build/examples/hello.bin: 41416 bytes, 48192 in RAM
0.001 started by a restart (83)
0.356 the picture is on the screen, 7698 KB of memory are free
1.143 OK: 1
2.034 the end
---- 2034 ms: the program has given the camera back
```

![The screen: Hello, This is my own program, OK: 1](images/hello.png)

- The click comes at 1.143 s although the key went down at 1.000 s: `run.py` holds it for 100 ms, and the driver waits until the contact does not bounce any more.
- `the picture is on the screen` after 0.356 s is the time of the model. On the camera the screen is ready after 0.228 s (*measured*).

Now change something: another colour, a number that LEFT and RIGHT make smaller and larger, a `box` that moves. The next example is [drawing.c](../../examples/drawing.c), it shows moving pictures.

## Before main_thread

You do not have to know this for your own programs, but it explains what is there when `main_thread` begins.

| | Who | |
|---|---|---|
| 1 | boot ROM of the chip, or the loader | copies the program to address 0 and jumps there |
| 2 | `_start` in `src/kernel/start.S` | the first instruction jumps to the start code. It feeds the watchdog, gives each mode of the processor its stack and sets all variables without a start value to 0 |
| 3 | `system_init` in `src/drivers/system.c` | watchdog, clock gates, voltages, priorities on the bus, cache: the [start order](../hardware/system.md#start-order) |
| 4 | `kernel_start` | interrupts, clock, log, memory |
| 5 | `kernel_run` | two threads: `idle`, which runs when nobody else wants to, and `main`, which calls your `main_thread`. Its stack has 16 KB |

No driver is started. A program calls the `..._init` functions of those that it needs, and only the drivers that it uses become part of it.

If you want to do all this yourself: [bare-chip.md](bare-chip.md).

## How a program ends

| | |
|---|---|
| `system_restart()` | the camera starts again. If the program was [loaded over USB](on-the-camera.md), the loader takes over again instead and waits for the next one |
| `power_off()` | the camera switches off |
| `return` | only the thread ends. The other threads go on, the last picture stays, and nothing else happens. Not what you want in `main_thread` |

## Five rules

1. **Wait by sleeping.** `sleep_ms`, `queue_get`, `sem_wait` let other threads work. A loop that asks again and again keeps everybody with a lower priority from working, and after 10 seconds the kernel stops the program.
2. **Look at results.** 0 or more is fine, a negative number is an error: `E_TIMEOUT`, `E_NOT_THERE` and so on in `kernel.h`.
3. **Nothing large on the stack.** The main thread has 16 KB, other threads what you give them. Pictures and buffers come from `mem_alloc`, or they are `static`.
4. **First the picture, then the light.**
5. **Do not touch a picture while it is being sent.** One picture and `lcd_wait`, or two pictures in turn, see [drivers.md](drivers.md#screen).

## It does not work

| What you see | Usually |
|---|---|
| the program stops after 3 seconds | `run.py` lets it run for 3 s. `-s 10` = 10 s |
| the screen is black | `light_set(true)` is missing, or the picture was never sent with `lcd_show` |
| keys do nothing | `input_init` is missing. Or the key was already down when the program started: such a key counts only after it has been released, so use times from 100 ms on with `-k` |
| it works in the model, but not on the camera | `power_init` is missing, or the program depends on something that [the model cannot tell](model.md#what-it-cannot-tell) |
| the screen shows "VeedPack has stopped" | a mistake that the kernel or the processor has noticed. The log says which one: [kernel.md](kernel.md#when-something-goes-wrong) |
| `The real parts would not have accepted this:` | the program runs, but on the camera it would not, or not always. What the model checks: [model.md](model.md#what-it-finds) |

Next: [more about the model](model.md), or directly [the drivers](drivers.md).
