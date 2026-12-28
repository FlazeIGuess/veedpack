/* VeedPack: clock and alarm. They are in the always-on part of the chip, a small circuit that lives from the battery while the camera is off.
 * Registers: docs/hardware/power.md
 *
 * Its counter has 48 bits and counts 32768 times a second, so the bits 47:15 are seconds. Second 0 is 1 January 2020, 0:00: this keeps the
 * numbers small, nobody has seen yet that the highest bits work. Dates before 2020 are negative numbers.
 * Inside of this file a time is the number of seconds since 1 January 2000. 32 bits are enough for that until 2099. */
#include "drv.h"

#define DAY 86400
#define YEAR_2020 (7305u * DAY)
#define YEAR_2100 (36525u * DAY)
#define DEFAULT (9862u * DAY + 12 * 3600)                   /* 1 January 2027, 12:00: here the clock begins if it does not know the time */
#define CHECK_MS 60000                                      /* so often the counter is read. In between the clock of the kernel goes on */

static struct mutex lock;                                   /* for all variables here, and for the bus until the end of a transfer */

/* ---------------------------------------------------------------- the bus to the always-on part */

#define BUS(o) REG(0xC0050000 + (o))
enum { ON = 0x00, NUMBER = 0x04, OUT = 0x08, COMMAND = 0x0C, IN = 0x14, SPEED = 0x2C };
enum { WRITE = 1 << 0, READ = 1 << 1 };                     /* COMMAND */
#define STATUS 0xC0050010
#define READY 1
#define PATIENCE 100                                        /* ms, for one transfer. How long it really takes has not been measured */

/* registers behind the bus */
enum { CONTROL = 0x00, VALID = 0x02, SET = 0x10, ALARM_AT = 0x21, COUNTER = 0x30, FLAGS = 0x40, ENABLE = 0x50, OSCILLATOR = 0x60, PERMIT = 0x81 };
enum { STORING = 1 << 4 };                                  /* CONTROL: the byte that was written is still on its way */
enum { ALARM = 1 << 1 };                                    /* FLAGS, ENABLE */
enum { MARK = 0x15, LOST = 0xA5 };                          /* VALID: from us, and from the boot ROM when the supply was lost, and the time with it */

static bool started, dead;

static void give_up(void)                                   /* nobody waits for it a second time, the camera has to work without it */
{
    dead = true;
    log_line("the always-on part does not answer");
}

static void finish(void)                                    /* waits for the end of a transfer */
{
    delay_us(20);                                           /* the end of the one before may still be shown for a moment */
    if (!reg_wait(STATUS, READY, 0, PATIENCE)) give_up();
}

static void start(void)
{
    if (started) return;
    started = true;
    BUS(ON) |= 1;
    BUS(SPEED) = 0x20;
    always_on_write(CONTROL, 0x15);
}

int always_on_read(u32 number)
{
    int r = E_HARDWARE;
    mutex_lock(&lock);
    start();
    if (!dead) {
        BUS(NUMBER) = number;
        BUS(COMMAND) = READ;
        finish();
        if (!dead) r = BUS(IN) & 0xFF;
    }
    mutex_unlock(&lock);
    return r;
}

static bool slow(u32 number) { return number == CONTROL || number >> 4 == 1 || (number >= 0x40 && number < 0x70); }

int always_on_write(u32 number, u32 value)
{
    u32 since;
    mutex_lock(&lock);
    start();
    since = now_ms();
    if (!dead) {
        BUS(NUMBER) = number;
        BUS(OUT) = value;
        BUS(COMMAND) |= WRITE;
        finish();
        while (slow(number) && !dead) {
            u32 passed = now_ms() - since;                  /* before the look, for the same reason as in reg_wait */
            if (!(always_on_read(CONTROL) & STORING)) break;
            if (passed > PATIENCE) give_up();
        }
    }
    mutex_unlock(&lock);
    return dead ? E_HARDWARE : 0;
}

/* The five or six bytes of a counter value from the register "number" on, lowest first; they end in bit 47 */
static bool read_bytes(u32 number, u32 n, u64 *value)
{
    int b;
    for (*value = 0; n--; *value = *value >> 8 | (u64)b << 40) if ((b = always_on_read(number++)) < 0) return false;
    return true;
}

static bool write_bytes(u32 number, u32 n, u64 value)
{
    for (; n--; value >>= 8) if (always_on_write(number++, (u8)value) < 0) return false;
    return true;
}

static u64 to_counter(u32 t) { return ((u64)t - YEAR_2020) << 15; }
static u32 from_counter(u64 c) { return (u32)(c >> 15) + YEAR_2020; }

/* ---------------------------------------------------------------- dates */

static u32 month_length(u32 year, u32 month)                /* month 1 ... 12. From 2000 to 2099 every fourth year is a leap year */
{
    return month == 2 ? 28 + (year % 4 == 0) : 30 + ((month + (month >> 3)) & 1);
}

static u32 days_before(u32 year) { return ((year - 2000) * 1461 + 3) / 4; }

static void to_date(u32 t, struct date *d)
{
    u32 day = t / DAY, s = t % DAY;
    d->weekday = (day + 5) % 7;                             /* 1 January 2000 was a Saturday */
    d->year = 2000 + day * 4 / 1461;
    day -= days_before(d->year);
    for (d->month = 1; day >= month_length(d->year, d->month); d->month++) day -= month_length(d->year, d->month);
    d->day = day + 1;
    d->hour = s / 3600;
    d->minute = s / 60 % 60;
    d->second = s % 60;
}

