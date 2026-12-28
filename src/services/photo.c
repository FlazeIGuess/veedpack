/* VeedPack: taking photos */
#include "photo.h"

#define QUALITY 88

/* ---------------------------------------------------------------- Exif: what programs on a computer want to know about a photo */

enum { ASCII = 2, SHORT = 3, LONG = 4, UNDEFINED = 7 };

struct exif { u8 *head, *next, *text; };                    /* head: everything counts from here; next: the next entry; text: where values go that do not fit into an entry */

static void put16(u8 *p, u32 v) { p[0] = v; p[1] = v >> 8; }
static void put32(u8 *p, u32 v) { put16(p, v); put16(p + 2, v >> 16); }

static void entry(struct exif *e, u32 tag, u32 type, u32 count, u32 value)
{
    put16(e->next, tag);
    put16(e->next + 2, type);
    put32(e->next + 4, count);
    put32(e->next + 8, value);
    e->next += 12;
}

static void words(struct exif *e, u32 tag, const char *s)
{
    u32 n = strlen(s) + 1;
    entry(e, tag, ASCII, n, e->text - e->head);
    memcpy(e->text, s, n);
    e->text += n + 1 & ~1u;
}

static void table(struct exif *e, u32 entries)              /* begins at e->text */
{
    e->next = e->text + 2;
    put16(e->text, entries);
    e->text = e->next + entries * 12 + 4;
    put32(e->text - 4, 0);                                  /* no other table behind it */
}

static u32 exif(u8 *to, u32 w, u32 h)                       /* returns the length */
{
    struct exif e = { to + 10, 0, to + 18 };
    struct date d;
    char when[24];
    u32 n;
    rtc_get(&d);
    fmt(when, sizeof when, "%04u:%02u:%02u %02u:%02u:%02u", d.year, d.month, d.day, d.hour, d.minute, d.second);
    memcpy(to, "\xFF\xE1\0\0" "Exif\0\0" "II*\0", 14);
    put32(to + 14, 8);
    table(&e, 6);
    words(&e, 0x010F, "VeedPack");                          /* tags have to be in rising order */
    words(&e, 0x0110, "Video Projector Camera");
    entry(&e, 0x0112, SHORT, 1, 1);                         /* upright */
    words(&e, 0x0131, "VeedPack " VERSION);
    words(&e, 0x0132, when);
    entry(&e, 0x8769, LONG, 1, e.text - e.head);
    table(&e, 5);
    entry(&e, 0x9000, UNDEFINED, 4, '0' | '2' << 8 | '2' << 16 | '0' << 24);
    words(&e, 0x9003, when);
    entry(&e, 0xA001, SHORT, 1, 1);
    entry(&e, 0xA002, LONG, 1, w);
    entry(&e, 0xA003, LONG, 1, h);
    n = e.text - to;
    to[2] = (n - 2) >> 8;
    to[3] = n - 2;
    return n;
}

/* ---------------------------------------------------------------- the file */

static int write(const char *path, const u8 *data, u32 bytes)
{
    struct file *f;
    int r = file_open(&f, path, FILE_WRITE | FILE_CREATE | FILE_EMPTY), e;
    if (r < 0) return r;
    file_reserve(f, bytes);                                 /* in one piece it is quicker, but it works without, too */
    r = file_write(f, data, bytes);
    e = file_close(f);
    if (r >= 0) r = e;
    if (r < 0) file_remove(path);                           /* half a photo is of no use */
    return r;
}

int photo_save(const u8 *picture, u32 w, u32 h, char *path)
{
    u8 head[400] ALIGN(4);
    struct jpeg_order o = { .picture = picture, .w = w, .h = h, .quality = QUALITY, .extra = head };
    int r;
    o.extra_bytes = exif(head, w, h);
    o.room = w * h / 2 + 4096 & ~31u;
    if (!(o.to = mem_alloc(o.room))) return E_NO_MEMORY;
    while ((r = jpeg_encode(&o)) == E_FULL && o.quality > 30) o.quality -= 15;                        /* only pictures full of noise need more than 4 bits per dot */
    if (r >= 0) {
        int bytes = r;
        if ((r = media_new(path, MEDIA_PHOTO)) >= 0) r = write(path, o.to, bytes);
        if (r >= 0) r = drive_sync(path[0] == 'C' ? DRIVE_CARD : DRIVE_STORE);
    }
    mem_free(o.to);
    return MIN(r, 0);
}
