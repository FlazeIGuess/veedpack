/* Test of the kernel and of system.c. It runs in the model of the camera (test_kernel.py). It needs nothing but the timers 1 and 6 and
 * reports through the log, so it could also run on the camera itself (nobody has tried that yet). */
#include "../src/drivers/drv.h"

/* What to do: all tests, or something that ends badly, or something special. test_kernel.py sets it before the start */
enum { EVERYTHING, PANIC, PANIC_IRQ, PANIC_TWICE, STACK, STACK_IRQ, FREE_TWICE, FREE_JOINED, FREE_WRONG, OVERRUN, USE_AFTER_FREE, UNDEFINED, SWI, BAD_ADDRESS, BAD_JUMP,
       NULL_CALL, NULL_CALL_IRQ, UNLOCK, DEADLOCK, WAIT_IRQ, LOCK_IRQ, NO_HANDLER, NO_SOURCE, STORM, HANG, LOST, RESTART, CLOCK, LOG, WRAP, BUSY };
__attribute__((section(".data"))) u32 job;
struct { volatile u32 done, failed, stage, us; } result;    /* stage: a mark of the special jobs, us: the time belonging to it */

static const char *test;                                    /* its name */
static u32 test_failed;

static void failed(u32 line, const char *what, u32 value)
{
    result.failed++;
    if (test_failed++ < 3) log_line("FAILED %s, line %u: %s (%u = %x)", test, line, what, value, value);
}
#define CHECK(x) do { if (!(x)) failed(__LINE__, #x, 0); } while (0)
#define BETWEEN(x, low, high) do { u32 v_ = (x); if (v_ < (low) || v_ > (high)) failed(__LINE__, #x, v_); } while (0)
#define EQUAL(x, y) BETWEEN(x, y, y)

/* ---------------------------------------------------------------- helpers */

static u32 rnd(u32 *x) { *x ^= *x << 13; *x ^= *x >> 17; *x ^= *x << 5; return *x; }

static void compute_ms(u32 ms)                              /* keeps the processor busy; looks at the clock rarely, because that is what makes the model slow */
{
    u32 t = now_ms(), i;
    while (now_ms() - t < ms) for (i = 0; i < 1000; i++) __asm__ volatile("nop");
}

#define TIMER(n, o) REG(0xC0020000 + (n) * 0x20 + (o))      /* 1 or 6, so that both halves of the interrupt controller are used */
#define FLAG 0x8000
#define RUNS 0x6060                                         /* 72 steps per microsecond, with interrupt */
static u32 timer_source(u32 n) { return n == 1 ? 0x31 : 0x18; }

static void timer_start(u32 n, u32 steps, void (*handler)(void))
{
    TIMER(n, 0) = 0;
    TIMER(n, 8) = 0x10000 - steps;
    TIMER(n, 0) = FLAG;
    irq_set(timer_source(n), handler);
    irq_enable(timer_source(n));
    TIMER(n, 0) = RUNS;
}

static void timer_stop(u32 n)
{
    TIMER(n, 0) = FLAG;
    irq_disable(timer_source(n));
}

static struct sem done;                                     /* posted by every helper thread at its end */
static void all_done(u32 n) { while (n--) CHECK(sem_wait(&done, 5000)); }

static char order[64];                                      /* what happened, in the right order */
static void note(char c)
{
    u32 state = irq_off(), n = strlen(order);
    if (n < sizeof order - 1) { order[n] = c; order[n + 1] = 0; }
    irq_restore(state);
}
static bool happened(const char *what)
{
    bool same = !strcmp(order, what);
    if (!same) log_line("order is \"%s\", not \"%s\"", order, what);
    order[0] = 0;
    return same;
}

static u32 prio_of(const char *name)
{
    struct thread_info t;
    u32 i;
    for (i = 0; thread_get_info(i, &t); i++) if (!strcmp(t.name, name)) return t.prio;
    return 99;
}

/* ---------------------------------------------------------------- library */

static void fmt_is(const char *want, const char *f, ...)
{
    char out[80];
    va_list l;
    u32 n;
    va_start(l, f);
    n = fmt_list(out, sizeof out, f, l);
    va_end(l);
    if (!strcmp(out, want) && n == strlen(want)) return;
    failed(__LINE__, want, n);
    log_line("fmt gave: %s", out);
}

static void test_fmt(void)
{
    char small[8] = "???????";
    fmt_is("0 -1 2147483647 -2147483648", "%d %d %d %d", 0, -1, 0x7FFFFFFF, 0x80000000);
    fmt_is("0 4294967295 7f 0 ffffffff deadbeef", "%u %u %x %x %x %x", 0, 0xFFFFFFFF, 0x7F, 0, 0xFFFFFFFF, 0xDEADBEEF);
    fmt_is("[   42][42   ][00042][-0042][  -42][-42  ][123456]", "[%5d][%-5d][%05d][%05d][%5d][%-5d][%3u]", 42, 42, 42, -42, -42, -42, 123456);
    fmt_is("[00ff][  ff][ff  ][ab]", "[%04x][%4x][%-4x][%1x]", 0xFF, 0xFF, 0xFF, 0xAB);
    fmt_is("a%b [xyz] [  xyz] [xyz  ] [xyz]", "%c%%%c [%s] [%5s] [%-5s] [%2s]", 'a', 'b', "xyz", "xyz", "xyz", "xyz");
    fmt_is("100% (null) ", "%d%% %s %s", 100, (char *)0, "");
    fmt_is("12:05:09", "%u:%02u:%02u", 12, 5, 9);
    fmt_is("ends with %", "ends with %");
    CHECK(fmt(small, 5, "%s", "abcdefgh") == 4 && !strcmp(small, "abcd") && small[5] == '?');       /* cut, and nothing behind the end */
    CHECK(fmt(small, 1, "xyz") == 0 && small[0] == 0 && small[1] == 'b');
    CHECK(fmt(small + 5, 0, "xyz") == 0 && small[5] == '?');
}

