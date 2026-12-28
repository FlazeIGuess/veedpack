/* VeedPack: time, threads and everything they can wait for
 *
 * Every thread is in exactly one list. thread_ready contains all that could run, the most urgent one first, and that one has the
 * processor. The others are in the list of the thing they wait for. So switching means: change the lists, then let the first ready
 * thread go on. That happens at the end of every interrupt and when interrupts are switched on again (irq_restore).
 * Everything here that touches the lists or the time runs with interrupts off. */
#include "internal.h"

#define SLICE_MS 10                                         /* threads with the same priority take turns */
#define HANG_MS 10000                                       /* who is busy for so long without ever waiting has got lost ... */
#define HANG_TICKS 1000                                     /* ... if so many ticks have met him at work. A thread that others have kept from working is innocent */
#define MAIN_STACK 0x4000                                   /* all programs run in the main thread */
#define GUARD 4                                             /* words at the end of a stack that nobody may use */

struct moment { u32 ms, rest; };                            /* rest: half steps of the clock, 0 ... 1124 */

struct thread {
    u32 *sp;                                                /* has to be the first, see start.S; only right while the thread does not run */
    struct thread *next;                                    /* in the list */
    struct waiters *list;
    struct thread *later;                                   /* in the list of all threads */
    const char *name;
    u32 prio, own_prio;                                     /* prio is higher while a more urgent thread waits for one of its mutexes */
    u32 slice;                                              /* ms since it is its turn */
    struct moment end, used;                                /* end of the time limit; time on the processor so far */
    u32 alive, busy;                                        /* when it last waited; ticks that have met it at work since then */
    bool limited, came;                                     /* there is a time limit; what it waited for has come */
    u32 message;                                            /* for queue_get */
    struct mutex *wants;                                    /* it waits for this one */
    u32 *stack, stack_bytes;
};

struct thread *thread_current;
struct waiters thread_ready;
static struct moment now;                                   /* since the start */
static struct waiters sleeping;
static struct thread *all, *dead;                           /* dead: their memory can be given back */

/* ---------------------------------------------------------------- lists */

static void put_in(struct waiters *list, struct thread *t)  /* behind all that are at least as urgent */
{
    struct thread **p = &list->first;
    while (*p && (*p)->prio >= t->prio) p = &(*p)->next;
    t->next = *p;
    *p = t;
    t->list = list;
    t->slice = 0;
}

static void take_out(struct thread *t)
{
    struct thread **p = &t->list->first;
    while (*p != t) p = &(*p)->next;
    *p = t->next;
}

static void put_back(struct thread *t, u32 prio)            /* into the same list, behind its equals */
{
    take_out(t);
    t->prio = prio;
    put_in(t->list, t);
}

static void wake(struct thread *t, bool came)
{
    take_out(t);
    t->limited = false;
    t->came = came;
    t->alive = now.ms;
    t->busy = 0;
    put_in(&thread_ready, t);
}

static void sign_of_life(void)                              /* also given by somebody who asks for something and gets it without having to wait */
{
    if (!thread_current || irq_running) return;
    thread_current->alive = now.ms;
    thread_current->busy = 0;
}

/* ---------------------------------------------------------------- time
 *
 * One timer runs freely with SYSCLK / 256 = 562500 steps per second and never gets corrected, so the time is exact as long as somebody
 * looks at least once in 116 ms (65536 steps). 1 ms has 562.5 steps, therefore everything is counted in half steps.
 * The second timer makes an interrupt about every millisecond: it ends waiting, lets equal threads take turns, feeds the watchdog and
 * looks for threads that hang. If one of these interrupts comes late or gets lost, the time does not suffer. */

#define TIMER(n, o) REG(0xC0020000 + (n) * 0x20 + (o))      /* see docs/hardware/system.md */
enum { CONTROL = 0, RELOAD = 8, COUNTER = 0x10 };
enum { BY_256 = 6 << 4 | 1, ON = 1 << 13, WITH_IRQ = 1 << 14, FLAG = 1 << 15 };
enum { TICK = 0, TICK_IRQ = 0x39, CLOCK = 3 };              /* these two belong to the kernel */
#define HALF_STEPS 1125                                     /* in 1 ms */

