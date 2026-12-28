/* VeedPack: the camera's end of the cable for test_usb.py, which writes function calls into a box. Threads carry them out one after the other.
 * The disk is a piece of the RAM, with all the troubles that a real one can have. */
#include "../src/drivers/usb_unit.h"

struct call { u32 function, a, b, c, d; s32 result; u32 us; };
struct box { volatile u32 count; struct call call[200]; } boxes[3];

static void serve(void *arg)
{
    struct box *b = arg;
    for (;;) {
        u32 i, t;
        while (!b->count) sleep_ms(1);
        for (i = 0; i < b->count; i++) {
            struct call *c = &b->call[i];
            t = now_us();
            c->result = ((s32 (*)(u32, u32, u32, u32))c->function)(c->a, c->b, c->c, c->d);
            c->us = now_us() - t;
        }
        b->count = 0;
    }
}

/* ---------------------------------------------------------------- disk */

#define SECTORS 4096                                        /* that really exist. If the disk is larger they are repeated */
u8 *medium;

volatile struct {                                           /* test_usb.py knows this order */
    u32 wait, gone, empty;                                  /* ms for each call; no medium; the data are not moved at all: an infinitely fast disk */
    u32 bad_from, bad_count;                                /* these sectors cannot be read or written */
    u32 bad_flush;
    u32 reads, writes, flushes, sectors_read, sectors_written, largest;             /* what has been done */
    u32 dirty;                                              /* written since the last flush */
    u32 wrong;                                              /* the caller has made a mistake */
} control;

struct disk ram_disk;                                       /* not "disk", so that test_usb.py finds the right one */

static int move(u32 sector, u8 *ram, u32 count, bool writing)
{
    static volatile u32 inside;
    u32 i;
    int r = 0;
    if (inside++ || !count || (u32)ram & 31 || sector >= ram_disk.sectors || count > ram_disk.sectors - sector) control.wrong++;
    if (control.wait) sleep_ms(control.wait);
    control.largest = MAX(control.largest, count);
    if (control.gone) r = E_NOT_THERE;
    else for (i = 0; i < count; i++, sector++, ram += 512) {
        u8 *place = medium + sector % SECTORS * 512;
        if (sector - control.bad_from < control.bad_count) { r = E_HARDWARE; break; }
        if (control.empty) continue;
        if (writing) memcpy(place, ram, 512); else memcpy(ram, place, 512);
    }
    inside--;
    return r;
}

static int disk_read(u32 sector, void *to, u32 count)
{
    control.reads++;
    control.sectors_read += count;
    return move(sector, to, count, false);
}

static int disk_write(u32 sector, const void *from, u32 count)
{
    control.writes++;
    control.sectors_written += count;
    control.dirty = 1;
    return move(sector, (u8 *)from, count, true);
}

static int disk_flush(void)
{
    control.flushes++;
    if (control.wait) sleep_ms(control.wait);
    if (control.gone) return E_NOT_THERE;
    if (control.bad_flush) return E_HARDWARE;
    control.dirty = 0;
    return 0;
}

struct disk ram_disk = { SECTORS, disk_read, disk_write, disk_flush };

/* ---------------------------------------------------------------- questions */

u32 told[8];                                                /* room for answers */

void ask(void)                                              /* everything that the services tell */
{
    struct usb_info i;
    usb_get_info(&i);
    told[0] = i.state;
    told[1] = i.high_speed;
    told[2] = i.read_kb;
    told[3] = i.written_kb;
    told[4] = i.pictures;
    told[5] = webcam_wanted(&told[6], &told[7]);
}

u32 threads(void)
{
    struct thread_info t;
    u32 i = 0;
    while (thread_get_info(i, &t)) i++;
    return i;
}

u32 stack_left(void)                                        /* of the thread of the driver, bytes that have never been used */
{
    struct thread_info t;
    u32 i;
    for (i = 0; thread_get_info(i, &t); i++) if (!strcmp(t.name, "usb")) return t.stack_free;
    return 0;
}

u32 film(const u8 *jpeg, u32 bytes, u32 w, u32 ms)          /* sends the same picture again and again. Returns how many have arrived */
{
    u32 start = now_ms(), n = 0;
    while (now_ms() - start < ms) {
        int r = webcam_send(jpeg, bytes, w, 250);
        if (!r) n++;
        else if (r == E_NOT_THERE) sleep_ms(5);
    }
    return n;
}

int picture_too_late(const u8 *jpeg, u32 bytes)             /* a picture, and meanwhile the computer has chosen a setting, but the interrupt could not see it yet */
{
    u32 state = irq_off();
    int r;
    delay_us(20000);
    r = video_send(jpeg, bytes, 100);
    irq_restore(state);
    return r;
}

/* ---------------------------------------------------------------- start */

static void *const functions[] = {                          /* so that all of them are part of the program */
    usb_computer, usb_drive_start, webcam_start, usb_stop, webcam_send, ask, threads, stack_left, film, picture_too_late, mem_alloc, mem_free, mem_available, sleep_ms, &ram_disk,
};

void main_thread(void *none)
{
    (void)none;
    __asm__ volatile("" : : "r"(functions));
    rtc_init();                                             /* the clock keeps the switch for high speed */
    usb_number = 0x1234ABCD;
    medium = mem_alloc(SECTORS * 512);
    thread_start("urgent", serve, &boxes[1], PRIO_FILES, 4096);
    thread_start("patient", serve, &boxes[2], PRIO_BACKGROUND, 4096);
    serve(&boxes[0]);
}