static void test_crc(void)
{
    static const u8 zero[4];
    CHECK(crc32(0, "123456789", 9) == 0xCBF43926);
    CHECK(crc32(crc32(0, "1234", 4), "56789", 5) == 0xCBF43926);
    CHECK(crc32(0, zero, 4) == 0x2144DF1C && crc32(0, zero, 0) == 0);
}

static u8 a[2100], b[2100];
static void fill_both(u32 *x) { u32 i; for (i = 0; i < sizeof a; i++) a[i] = b[i] = rnd(x) >> 8; }
static bool same(void) { u32 i; for (i = 0; i < sizeof a; i++) if (a[i] != b[i]) return false; return true; }

static void test_memory(void)                               /* compared with the simplest possible way to do it; what is around must not change */
{
    u32 x = 5, i, k;
    for (i = 0; i < 480; i++) {
        u32 n = rnd(&x) % (i % 3 ? 80 : 900), to = 1000 + rnd(&x) % 8, from;
        switch (i % 4) {
        case 0: from = rnd(&x) % 100; break;                /* far away */
        case 1: from = to + rnd(&x) % 80; break;            /* overlapping in both directions */
        case 2: from = to - rnd(&x) % 80; break;
        default: from = to - rnd(&x) % 20 * 4;
        }
        if (i % 8 >= 4) { to &= ~3; from &= ~3; }           /* the fast ways */
        fill_both(&x);
        if (from < to) for (k = n; k--; ) b[to + k] = b[from + k]; else for (k = 0; k < n; k++) b[to + k] = b[from + k];
        CHECK((i % 4 ? memmove : memcpy)(a + to, a + from, n) == a + to);
        if (!same()) failed(__LINE__, "copied wrongly", from << 16 | to);
        for (k = 0; k < n; k++) b[to + k] = (u8)i;
        CHECK(memset(a + to, i | 0x5500, n) == a + to);
        if (!same()) failed(__LINE__, "filled wrongly", n);
    }
    fill_both(&x);
    for (i = 0; i < 40; i++) {
        CHECK(memcmp(a + i, b + i, 64) == 0);
        b[i + 20] ^= 0x80;
        CHECK(memcmp(a + i, b + i, 20) == 0 && (memcmp(a + i, b + i, 64) < 0) == (a[i + 20] < b[i + 20]) && memcmp(a, b, 64) != 0);
        b[i + 20] ^= 0x80;
    }
    CHECK(strlen("") == 0 && strlen("12345") == 5);
    CHECK(strcmp("abc", "abc") == 0 && strcmp("abc", "abd") < 0 && strcmp("abc", "ab") > 0 && strcmp("", "\xFF") < 0);
}

static void test_division(void)                             /* q * d + r == n with r < d can only be right in one way */
{
    volatile u64 big = ~0ull, zero = 0, ten = 10, q0, r0;
    volatile s64 low = -(1ll << 62) * 2, minus = -10, one = -1;
    volatile s32 seven = -7, two = 2;
    u32 x = 9, i, bad = 0;
    for (i = 0; i < 4000; i++) {
        volatile u64 n = (u64)rnd(&x) << 32 | rnd(&x), d = (u64)rnd(&x) << 32 | rnd(&x);
        u64 q, r;
        s64 sq, sr;
        n >>= rnd(&x) % 64;
        d >>= rnd(&x) % 64;
        if (!d) d = 1;
        q = n / d; r = n % d;
        if (q * d + r != n || r >= d) bad++;
        if (i & 1) n = -n;
        if (i & 2) d = -d;
        sq = (s64)n / (s64)d; sr = (s64)n % (s64)d;
        if ((u64)sq * d + (u64)sr != n || (sr < 0 ? -(u64)sr : (u64)sr) >= ((s64)d < 0 ? -d : d) || (sr && (sr < 0) != ((s64)n < 0))) bad++;
    }
    EQUAL(bad, 0u);
    CHECK(big / ten == 1844674407370955161ull && big % ten == 5 && big / big == 1 && zero / big == 0);
    CHECK(low / minus == 922337203685477580ll && low % minus == -8 && low / one == low);
    q0 = big / zero; r0 = ten % zero;                       /* not in one expression, the compiler knows that this must not happen */
    CHECK(q0 == ~0ull && r0 == 10);
    CHECK(seven / two == -3 && seven % two == -1);
}

/* ---------------------------------------------------------------- time */

static void test_sleep(void)
{
    static const u8 ms[] = { 1, 2, 3, 5, 10, 33, 100 };
    u32 i, k, worst = 0, x = 1;
    for (i = 0; i < 5; i++) for (k = 0; k < COUNT(ms); k++) {
        u32 t, d;
        delay_us(rnd(&x) % 1000);                           /* begin anywhere between two ticks */
        t = now_us();
        sleep_ms(ms[k]);
        d = now_us() - t;
        CHECK(d >= ms[k] * 1000u);
        worst = MAX(worst, d - ms[k] * 1000);
    }
    CHECK(worst < 1300);                                    /* a tick, and the model looks at the clock only every 0.28 ms */
    log_line("sleep_ms: never too short, at most %u us too long", worst);
}