static u32 steps;                                           /* the time in steps; the lower half is the counter at the last look */
static u32 switched;                                        /* steps when the current thread got the processor */

static void add(struct moment *m, u32 n)
{
    for (m->rest += 2 * n; m->rest >= HALF_STEPS; m->rest -= HALF_STEPS) m->ms++;
}

static void look(void)
{
    u32 n = (u16)(TIMER(CLOCK, COUNTER) - steps);
    steps += n;
    add(&now, n);
}

static bool over(const struct moment *m)
{
    s32 d = now.ms - m->ms;
    return d > 0 || (d == 0 && now.rest >= m->rest);
}

u32 now_ms(void)
{
    u32 state = irq_off(), t;
    look();
    t = now.ms;
    irq_restore(state);
    return t;
}

u32 now_us(void)
{
    u32 state = irq_off(), t;
    look();
    t = now.ms * 1000 + now.rest * 8 / 9;                   /* 1125 half steps = 1000 us */
    irq_restore(state);
    return t;
}

void delay_us(u32 us)
{
    u32 start = now_us(), fed = start, t = start;
    while (t - start <= us) {                               /* not <, because the first one had already begun */
        if (t - fed > 20000) { watchdog_feed(); fed = t; }  /* with interrupts off nobody else does it */
        t = now_us();
    }
}

static void check_life(struct thread *t)                    /* of the thread that this tick has interrupted; its registers are on its stack */
{
    if (++t->busy <= HANG_TICKS || now.ms - t->alive <= HANG_MS || t->own_prio == PRIO_IDLE) return;
    irq_running = false;                                    /* the thread is to blame, not this interrupt */
    panic("hangs, pc %08x lr %08x", t->sp[15], t->sp[14]);
}

static void tick(void)
{
    struct thread *t;
    TIMER(TICK, CONTROL) = BY_256 | ON | WITH_IRQ | FLAG;
    watchdog_feed();
    look();
    check_life(thread_current);
    for (t = all; t; t = t->later) if (t->limited && over(&t->end)) wake(t, false);
    if (++thread_current->slice >= SLICE_MS) put_back(thread_current, thread_current->prio);
}

void clock_start(void)
{
    TIMER(CLOCK, CONTROL) = 0;                              /* stopped: only then the reload value also gets into the counter */
    TIMER(CLOCK, RELOAD) = 0;
    TIMER(CLOCK, CONTROL) = BY_256 | ON;
    TIMER(TICK, CONTROL) = 0;
    TIMER(TICK, RELOAD) = 0x10000 - HALF_STEPS / 2;
    TIMER(TICK, CONTROL) = FLAG;
    irq_set(TICK_IRQ, tick);
    irq_enable(TICK_IRQ);
    TIMER(TICK, CONTROL) = BY_256 | ON | WITH_IRQ;
}

/* ---------------------------------------------------------------- threads */

/* Has to come before anything looks at the lists: below a stack is often another thread, and a stack that is too small destroys it */
void thread_check(void)
{
    const struct thread *t = thread_current;
    u32 i;
    for (i = 0; i < GUARD; i++) if (t->stack[i] != STACK_PATTERN) break;
    if (i < GUARD || t->sp < t->stack + GUARD) panic("the stack is too small (%u bytes)", t->stack_bytes);
}

/* Called by start.S, on the stack of the interrupts, when the registers of the current thread have been saved */
void thread_choose(void)
{
    thread_check();
    look();
    add(&thread_current->used, steps - switched);
    switched = steps;
    thread_current = thread_ready.first;
}

