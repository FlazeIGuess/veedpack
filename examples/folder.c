/* VeedPack example: files on the memory card. Lists the main folder, shows the beginning of a text file and adds a line to C:/HELLO.TXT.
 *
 *     python examples/run.py folder -c LICENSE                                         docs/programming/drivers.md */
#include "../src/files/files.h"

static struct disk card = { 0, card_read, card_write, card_flush };                 /* the file system works with every medium that offers these functions */

static int list(const char *path)
{
    struct entry *e = mem_alloc(sizeof *e);                 /* 272 bytes: better here than on the stack */
    struct folder *f;
    int r;
    if (!e) return E_NO_MEMORY;
    r = folder_open(&f, path);
    if (r >= 0) {
        while ((r = folder_next(f, e)) > 0)
            log_line("%s%s  %u bytes  %04u-%02u-%02u", e->name, e->folder ? "/" : "", e->size, e->changed.year, e->changed.month, e->changed.day);
        folder_close(f);
    }
    mem_free(e);
    return r;
}

static int show_text(const char *path)
{
    struct file *f;
    char s[101];
    u32 i;
    int r = file_open(&f, path, FILE_READ);
    if (r < 0) return r;
    r = file_read(f, s, sizeof s - 1);                      /* the number of bytes, fewer at the end of the file */
    if (r >= 0) {
        s[r] = 0;
        for (i = 0; s[i]; i++) if (s[i] == '\n' || s[i] == '\r') s[i] = ' ';
        log_line("%s begins with: %s", path, s);
    }
    file_close(f);
    return r;
}

static int add_line(const char *path)
{
    struct file *f;
    struct date d;
    char s[60];
    int r = file_open(&f, path, FILE_WRITE | FILE_CREATE | FILE_APPEND), n, closed;
    if (r < 0) return r;
    rtc_get(&d);
    n = fmt(s, sizeof s, "Hello from the camera, %04u-%02u-%02u %02u:%02u\r\n", d.year, d.month, d.day, d.hour, d.minute);
    r = file_write(f, s, n);
    closed = file_close(f);                                 /* only now everything is on the card, so its result counts, too */
    return r < 0 ? r : closed;
}

void main_thread(void *none)
{
    int r;
    (void)none;
    power_init();
    rtc_init();                                             /* for the time of the files */
    r = card_start();
    if (r >= 0) { card.sectors = card_sectors(); r = drive_mount(DRIVE_CARD, &card); }
    if (r < 0) log_line("no usable card: error %d", r);
    else {
        struct drive_info i;
        drive_get_info(DRIVE_CARD, &i);
        log_line("card \"%s\": %u of %u KB are free", i.label, i.free_kb, i.total_kb);
        if ((r = add_line("C:/HELLO.TXT")) < 0) log_line("HELLO.TXT: error %d", r);
        if ((r = list("C:/")) < 0) log_line("folder: error %d", r);
        if ((r = show_text("C:/LICENSE")) < 0) log_line("LICENSE: error %d", r);
        drive_unmount(DRIVE_CARD, false);                   /* false = the card is still there: writes what is left */
    }
    system_restart();
}