static void test_delay(void)
{
    u32 state = irq_off(), t = now_us(), ms = now_ms(), us;
    delay_us(250000);                                       /* the counter of the clock starts again twice meanwhile */
    us = now_us() - t;
    ms = now_ms() - ms;
    irq_restore(state);
    BETWEEN(us, 250000u, 251300u);
    BETWEEN(ms, 250u, 252u);
}

/* ---------------------------------------------------------------- interrupts */

static volatile u32 kicks;
static void count_kicks(void) { TIMER(6, 0) = RUNS | FLAG; kicks++; }

static void test_interrupts(void)
{
    u32 state, n;
    kicks = 0;
    timer_start(6, 2000, count_kicks);                      /* every 28 us */
    compute_ms(3);                                          /* more than 2. The model loses some at the start of the timer */
    BETWEEN(kicks, 60u, 110u);
    state = irq_off();
    n = kicks;
    compute_ms(2);                                          /* now_ms switches them off and on again, but not for somebody who has them off */
    EQUAL(kicks, n);
    irq_restore(state);
    compute_ms(1);
    CHECK(kicks > n);
    irq_disable(timer_source(6));
    n = kicks;
    compute_ms(2);
    EQUAL(kicks, n);
    irq_enable(timer_source(6));
    compute_ms(1);
    CHECK(kicks > n);
    timer_stop(6);
}

/* ---------------------------------------------------------------- threads */

static void letter(void *c) { note((u32)c); }

static void test_priorities(void)
{
    thread_start("a", letter, (void *)'a', 1, 0);
    thread_start("b", letter, (void *)'b', 3, 0);
    thread_start("c", letter, (void *)'c', 2, 0);
    thread_start("d", letter, (void *)'d', 6, 0);           /* the only one more urgent than this thread */
    thread_start("e", letter, (void *)'e', 4, 0);           /* the same priority: has to wait */
    note('-');
    thread_yield();
    note('-');
    sleep_ms(2);
    CHECK(happened("d-e-bca"));
}

static struct sem go;
static volatile u32 stage, seen;

static void stage_1(void) { TIMER(1, 0) = RUNS | FLAG; stage = 1; sem_post(&go); }
static void stage_2(void *none)
{
    (void)none;
    while (sem_wait(&go, 100)) { if (stage == 1) seen++; stage = 2; }
    sem_post(&done);
}

static void test_preemption(void)                           /* nothing of the interrupted thread may run between stage 1 and 2 */
{
    u32 i, late = 0, runs = 0;
    sem_init(&go, 0);
    seen = stage = 0;
    thread_start("urgent", stage_2, 0, 9, 0);
    timer_start(1, 7000, stage_1);
    for (i = 0; i < 500000; i++) {
        u32 s = stage;
        if (s == 1) late++;
        if (s == 2) { stage = 0; runs++; }
    }
    timer_stop(1);
    EQUAL(late, 0u);
    CHECK(runs > 300);
    CHECK(seen >= runs);
    all_done(1);
    log_line("preemption: %u interrupts, the urgent thread always ran at once", runs);
}

static void test_switch_at_restore(void)                    /* irq_off also protects against other threads */
{
    u32 state;
    sem_init(&go, 0);
    thread_start("urgent", stage_2, 0, 9, 0);
    state = irq_off();
    stage = 1;
    sem_post(&go);
    CHECK(stage == 1);
    irq_restore(state);
    CHECK(stage == 2);
    all_done(1);
}

static volatile u32 runner, turn_began, turns, shortest, longest, wrong;
static volatile bool enough;

static void hog(void *number)                               /* three of them, 0 to 2 */
{
    u32 me = (u32)number, state, t, i;
    for (i = 0; i < 2000000 && !enough; i++) {
        if (runner == me) continue;
        state = irq_off();                                  /* its turn has just begun */
        t = now_us() - turn_began;
        turn_began += t;
        if (turns++ && !enough) { shortest = MIN(shortest, t); longest = MAX(longest, t); if (me != (runner + 1) % 3) wrong++; }
        runner = me;
        irq_restore(state);
    }
    enough = true;                                          /* the others would get longer turns now */
    sem_post(&done);
}

static void test_round_robin(void)
{
    u32 i;
    turns = longest = wrong = enough = 0;
    shortest = runner = ~0u;
    for (i = 0; i < 3; i++) thread_start("hog", hog, (void *)i, 3, 0);
    all_done(3);
    BETWEEN(shortest, 9900u, 10100u);
    BETWEEN(longest, 9900u, 10100u);
    EQUAL(wrong, 0u);
    CHECK(turns > 40);
    log_line("round robin: %u turns of %u to %u us, always in the same order", turns, shortest, longest);
}

static u32 sum;
static void short_life(void *arg)
{
    u32 n = (u32)arg, state;
    if (n % 3 == 0) sleep_ms(n % 4);
    if (n % 3 == 1) mem_free(mem_alloc(n));
    state = irq_off();
    sum += n;
    irq_restore(state);
    sem_post(&done);
}