static bool from_date(const struct date *d, u32 *t)         /* false = there is no such date */
{
    u32 day, m;
    if (d->year < 2000 || d->year > 2099 || d->month < 1 || d->month > 12 || d->day < 1 || d->day > month_length(d->year, d->month)) return false;
    if (d->hour > 23 || d->minute > 59 || d->second > 59) return false;
    day = days_before(d->year) + d->day - 1;
    for (m = 1; m < d->month; m++) day += month_length(d->year, m);
    *t = day * DAY + d->hour * 3600 + d->minute * 60 + d->second;
    return true;
}

/* ---------------------------------------------------------------- time. Everything from here on needs the lock */

static u32 second = DEFAULT, began;                         /* the time, and when this second has begun in ms of the kernel */
static u32 checked;                                         /* ms */
static bool known;                                          /* the counter has been read at least once */

/* Takes the time from the counter. It runs on while its bytes are read, so they are only right if the seconds are the same twice */
static bool look(void)
{
    u32 tries, at, before = 0;
    u64 c;
    known = true;
    checked = now_ms();
    for (tries = 0; tries < 6; tries++) {
        at = now_ms();
        if (!read_bytes(COUNTER, 6, &c)) return false;
        if (tries && from_counter(c) == before) break;
        before = from_counter(c);
    }
    if (tries == 6 || before >= YEAR_2100) return false;
    second = before;
    began = at - ((u32)c % 32768 * 1000 >> 15);
    return true;
}

static u32 present(void)
{
    u32 n;
    if (!known || now_ms() - checked > CHECK_MS) look();
    n = (now_ms() - began) / 1000;
    second += n;
    began += n * 1000;
    return second;
}

static int set(u32 t)
{
    second = t;                                             /* right in any case, at least as long as the camera is on */
    began = now_ms();
    if (!write_bytes(SET, 6, to_counter(t)) || !look()) return E_HARDWARE;
    return second - t < 2 ? 0 : E_HARDWARE;                 /* has the counter taken it? */
}

void rtc_get(struct date *d)
{
    u32 t;
    mutex_lock(&lock);
    t = present();
    mutex_unlock(&lock);
    to_date(t, d);
}

int rtc_set(const struct date *d)
{
    u32 t;
    int r;
    if (!from_date(d, &t)) return E_BAD_DATA;
    mutex_lock(&lock);
    r = set(t);
    mutex_unlock(&lock);
    return r;
}

/* ---------------------------------------------------------------- alarm
 *
 * While the camera is on the clock is compared here, so it does not need the interrupt. The registers are for the time when it is off. */

static u32 alarm;                                           /* 0 = none */
static bool forgotten;                                      /* the alarm and VALID belong to the next firmware already, see rtc_forget */

static int alarm_set(u32 t)
{
    if (forgotten) return t ? E_NOT_THERE : 0;
    alarm = t;
    always_on_write(ENABLE, 0);                             /* off first, half of a new time could be the present one */
    always_on_write(FLAGS, 0);
    if (!t) return 0;
    write_bytes(ALARM_AT, 5, to_counter(t) >> 8);
    always_on_write(ENABLE, ALARM);
    always_on_write(PERMIT, 0x55);
    always_on_write(PERMIT + 1, 0xAA);
    return always_on_write(VALID, MARK);
}

int rtc_alarm_set(const struct date *d)
{
    u32 t = 0;
    int r = E_BAD_DATA;
    if (d && !from_date(d, &t)) return r;
    mutex_lock(&lock);
    if (!d || t > present()) r = alarm_set(t);
    mutex_unlock(&lock);
    return r;
}

bool rtc_alarm_get(struct date *d)
{
    u32 t = alarm;
    if (t) to_date(t, d);
    return t;
}

bool rtc_alarm_rang(void)
{
    bool rang;
    mutex_lock(&lock);
    rang = alarm && present() >= alarm;
    if (rang) alarm_set(0);
    mutex_unlock(&lock);
    return rang;
}

/* ---------------------------------------------------------------- start and end */

void rtc_init(void)
{
    u32 t = 0;
    u64 c;
    int enabled;
    if (forgotten) return;
    mutex_lock(&lock);
    always_on_write(OSCILLATOR, always_on_read(OSCILLATOR) | 15);
    enabled = always_on_read(ENABLE);
    if (enabled > 0 && enabled & ALARM && read_bytes(ALARM_AT, 5, &c)) t = from_counter(c);
    if (always_on_read(VALID) != MARK || !look()) {
        log_line("the clock has lost the time");
        set(DEFAULT);
        t = 0;
    }
    alarm_set(t > present() ? t : 0);                           /* an alarm that was set before the camera was switched off stays */
    always_on_write(VALID, MARK);
    mutex_unlock(&lock);
}

/* Another firmware takes over: it finds no alarm of ours, and a clock that has never been set. Here the time goes on until the restart */
void rtc_forget(void)
{
    mutex_lock(&lock);
    alarm_set(0);
    forgotten = true;
    always_on_write(VALID, LOST);
    mutex_unlock(&lock);
}
