/* VeedPack: the drivers for power, clock, battery and keys do here what test_input.py asks for. It writes function calls into a box, a thread
 * carries them out one after the other. Another thread notes what comes out of the queue of the keys. */
#include "../src/drivers/drv.h"

struct call { u32 function, a, b; s32 result; u32 us; };
struct box { volatile u32 count; struct call call[32]; } boxes[2];                  /* the second one belongs to a less urgent thread */
struct { u32 count; struct { u32 ms, event; } event[250]; } heard;
volatile u32 deaf;                                          /* 1 = nobody listens to the keys */
struct date dates[8];                                       /* for the calls */
__attribute__((section(".data"))) u32 with_clock = 1;       /* 0 = like the recovery, which does not know rtc_init */

static void serve(void *arg)
{
    struct box *b = arg;
    for (;;) {
        u32 i, t;
        while (!b->count) sleep_ms(1);
        for (i = 0; i < b->count; i++) {
            struct call *c = &b->call[i];
            t = now_us();
            c->result = ((s32 (*)(u32, u32))c->function)(c->a, c->b);
            c->us = now_us() - t;
        }
        b->count = 0;
    }
}

static void listen(void *none)
{
    u32 k;
    (void)none;
    for (;;) {
        while (deaf) sleep_ms(1);
        if (!queue_get(&key_queue, &k, 20) || heard.count == COUNT(heard.event)) continue;
        heard.event[heard.count].ms = now_ms();
        heard.event[heard.count].event = k;
        heard.count++;
    }
}

/* ---------------------------------------------------------------- more than single calls */

void hang(u32 ms)                                           /* a program that does not listen any more */
{
    u32 start = now_ms(), i;
    while (now_ms() - start < ms) for (i = 0; i < 1000; i++) __asm__ volatile("nop");
}

u32 look_often(u32 times, u32 pause)                        /* like a clock on the screen: returns how many seconds it has seen */
{
    struct date d;
    u32 seen = 0, last = 60;
    while (times--) {
        rtc_get(&d);
        if (d.second != last) seen++;
        last = d.second;
        if (pause) sleep_ms(pause);
    }
    return seen;
}

u32 quarrel(u32 number, u32 times)                          /* two threads at once: everybody has a spare register of his own, both set the clock. Returns the errors */
{
    struct date d;
    u32 wrong = 0, i;
    for (i = 0; i < times; i++) {
        if (always_on_write(number, i & 0xFF) || always_on_read(number) != (int)(i & 0xFF)) wrong++;
        rtc_get(&d);
        if (rtc_set(&d)) wrong++;
        power_analog_on();
    }
    return wrong;
}

u32 count_starts(u32 times)                                 /* like the system in the background: a number that lies in two spare registers. Returns the errors */
{
    u32 wrong = 0, i;
    for (i = 0; i < times; i++) {
        if (always_on_write(0xA8, i & 0xFF) || always_on_write(0xA9, ~i & 0xFF)) wrong++;
        if (always_on_read(0xA8) != (int)(i & 0xFF) || always_on_read(0xA9) != (int)(~i & 0xFF)) wrong++;
    }
    return wrong;
}

u32 every_day(void)                                         /* of 100 years, with a calendar that only counts. Returns the errors. Quick only without the always-on part */
{
    static const u8 length[12] = { 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31 };
    struct date d = { 2000, 1, 1, 5, 23, 59, 58 }, e;
    u32 wrong = 0, days = 0;
    for (; d.year < 2100; days++) {
        rtc_set(&d);
        rtc_get(&e);
        if (memcmp(&d, &e, sizeof d)) wrong++;
        d.weekday = (d.weekday + 1) % 7;
        d.hour = d.day % 24;
        if (++d.day <= length[d.month - 1] + (d.month == 2 && d.year % 4 == 0)) continue;
        d.day = 1;
        if (++d.month > 12) { d.month = 1; d.year++; }
    }
    return wrong + (days != 36525);
}

/* ---------------------------------------------------------------- start */

static void *const parts[] = {                              /* so that all of them are in the program */
    power_init, power_start_cause, power_off, power_charger, power_charging, power_analog_on, system_restart, keys_down, battery_raw, battery_level, battery_empty,
    dates, rtc_init, rtc_get, rtc_set, rtc_alarm_set, rtc_alarm_get, rtc_alarm_rang, rtc_forget, always_on_read, always_on_write, pin_write, now_ms, thread_get_info, hang, look_often, quarrel,
    count_starts, every_day,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(parts));
    power_init();
    if (with_clock) rtc_init();
    input_init();
    thread_start("listen", listen, 0, PRIO_FILES, 1024);
    thread_start("patient", serve, &boxes[1], PRIO_BACKGROUND, 2048);
    serve(&boxes[0]);
}