static void test_many_threads(void)
{
    struct thread_info t;
    u32 before, i;
    sleep_ms(3);
    before = mem_available();
    sum = 0;
    for (i = 0; i < 600; i++) {
        if (!thread_start("short", short_life, (void *)i, 1 + i % 8, 512 + i % 5 * 200)) failed(__LINE__, "thread_start", i);
        if (i % 25 == 24) sleep_ms(1);
    }
    all_done(600);
    CHECK(!thread_start("huge", letter, 0, 1, 0x1000000));
    sleep_ms(3);                                            /* the idle thread gives the memory back */
    EQUAL(sum, 600u * 599 / 2);
    EQUAL(mem_available(), before);
    for (i = 0; thread_get_info(i, &t); i++) ;
    EQUAL(i, 2u);
    log_line("threads: 600 started and ended, %u bytes free as before", before);
}

static void nap(void *none) { (void)none; sleep_ms(20); }
static void use_stack(void *none) { volatile u8 s[700]; u32 i; (void)none; for (i = 0; i < sizeof s; i++) s[i] = i; sem_wait(&go, 20); }

static void test_info(void)
{
    struct thread_info t[5];
    u32 i, before;
    sem_init(&go, 0);
    thread_start("nap", nap, 0, 5, 512);
    thread_start("stack", use_stack, 0, 5, 1024);
    compute_ms(10);
    for (i = 0; i < 5 && thread_get_info(i, &t[i]); i++) ;
    EQUAL(i, 4u);
    CHECK(!strcmp(t[0].name, "idle") && t[0].prio == PRIO_IDLE && !strcmp(t[0].state, "ready"));
    CHECK(!strcmp(t[1].name, "main") && t[1].prio == PRIO_MAIN && !strcmp(t[1].state, "running"));
    CHECK(!strcmp(t[2].name, "nap") && t[2].stack_size == 512 && !strcmp(t[2].state, "sleeping"));
    CHECK(!strcmp(t[3].name, "stack") && t[3].stack_size == 1024 && !strcmp(t[3].state, "waiting"));
    BETWEEN(t[2].stack_free, 200u, 440u);
    BETWEEN(t[3].stack_free, 64u, 1024u - 700);
    before = t[1].run_ms;
    compute_ms(50);
    thread_get_info(1, &t[1]);
    BETWEEN(t[1].run_ms - before, 49u, 51u);
    sleep_ms(30);
    log_line("stacks: a sleeping thread has used %u bytes, the tests %u of %u", 512 - t[2].stack_free, t[1].stack_size - t[1].stack_free, t[1].stack_size);
}

/* ---------------------------------------------------------------- waiting */

static struct sem s;
static void post_later(void *ms) { sleep_ms((u32)ms); sem_post(&s); }
static void wait_for_s(void *c) { note(sem_wait(&s, (u32)c == 'x' ? 10 : 1000) ? (u32)c : '0'); }

static void test_semaphore(void)
{
    u32 t;
    sem_init(&s, 2);
    CHECK(sem_wait(&s, 0) && sem_wait(&s, FOREVER) && !sem_wait(&s, 0));
    t = now_us();
    CHECK(!sem_wait(&s, 20));
    BETWEEN(now_us() - t, 20000u, 21300u);
    thread_start("post", post_later, (void *)5, 3, 0);
    t = now_us();
    CHECK(sem_wait(&s, 50));
    BETWEEN(now_us() - t, 5000u, 6600u);
    thread_start("post", post_later, (void *)5, 3, 0);
    CHECK(sem_wait(&s, FOREVER));
    /* the most urgent one first, equal ones in the order they came; x gives up before that */
    thread_start("a", wait_for_s, (void *)'a', 5, 0);
    thread_start("b", wait_for_s, (void *)'b', 6, 0);
    thread_start("x", wait_for_s, (void *)'x', 7, 0);
    thread_start("c", wait_for_s, (void *)'c', 5, 0);
    thread_start("d", wait_for_s, (void *)'d', 8, 0);
    sleep_ms(15);
    for (t = 0; t < 4; t++) sem_post(&s);
    CHECK(happened("0dbac"));
    EQUAL(s.count, 0u);
    sem_post(&s);
    EQUAL(s.count, 1u);
}

static u32 storage[4];
static struct queue q;
static void put_later(void *message) { sleep_ms(5); queue_put(&q, (u32)message); }
static void take(void *c) { u32 m; if (queue_get(&q, &m, 100)) { note((u32)c); note('0' + m); } }

static void test_queue(void)
{
    u32 m = 7, i, t, in = 100, out = 100;
    queue_init(&q, storage, COUNT(storage));
    CHECK(!queue_get(&q, &m, 0) && m == 7);
    for (i = 0; i < 50; i++) {                              /* all fill levels at all places */
        u32 n = i % 5;
        while (n--) if (q.count < 4) CHECK(queue_put(&q, in++)); else CHECK(!queue_put(&q, 0));
        for (n = i % 3 + 1; n--; ) if (out < in) CHECK(queue_get(&q, &m, FOREVER) && m == out++); else CHECK(!queue_get(&q, &m, 0));
    }
    while (out < in) CHECK(queue_get(&q, &m, 0) && m == out++);
    t = now_us();
    CHECK(!queue_get(&q, &m, 20));
    BETWEEN(now_us() - t, 20000u, 21300u);
    thread_start("put", put_later, (void *)1234, 3, 0);
    CHECK(queue_get(&q, &m, 50) && m == 1234 && q.count == 0);
    thread_start("a", take, (void *)'a', 5, 0);
    thread_start("b", take, (void *)'b', 6, 0);
    CHECK(queue_put(&q, 1) && queue_put(&q, 2));
    CHECK(happened("b1a2"));
}

