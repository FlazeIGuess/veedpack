/* Test of services/store.c, driven by tests/test_store.py. The file system is only played: the test talks to the drive below it */
#include "host.h"
#include "../src/services/storage.h"

static const struct disk *disk;
static u32 formatted;
bool storage_lent = true;                                   /* a computer has it over USB */
void mutex_lock(struct mutex *m) { (void)m; }
void mutex_unlock(struct mutex *m) { (void)m; }
void log_line(const char *f, ...) { (void)f; HOST(44)++; }
bool drive_ready(enum drive d) { (void)d; return disk != 0; }
int drive_mount(enum drive d, const struct disk *k) { (void)d; if (HOST(28) == 1 && !formatted) return E_BAD_DATA; disk = k; return 0; }
void drive_unmount(enum drive d, bool gone) { (void)d; (void)gone; disk = 0; }
int drive_format(enum drive d, const struct disk *k, const char *label) { (void)d; (void)k; (void)label; formatted++; return 0; }

#define DATA ((u32 *)0x300000)                              /* sectors that come from Python or go there */
#define JOBS ((u32 *)0x2F0000)                              /* pairs: sector, count; count 0 = flush */

/* HOST(24): 1 = writes HOST(32) jobs, DATA behind each other; 2 = reads the whole drive to DATA. HOST(28): 1 = there is no file system yet */
__attribute__((used)) void test(void)
{
    u32 i, *d = DATA;
    int r = storage_internal() ? -100 : 0;                  /* the computer has it, so we must not */
    storage_lent = false;
    if (!storage_internal()) r = -200;
    HOST(36) = disk ? disk->sectors : 0;
    if (HOST(24) == 1) for (i = 0; i < HOST(32) && r >= 0; i++) {
        u32 at = JOBS[2 * i], n = JOBS[2 * i + 1];
        if (n) { r = disk->write(at, d, n); d += n * 128; } else r = disk->flush();
    } else for (i = 0; i < disk->sectors && r >= 0; i += 100, d += 100 * 128) r = disk->read(i, d, MIN(100, disk->sectors - i));
    HOST(40) = (u32)r;
    HOST(48) = formatted;
    HOST(12) = DONE;
    for (;;) ;
}
__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0x1F0000\n b test\n .ltorg"); }
