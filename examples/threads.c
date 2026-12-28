/* VeedPack example: threads. Two workers get their orders out of a queue, a lock protects what they share, and a semaphore tells when all is done.
 *
 *     python examples/run.py threads                                                   docs/programming/kernel.md */
#include "../src/drivers/drv.h"

enum { WORKERS = 2, ORDERS = 6 };

static u32 storage[ORDERS];
static struct queue orders;                                 /* messages of 32 bits */
static struct mutex lock;                                   /* all 0 = ready to use */
static struct sem done;                                     /* the same */
static u32 sum;                                             /* belongs to whoever holds the lock */

static u32 digits(u32 n) { u32 s = 0; while (n) { s += n % 10; n /= 10; } return s; }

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

void main_thread(void *none)
{
    static const char *const names[WORKERS] = { "first", "second" };
    struct thread_info t;
    u32 i;
    (void)none;
    queue_init(&orders, storage, ORDERS);
    for (i = 0; i < WORKERS; i++) if (!thread_start(names[i], worker, (void *)names[i], PRIO_BACKGROUND, 1024)) panic("no memory for a thread");
    for (i = 0; i < ORDERS; i++) queue_put(&orders, 1234 * (i + 1));                 /* false would mean: the queue is full */
    for (i = 0; i < ORDERS; i++) sem_wait(&done, FOREVER);
    log_line("everything is done after %u ms, the sum is %u", now_ms(), sum);

    for (i = 0; thread_get_info(i, &t); i++)
        log_line("%-8s prio %2u, stack %5u, never used %5u, %u ms, %s", t.name, t.prio, t.stack_size, t.stack_free, t.run_ms, t.state);
    sleep_ms(200);
    system_restart();
}