static void test_zero(void)                                 /* nobody has initialised these */
{
    static struct sem sem;
    static struct mutex mutex;
    static struct queue queue;
    u32 m;
    CHECK(!sem_wait(&sem, 2));
    sem_post(&sem);
    CHECK(sem_wait(&sem, FOREVER));
    mutex_lock(&mutex);
    CHECK(mutex.owner == thread_self());
    mutex_unlock(&mutex);
    CHECK(!mutex.owner);
    CHECK(!queue_put(&queue, 1) && !queue_get(&queue, &m, 2));                       /* without storage it is always full and always empty */
}

/* ---------------------------------------------------------------- mutexes */

static struct mutex m1, m2;

static void low(void *none) { (void)none; mutex_lock(&m1); note('l'); compute_ms(20); note('L'); mutex_unlock(&m1); note('.'); }
static void medium(void *none) { (void)none; note('m'); compute_ms(30); note('M'); }
static void high(void *none) { (void)none; mutex_lock(&m1); note('h'); mutex_unlock(&m1); }

static void test_inheritance(void)
{
    mutex_init(&m1);
    mutex_lock(&m1);                                        /* the same thread several times */
    mutex_lock(&m1);
    mutex_unlock(&m1);
    CHECK(m1.owner == thread_self());
    mutex_unlock(&m1);
    CHECK(!m1.owner && !m1.depth);

    thread_start("low", low, 0, 1, 0);
    sleep_ms(5);
    thread_start("medium", medium, 0, 2, 0);
    thread_start("high", high, 0, 3, 0);
    sleep_ms(5);
    EQUAL(prio_of("low"), 3u);                              /* while high waits for it */
    sleep_ms(80);
    CHECK(happened("lLhmM."));                              /* without inheritance medium would come before L */
}

static void chain_a(void *none) { (void)none; mutex_lock(&m1); sem_wait(&go, FOREVER); mutex_unlock(&m1); note('a'); }
static void chain_b(void *none) { (void)none; mutex_lock(&m2); mutex_lock(&m1); mutex_unlock(&m1); mutex_unlock(&m2); note('b'); }
static void want(void *m) { mutex_lock(m); note(m == &m1 ? '1' : '2'); mutex_unlock(m); }

static void test_chain(void)                                /* 2 waits for b, b waits for a, a waits for this thread */
{
    sem_init(&go, 0);
    thread_start("a", chain_a, 0, 5, 0);
    thread_start("b", chain_b, 0, 6, 0);
    CHECK(prio_of("a") == 6 && prio_of("b") == 6);
    thread_start("2", want, &m2, 7, 0);
    CHECK(prio_of("a") == 7 && prio_of("b") == 7);
    sem_post(&go);
    CHECK(happened("2ba"));
}

static void nested(void *none)                              /* holds two mutexes that two different threads want */
{
    (void)none;
    mutex_lock(&m1);
    mutex_lock(&m2);
    sem_wait(&go, FOREVER);
    EQUAL(prio_of("nested"), 9u);
    mutex_unlock(&m2);
    EQUAL(prio_of("nested"), 8u);
    mutex_unlock(&m1);
    EQUAL(prio_of("nested"), 5u);
    note('n');
}

static void test_nested(void)
{
    sem_init(&go, 0);
    thread_start("nested", nested, 0, 5, 1024);
    thread_start("one", want, &m1, 8, 0);
    thread_start("two", want, &m2, 9, 0);
    sem_post(&go);
    CHECK(happened("21n"));
}

static volatile u32 shared, held;
static void crowd(void *seed)                               /* many threads want one mutex; meanwhile nobody else may write to shared */
{
    u32 x = (u32)seed, i;
    for (i = 0; i < 150; i++) {
        rnd(&x);
        mutex_lock(&m1);
        shared = x;
        if (x % 4 == 0) thread_yield(); else delay_us(x % 50);
        if (x % 32 == 1) sleep_ms(1);
        if (shared != x) wrong++;
        held++;
        mutex_unlock(&m1);
        if (x % 8 == 2) sleep_ms(1);
    }
    sem_post(&done);
}

static void test_crowd(void)
{
    u32 i;
    wrong = held = 0;
    for (i = 0; i < 4; i++) thread_start("crowd", crowd, (void *)(i * 1000 + 1), 1 + i / 2, 0);
    all_done(4);
    EQUAL(wrong, 0u);
    EQUAL(held, 600u);
    CHECK(!m1.owner && !m1.depth && !m1.w.first);
}

/* ---------------------------------------------------------------- posting from interrupts */

static volatile u32 posts, refused, next_message;
static void produce(void)
{
    TIMER(1, 0) = RUNS | FLAG;
    if (posts >= 2000) return;
    posts++;
    sem_post(&s);
    if (queue_put(&q, next_message)) next_message++; else refused++;
}
static void hog_40(void *none) { (void)none; compute_ms(40); }

