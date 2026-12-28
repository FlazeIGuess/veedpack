/* VeedPack: the log, and what happens when nothing works any more */
#include "internal.h"

#define SHOW_MS 10000                                       /* time to read the text on the screen */

void log_start(void)                                        /* what is there from before the restart stays */
{
    struct survivor *s = SURVIVOR;
    if (s->magic != SURVIVOR_MAGIC) {
        memset(s, 0, sizeof *s);
        s->magic = SURVIVOR_MAGIC;
    }
    if (s->log_at >= sizeof s->log) s->log_at = 0;
}

void log_line(const char *f, ...)
{
    struct survivor *s = SURVIVOR;
    char line[128];
    u32 t = now_ms(), n = fmt(line, sizeof line, "%u.%03u ", t / 1000, t % 1000), i, state;
    va_list a;
    va_start(a, f);
    n += fmt_list(line + n, sizeof line - n, f, a);
    va_end(a);
    line[n++] = '\n';
    state = irq_off();
    for (i = 0; i < n; i++) {
        s->log[s->log_at] = line[i];
        if (++s->log_at == sizeof s->log) s->log_at = 0;
    }
    irq_restore(state);
}

__attribute__((weak)) void panic_screen(const char *text) { (void)text; }

static void wait_and_feed(u32 ms)
{
    u32 start = now_us(), last = start, t = start;
    while (t - start < ms * 1000) {
        if (t != last) watchdog_feed();                     /* only while the clock runs: otherwise the watchdog has to end this */
        last = t;
        t = now_us();
    }
}

_Noreturn void panic(const char *f, ...)
{
    static bool again;
    struct survivor *s = SURVIVOR;
    u32 n;
    va_list a;
    irq_off();
    if (again) system_restart();                            /* even showing the first one has failed */
    again = true;
    log_start();                                            /* somebody may have written over it */
    n = fmt(s->crash, sizeof s->crash, irq_running ? "interrupt in %s: " : "%s: ", thread_name());
    va_start(a, f);
    fmt_list(s->crash + n, sizeof s->crash - n, f, a);
    va_end(a);
    s->crashes++;
    log_line("%s", s->crash);
    panic_screen(s->crash);
    wait_and_feed(SHOW_MS);
    system_restart();
}

/* Called by start.S; r: r0-r12 and lr of the exception; the others belong to the interrupted program */
_Noreturn void exception_panic(u32 number, const u32 *r, u32 cpsr, u32 sp, u32 lr)
{
    static const char *const names[] = { "call of address 0", "undefined instruction", "swi", "jump to a bad address", "access to a bad address", "fiq" };
    u32 pc = !number ? 0 : r[13] - (number == 4 ? 8 : 4);
    panic("%s\npc %08x lr %08x\nsp %08x cpsr %08x\nr0 %08x %08x %08x %08x\nr4 %08x %08x %08x %08x\nr8 %08x %08x %08x %08x\nr12 %08x", names[number],
          pc, lr, sp, cpsr, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12]);
}