/* The current thread gives the processor away until somebody wakes it or the time is over. False = the time is over */
static bool wait_in(struct waiters *list, u32 timeout_ms)
{
    struct thread *t = thread_current;
    if (!t || irq_running) panic("waiting is only possible in a thread");
    look();
    t->end.ms = now.ms + timeout_ms;
    t->end.rest = now.rest;
    t->limited = timeout_ms != FOREVER;
    take_out(t);
    put_in(list, t);
    thread_switch();
    return t->came;
}

static void bury(void)                                      /* a thread cannot give back the stack it stands on, so others do it */
{
    for (;;) {
        u32 state = irq_off();
        struct thread *t = dead;
        if (t) dead = t->later;
        irq_restore(state);
        if (!t) return;
        mem_free(t->stack);
    }
}

static void thread_end(void)                                /* a thread comes here when its function returns */
{
    struct thread **p;
    irq_off();
    for (p = &all; *p != thread_current; p = &(*p)->later) ;
    *p = thread_current->later;
    take_out(thread_current);
    thread_current->later = dead;
    dead = thread_current;
    thread_switch();                                        /* does not come back, it is not in the list any more */
}

struct thread *thread_start(const char *name, void (*run)(void *), void *arg, u32 prio, u32 stack_bytes)
{
    struct thread *t, **p;
    u32 *stack, state;
    if (prio >= PRIO_COUNT) panic("%s: priority %u", name, prio);
    bury();
    stack_bytes = (MAX(stack_bytes, 512) + 31) & ~31;
    if (!(stack = mem_alloc(stack_bytes + sizeof *t))) return 0;
    fill_words(stack, STACK_PATTERN, stack_bytes);
    t = (struct thread *)(stack + stack_bytes / 4);         /* above the stack, so that it survives when the stack is too small */
    memset(t, 0, sizeof *t);
    t->name = name;
    t->prio = t->own_prio = prio;
    t->stack = stack;
    t->stack_bytes = stack_bytes;
    t->sp = (u32 *)t - 16;                                  /* cpsr, r0-r12, lr, pc */
    t->sp[0] = 0x53;                                        /* supervisor mode, interrupts on, fast ones off */
    t->sp[1] = (u32)arg;
    t->sp[14] = (u32)thread_end;
    t->sp[15] = (u32)run;
    state = irq_off();
    t->alive = now.ms;
    for (p = &all; *p; p = &(*p)->later) ;
    *p = t;
    put_in(&thread_ready, t);
    irq_restore(state);
    return t;
}

struct thread *thread_self(void) { return thread_current; }

const char *thread_name(void) { return thread_current ? thread_current->name : "start"; }

void thread_yield(void)
{
    u32 state = irq_off();
    sign_of_life();
    if (thread_current) put_back(thread_current, thread_current->prio);
    irq_restore(state);
}

void sleep_ms(u32 ms)
{
    u32 state;
    if (!ms) { thread_yield(); return; }
    state = irq_off();
    wait_in(&sleeping, ms);
    irq_restore(state);
}

bool thread_get_info(u32 index, struct thread_info *out)
{
    u32 state = irq_off(), i = 0;
    const struct thread *t = all;
    const u32 *stack = 0;
    while (t && index--) t = t->later;
    if (t) {
        out->name = t->name;
        out->prio = t->prio;
        out->stack_size = t->stack_bytes;
        out->run_ms = t->used.ms;
        out->state = t == thread_current ? "running" : t->list == &thread_ready ? "ready" : t->list == &sleeping ? "sleeping" : "waiting";
        stack = t->stack;
    }
    irq_restore(state);                                     /* the rest takes longer. If the thread ends meanwhile, only this number is wrong */
    if (!t) return false;
    while (i < out->stack_size / 4 && stack[i] == STACK_PATTERN) i++;
    out->stack_free = i * 4;
    return true;
}

/* ---------------------------------------------------------------- start */

static void idle(void *none)
{
    (void)none;
    for (;;) {
        bury();
        watchdog_feed();                                    /* not necessary, the tick does it; for the model of the camera it means "nothing to do" */
    }
}