static void test_posting(void)
{
    u32 i, m = 0, bad = 0;
    sem_init(&s, 0);
    queue_init(&q, storage, COUNT(storage));
    posts = refused = next_message = 0;
    thread_start("hog", hog_40, 0, 2, 0);
    timer_start(1, 6000, produce);
    for (i = 0; i < 1500; i++) if (!queue_get(&q, &m, 100) || m != i) bad++;
    EQUAL(bad, 0u);
    EQUAL(refused, 0u);
    while (posts < 2000) sleep_ms(1);                       /* now nobody takes the messages */
    timer_stop(1);
    CHECK(refused > 0 && q.count == 4);
    for (; q.count; i++) CHECK(queue_get(&q, &m, 0) && m == i);
    EQUAL(next_message + refused, 2000u);
    for (i = 0; sem_wait(&s, 0); i++) ;
    EQUAL(i, 2000u);
    log_line("posting: 2000 interrupts, nothing lost, %u messages refused by a full queue", refused);
}

/* All registers and the flags have to survive any interruption. Timer 1 interrupts at random moments and wakes threads, which may
 * interrupt others. */
void hold(const u32 *want, u32 *found);                     /* registers.S */
static struct sem kick[2];
static u32 dice, holds[4];

static void random_kick(void)
{
    TIMER(1, 0) = RUNS | FLAG;
    TIMER(1, 8) = 0x10000 - (100 + rnd(&dice) % 4000);
    kicks++;
    if (dice >> 16 & 1) sem_post(&kick[dice >> 17 & 1]);
}

static void holder(void *number)
{
    u32 me = (u32)number, x = 1000 + me, want[15], found[15], i;
    while (!enough) {
        for (i = 0; i < 15; i++) want[i] = rnd(&x);
        hold(want, found);
        if (((want[14] ^ found[14]) & 0xF0000000) || memcmp(want, found, 14 * 4)) wrong++;
        holds[me]++;
        if (me >= 2) sem_wait(&kick[me - 2], 3);
        else if (x % 16 == 0) thread_yield();
    }
    sem_post(&done);
}

static void test_registers(void)
{
    u32 i;
    dice = 77;
    kicks = wrong = enough = 0;
    timer_start(1, 1000, random_kick);
    for (i = 0; i < 4; i++) thread_start("holder", holder, (void *)i, i < 2 ? 2 : i + 1, 1024);
    while (kicks < 15000) sleep_ms(10);
    enough = true;
    timer_stop(1);
    all_done(4);
    EQUAL(wrong, 0u);
    log_line("registers: %u random interrupts, %u checks, %u wrong", kicks, holds[0] + holds[1] + holds[2] + holds[3], wrong);
}

/* ---------------------------------------------------------------- memory */

static volatile u32 allocations;

static void stress(void *seed)
{
    struct { u8 *p; u32 bytes; } slot[30];
    u32 x = (u32)seed, i, k;
    u8 mark;
    memset(slot, 0, sizeof slot);
    for (i = 0; i < 2000 + COUNT(slot); i++) {
        k = i < 2000 ? rnd(&x) % COUNT(slot) : i - 2000;    /* at the end give everything back */
        mark = k + (u32)seed * 50;
        if (slot[k].p) {
            u8 *p = slot[k].p, *end = p + slot[k].bytes;
            while (p < end && *p == mark) p++;
            if (p < end) wrong++;
            mem_free(slot[k].p);
            slot[k].p = 0;
        } else if (i < 2000) {
            slot[k].bytes = 1 + rnd(&x) % (x >> 28 ? 300 : 40000);
            slot[k].p = mem_alloc(slot[k].bytes);
            if (!slot[k].p || (u32)slot[k].p % 32) { wrong++; continue; }
            memset(slot[k].p, mark, slot[k].bytes);
            allocations++;
        }
        if (x % 16 == 0) sem_wait(&kick[x >> 8 & 1], 1);
    }
    sem_post(&done);
}

static void test_heap(void)
{
    u32 before, largest, i, n = 0;
    void *p, **list = 0;
    sleep_ms(3);
    before = mem_available();
    largest = mem_largest();
    EQUAL(before, largest);                                 /* one piece */
    wrong = allocations = kicks = 0;
    timer_start(1, 1000, random_kick);
    for (i = 0; i < 3; i++) thread_start("stress", stress, (void *)(i + 1), 1 + i, 1024);
    all_done(3);
    timer_stop(1);
    sleep_ms(3);
    EQUAL(wrong, 0u);
    EQUAL(mem_available(), before);
    EQUAL(mem_largest(), largest);
    log_line("heap: %u pieces of random size by 3 threads, then %u KB in one piece again", allocations, largest / 1024);

    CHECK(!mem_alloc(largest + 1) && !mem_alloc(0xFFFFFFFF) && !mem_alloc(0xFFFFFFE0));
    CHECK((p = mem_alloc(largest)) && !mem_available() && !mem_alloc(1));
    mem_free(p);
    mem_free(0);
    CHECK((p = mem_alloc(0)));
    mem_free(p);
    while ((p = mem_alloc(50000))) { *(void ***)p = list; list = p; n++; }          /* until nothing is left */
    EQUAL(n, (largest + 32) / (50016 + 32));
    while ((p = list)) { list = *(void ***)p; mem_free(p); }
    EQUAL(mem_available(), before);
}

