/* VeedPack: threads, time, interrupts, memory. See docs/design.md */
#ifndef VEEDPACK_KERNEL_H
#define VEEDPACK_KERNEL_H
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef uint8_t u8;   typedef int8_t s8;
typedef uint16_t u16; typedef int16_t s16;
typedef uint32_t u32; typedef int32_t s32;
typedef uint64_t u64; typedef int64_t s64;

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ALIGN(n) __attribute__((aligned(n)))
#define REG(address) (*(volatile u32 *)(address))

/* Results: 0 or a positive number = fine, negative = one of these */
enum { E_TIMEOUT = -1, E_NO_MEMORY = -2, E_HARDWARE = -3, E_NOT_THERE = -4, E_BAD_DATA = -5, E_FULL = -6, E_BUSY = -7 };

/* ---- time: the timers 0 and 3 belong to it ---- */
#define FOREVER 0xFFFFFFFFu
u32 now_ms(void);                       /* since the start; wraps after 49 days, so compare differences */
u32 now_us(void);                       /* wraps after 71 minutes; for short distances */
void delay_us(u32 us);                  /* keeps the processor busy; also works before the kernel runs and with interrupts off */

/* ---- threads ---- */
enum { PRIO_IDLE = 0, PRIO_BACKGROUND = 2, PRIO_MAIN = 4, PRIO_FILES = 5, PRIO_CAMERA = 7, PRIO_INPUT = 9, PRIO_USB = 10, PRIO_SOUND = 12, PRIO_COUNT = 16 };   /* larger = more urgent */
struct thread;
void kernel_run(void (*first)(void *), void *arg);                                  /* sets up everything, starts the first thread with PRIO_MAIN; never returns */
struct thread *thread_start(const char *name, void (*run)(void *), void *arg, u32 prio, u32 stack_bytes);      /* 0 = no memory; ends when run returns */
struct thread *thread_self(void);
void thread_yield(void);                /* needed in calculations of more than 10 seconds: a thread that is busy for so long without ever waiting ends in panic */
void sleep_ms(u32 ms);                  /* at least this long */
struct thread_info { const char *name; u32 prio, stack_size, stack_free, run_ms; const char *state; };
bool thread_get_info(u32 index, struct thread_info *out);                          /* for the live values page; stack_free = never used so far */

/* sem and mutex may also be static variables without *_init: all 0 means count 0, not locked. A queue always needs its storage. */
struct waiters { struct thread *first; };
struct sem { s32 count; struct waiters w; };
void sem_init(struct sem *s, s32 count);
bool sem_wait(struct sem *s, u32 timeout_ms);                                       /* false = the time is over; 0 = only look */
void sem_post(struct sem *s);                                                       /* also from interrupts */

struct mutex { struct thread *owner; u32 depth; struct waiters w; };                /* the same thread may lock it several times */
void mutex_init(struct mutex *m);
void mutex_lock(struct mutex *m);
void mutex_unlock(struct mutex *m);

struct queue { u32 *data; u32 size, head, count; struct waiters w; };
void queue_init(struct queue *q, u32 *storage, u32 entries);
bool queue_put(struct queue *q, u32 message);                                       /* also from interrupts; false = full */
bool queue_get(struct queue *q, u32 *message, u32 timeout_ms);

/* ---- interrupts ---- */
u32 irq_off(void);                      /* returns the old state for irq_restore */
void irq_restore(u32 state);
void irq_set(u32 source, void (*handler)(void));                                    /* handler clears the cause itself; runs with interrupts off */
void irq_enable(u32 source);
void irq_disable(u32 source);

/* ---- memory ---- */
void *mem_alloc(u32 bytes);             /* aligned to 32 bytes, not cleared; 0 = not enough */
void mem_free(void *p);                 /* 0 is allowed */
u32 mem_available(void);                /* sum of all free bytes */
u32 mem_largest(void);                  /* largest piece */

/* ---- cache: needed around DMA ---- */
void cache_on(void);
void cache_off(void);                           /* with interrupts off, before another program takes over */
void cache_flush(void);                         /* before DMA reads what the processor has written */
void cache_forget(const void *p, u32 bytes);    /* before the processor reads what DMA has written */

/* ---- diagnosis ---- */
void log_line(const char *f, ...);              /* into a ring in the RAM that survives a restart */
_Noreturn void panic(const char *f, ...);       /* stores and shows the text, restarts after 10 seconds */
void panic_screen(const char *text);            /* does nothing until a program has its own one. No interrupts, no other threads, 1 KB of stack */
struct survivor {                       /* at a fixed address, nobody clears it at the start; magic tells whether the content is ours */
    u32 magic, starts, crashes;
    char crash[256];
    u32 log_at;
    char log[3072];
    u32 loader;                         /* development: address of a loader that has started this program over USB, 0 = none. A crash or a restart goes back to it (ARM code, interrupts and cache off) */
    u32 slot;                           /* the recovery has started the system from there, see services/image.h */
};
#define SURVIVOR ((struct survivor *)0x7FF000)
#define SURVIVOR_MAGIC 0x56504B31

/* ---- small library (lib.c, fast.S) ---- */
void *memcpy(void *to, const void *from, size_t n);
void *memmove(void *to, const void *from, size_t n);
void *memset(void *to, int value, size_t n);
int memcmp(const void *a, const void *b, size_t n);
size_t strlen(const char *s);
int strcmp(const char *a, const char *b);
int fmt(char *out, u32 size, const char *f, ...);                                   /* %d %u %x %c %s %%, width, leading zeros, - for left; returns the length, always ends with 0 */
int fmt_list(char *out, u32 size, const char *f, va_list a);
u32 crc32(u32 crc, const void *data, u32 bytes);                                    /* the usual one (zip); start with 0 */
#endif