void kernel_start(void)                                     /* called by start.S. From now on everything works that does not wait */
{
    interrupt_stack[0] = STACK_PATTERN;
    irq_start();
    clock_start();
    log_start();
    mem_start();
}

void kernel_run(void (*first)(void *), void *arg)
{
    thread_start("idle", idle, 0, PRIO_IDLE, 1024);
    thread_start("main", first, arg, PRIO_MAIN, MAIN_STACK);
    thread_current = thread_ready.first;
    thread_load();
}

/* ---------------------------------------------------------------- semaphores */

void sem_init(struct sem *s, s32 count)
{
    s->count = count;
    s->w.first = 0;
}

bool sem_wait(struct sem *s, u32 timeout_ms)
{
    u32 state = irq_off();
    bool got = s->count > 0;
    if (got) { s->count--; sign_of_life(); }
    else if (timeout_ms) got = wait_in(&s->w, timeout_ms);
    irq_restore(state);
    return got;
}

void sem_post(struct sem *s)
{
    u32 state = irq_off();
    if (s->w.first) wake(s->w.first, true);                 /* gets it directly, nobody can be faster */
    else s->count++;
    irq_restore(state);
}

/* ---------------------------------------------------------------- mutexes */

void mutex_init(struct mutex *m)
{
    m->owner = 0;
    m->depth = 0;
    m->w.first = 0;
}

void mutex_lock(struct mutex *m)
{
    u32 state = irq_off();
    struct thread *me = thread_current, *t;
    if (irq_running) panic("mutex in an interrupt");
    if (!m->depth) m->owner = me;
    if (m->owner == me) m->depth++;
    else {
        me->wants = m;
        for (t = m->owner; t; t = t->wants ? t->wants->owner : 0) {        /* the owner may wait for another one himself */
            if (t == me) panic("deadlock with %s", m->owner->name);
            if (t->prio < me->prio) put_back(t, me->prio);
        }
        wait_in(&m->w, FOREVER);                            /* mutex_unlock makes this thread the owner */
    }
    irq_restore(state);
}

static u32 fair_prio(const struct thread *me)               /* its own priority or that of the most urgent thread it holds up */
{
    const struct thread *t;
    u32 prio = me->own_prio;
    for (t = all; t; t = t->later) if (t->wants && t->wants->owner == me) prio = MAX(prio, t->prio);
    return prio;
}

void mutex_unlock(struct mutex *m)
{
    u32 state = irq_off();
    struct thread *me = thread_current, *t = m->w.first;
    if (!m->depth || m->owner != me) panic("mutex_unlock without mutex_lock");
    if (!--m->depth) {
        m->owner = t;
        if (t) {
            m->depth = 1;
            t->wants = 0;
            wake(t, true);
        }
        if (me && me->prio != me->own_prio) put_back(me, fair_prio(me));
    }
    irq_restore(state);
}

/* ---------------------------------------------------------------- queues */

void queue_init(struct queue *q, u32 *storage, u32 entries)
{
    q->data = storage;
    q->size = entries;
    q->head = q->count = 0;
    q->w.first = 0;
}

bool queue_put(struct queue *q, u32 message)
{
    u32 state = irq_off(), at = q->head + q->count;
    struct thread *t = q->w.first;
    bool room = t || q->count < q->size;
    if (t) {                                                /* somebody waits, so the queue is empty */
        t->message = message;
        wake(t, true);
    } else if (room) {
        q->data[at < q->size ? at : at - q->size] = message;
        q->count++;
    }
    irq_restore(state);
    return room;
}

bool queue_get(struct queue *q, u32 *message, u32 timeout_ms)
{
    u32 state = irq_off();
    bool got = q->count > 0;
    if (got) {
        *message = q->data[q->head];
        if (++q->head == q->size) q->head = 0;
        q->count--;
        sign_of_life();
    } else if (timeout_ms && wait_in(&q->w, timeout_ms)) {
        *message = thread_current->message;
        got = true;
    }
    irq_restore(state);
    return got;
}