/* The model complains if the processor reads what the DMA has written without forgetting it */
#define DMA(o) REG(0xD0300000 + (o))                        /* channel 0 */
static void test_cache(void)
{
    u32 *from = mem_alloc(4096), *to = mem_alloc(4096), i, x = 3;
    for (i = 0; i < 1024; i++) { from[i] = rnd(&x); to[i] = 0; }
    cache_forget(from, 16);                                 /* without this the model believes that nothing has been read since cache_on() */
    DMA(0) = 0x200;
    DMA(0x1FC) = 1;
    DMA(4) = (u32)(from + 3);
    DMA(8) = (u32)(to + 3);
    DMA(12) = 1000;
    DMA(0x10) = DMA(0x14) = DMA(0x18) = 0;
    cache_flush();
    DMA(0) = 0x22109;                                       /* words, 8 at once */
    while (!(DMA(0x1FC) & 1)) ;
    DMA(0x1FC) = 1;
    DMA(0) = 0x200;
    cache_forget(to + 3, 4000);
    for (i = 0; i < 1024; i++) if (to[i] != (i >= 3 && i < 1003 ? from[i] : 0)) break;
    EQUAL(i, 1024u);
    mem_free(from);
    mem_free(to);
    EQUAL(system_clock(), 144000000u);
}

/* ---------------------------------------------------------------- how fast? only to know it */

static void bounce(void *none) { (void)none; while (sem_wait(&go, 100)) { } sem_post(&done); }
static u32 loop_us(void) { u32 i, t = now_us(); for (i = 0; i < 1000000; i++) __asm__ volatile("nop"); return now_us() - t; }
#define US(times, what) ({ u32 i_, t_ = now_us(); for (i_ = 0; i_ < (times); i_++) { what; } now_us() - t_; })

static void test_speed(void)                                /* the model counts 72 instructions in a microsecond, whatever they are */
{
    u8 *p = mem_alloc(204800);
    u32 plain, us;
    sem_init(&go, 0);
    thread_start("bounce", bounce, 0, 9, 0);
    log_line("instructions: %u for sem_post with a switch to the other thread and back", US(20000, sem_post(&go)) * 72 / 20000);
    log_line("instructions: %u for mem_alloc + mem_free", US(20000, mem_free(mem_alloc(100))) * 72 / 20000);
    log_line("instructions: %u per KB for memcpy, %u for memset, %u for crc32", US(40, memcpy(p, p + 102400, 102400)) * 72 / 4000, US(40, memset(p, 1, 102400)) * 72 / 4000,
             US(4, crc32(0, p, 102400)) * 72 / 400);
    plain = loop_us();
    kicks = 0;
    timer_start(6, 2000, count_kicks);
    us = loop_us() - plain;
    timer_stop(6);
    log_line("instructions: %u for an interrupt", us * 72 / kicks);
    mem_free(p);
    all_done(1);
}

/* ---------------------------------------------------------------- jobs that end in panic */

static void deep(void *n) { volatile u32 fill[8]; fill[0] = (u32)n; sleep_ms(1); if (fill[0]) deep((void *)(fill[0] - 1)); fill[1] = fill[0]; }
static void deep_interrupt(void) { volatile u8 big[5000]; u32 i; TIMER(1, 0) = RUNS | FLAG; for (i = 0; i < sizeof big; i++) big[i] = 1; }
static void irq_panic(void) { panic("bad %s", "handler"); }
static void irq_wait(void) { sem_init(&s, 0); sem_wait(&s, 1); }
static void irq_lock(void) { mem_alloc(10); }
static void (*volatile nowhere)(u32, u32, u32);
static void irq_null(void) { nowhere(0, 0, 0); }
static void irq_never_clears(void) { kicks++; }
static void lock_other_way(void *none) { (void)none; mutex_lock(&m1); sleep_ms(5); mutex_lock(&m2); }
static void endless(void *none) { (void)none; for (;;) __asm__ volatile("nop"); }

static void accident(void)
{
    u32 *p = mem_alloc(100), *p2 = mem_alloc(100), i;
    sleep_ms(3);
    switch (job) {
    case PANIC: case PANIC_TWICE: panic("reason %u", 42);
    case PANIC_IRQ: timer_start(1, 1000, irq_panic); break;
    case STACK: thread_start("deep", deep, (void *)1000, 3, 600); break;
    case STACK_IRQ: timer_start(1, 1000, deep_interrupt); break;
    case FREE_TWICE: mem_free(p); mem_free(p); break;
    case FREE_JOINED: mem_free(p); mem_free(p2); mem_free(p2); break;
    case FREE_WRONG: mem_free(p + 8); break;
    case OVERRUN: for (i = 0; i <= 128 / 4; i++) p[i] = i; mem_free(p); break;
    case USE_AFTER_FREE: mem_free(p); for (i = 0; i < 8; i++) p[i - 8] = 0; mem_alloc(1000); break;
    case UNDEFINED: __asm__ volatile("mov r0, #0x10\n mov r1, #0x11\n mov r2, #0x12\n mov r3, #0x13\n mov r12, #0x1C\n mov lr, #0x1E\n .word 0xE7F000F0"
                                     : : : "r0", "r1", "r2", "r3", "r12", "lr"); break;
    case SWI: __asm__ volatile("mov r0, #0x20\n swi 0x1234" : : : "r0", "lr"); break;
    case BAD_ADDRESS: REG(0x40000000) = 1; break;
    case BAD_JUMP: nowhere = (void (*)(u32, u32, u32))0x40000000; nowhere(1, 2, 3); break;
    case NULL_CALL: nowhere(0xA0, 0xA1, 0xA2); break;
    case NULL_CALL_IRQ: timer_start(1, 1000, irq_null); break;
    case UNLOCK: mutex_unlock(&m1); break;
    case DEADLOCK: mutex_lock(&m2); thread_start("other", lock_other_way, 0, 5, 0); sleep_ms(10); mutex_lock(&m1); break;
    case WAIT_IRQ: timer_start(1, 1000, irq_wait); break;
    case LOCK_IRQ: timer_start(1, 1000, irq_lock); break;
    case NO_HANDLER: timer_start(1, 1000, 0); break;
    case NO_SOURCE: irq_enable(0x41); break;
    case STORM: timer_start(1, 1000, irq_never_clears); break;
    case HANG: thread_start("endless", endless, 0, 3, 0); for (;;) sleep_ms(1);
    case LOST: irq_off(); for (;;) ;                        /* only the watchdog helps */
    case RESTART: system_restart();
    }
    sleep_ms(3000);
    log_line("nothing happened");
}

void panic_screen(const char *text) { (void)text; result.stage = 1; if (job == PANIC_TWICE) panic("the screen does not work"); }

/* ---------------------------------------------------------------- special jobs */

static void mark(u32 n)
{
    u32 state = irq_off();
    result.us = now_us();
    result.stage = n;
    irq_restore(state);
}

static void ten_seconds(void)                               /* test_kernel.py compares the marks with the time of the model */
{
    u32 state, i;
    mark(1);
    for (i = 0; i < 10; i++) {
        sleep_ms(500);
        compute_ms(50);
        if (i % 2) { sleep_ms(450); continue; }
        state = irq_off();                                  /* many ticks get lost here */
        delay_us(100000);
        irq_restore(state);
        sleep_ms(350);
    }
    mark(2);
    sleep_ms(1000);                                         /* the idle thread has been at work for more than ten seconds without waiting now: it is allowed to */
}

static void log_in_interrupt(void) { TIMER(1, 0) = RUNS | FLAG; log_line("interrupt %u", kicks++); }

static void fill_log(void)
{
    u32 i;
    log_line("%200d", 1);                                   /* too long, will be cut */
    timer_start(1, 5003, log_in_interrupt);
    for (i = 0; i < 300; i++) log_line("line %u of the log", i);
    timer_stop(1);
}

/* Nobody below may be taken for a thread that hangs, although the idle thread gets no time for 12 seconds */
static void eater(void *none)                               /* never has to wait, because there is always something for it */
{
    u32 start = now_ms();
    (void)none;
    while (now_ms() - start < 12000) { sem_wait(&s, FOREVER); compute_ms(5); }
    sem_post(&done);
}
static void calculator(void *none) { u32 i; (void)none; for (i = 0; i < 4; i++) { compute_ms(3000); thread_yield(); } sem_post(&done); }
static void starved(void *none) { (void)none; compute_ms(500); sem_post(&done); }    /* has been ready for 12 s when it begins to work */

static void busy(void)
{
    struct thread_info t;
    u32 state, before, i;
    sem_init(&s, 1000000);
    thread_get_info(0, &t);
    before = t.run_ms;
    state = irq_off();
    thread_start("starved", starved, 0, 2, 0);
    thread_start("eater", eater, 0, 6, 0);
    thread_start("calculator", calculator, 0, 6, 0);
    irq_restore(state);
    for (i = 0; i < 3; i++) sem_wait(&done, FOREVER);
    thread_get_info(0, &t);
    EQUAL(t.run_ms, before);                                /* idle */
}

/* ---------------------------------------------------------------- */

static const struct { const char *name; void (*run)(void); } tests[] = {
    { "fmt", test_fmt }, { "crc32", test_crc }, { "memory", test_memory }, { "division", test_division }, { "sleep", test_sleep }, { "delay", test_delay },
    { "interrupts", test_interrupts }, { "priorities", test_priorities }, { "preemption", test_preemption }, { "irq_restore", test_switch_at_restore },
    { "round robin", test_round_robin }, { "semaphore", test_semaphore }, { "queue", test_queue }, { "zero", test_zero }, { "inheritance", test_inheritance }, { "chain", test_chain },
    { "nested", test_nested }, { "crowd", test_crowd }, { "posting", test_posting }, { "registers", test_registers }, { "threads", test_many_threads }, { "info", test_info },
    { "heap", test_heap }, { "cache", test_cache }, { "speed", test_speed },
};

static void run(const char *name, void (*function)(void))
{
    u32 t = now_ms();
    test = name;
    test_failed = 0;
    function();
    log_line("%s %s, %u ms", test_failed ? "FAILED" : "ok", name, now_ms() - t);
}

void main_thread(void *none)
{
    static u32 zero[8];
    u32 i;
    (void)none;
    for (i = 0; i < COUNT(zero); i++) if (zero[i]) panic("variables are not 0 at the start");
    switch (job) {
    case EVERYTHING: for (i = 0; i < COUNT(tests); i++) run(tests[i].name, tests[i].run); break;
    case CLOCK: ten_seconds(); break;
    case LOG: fill_log(); break;
    case WRAP: compute_ms(5); run("sleep", test_sleep); run("delay", test_delay); run("semaphore", test_semaphore); run("queue", test_queue); break;
    case BUSY: run("busy", busy); break;
    default: accident();
    }
    result.done = 1;
}
