/* VeedPack: programs from the memory card. What they may use is in sdk/veedpack.h; tools/program.py makes them */
#define VEEDPACK_FIRMWARE
#include "ui.h"
#include "../services/audio.h"
#include "../services/settings.h"
#include "../services/storage.h"
#include "../../sdk/veedpack.h"

/* ---------------------------------------------------------------- what programs can use */

static const struct font *const fonts[] = { &font_small, &font_medium, &font_large, &font_numbers };

static s32 say(u16 *p, s32 x, s32 y, const char *s, u32 f, u32 color) { return text(p, x, y, s, fonts[MIN(f, 3)], color); }
static void fill_box(u16 *p, s32 x, s32 y, s32 w, s32 h, u32 color) { box(p, x, y, w, h, color); }
static void draw_frame(u16 *p, s32 x, s32 y, s32 w, s32 h, s32 thick, u32 color) { frame(p, x, y, w, h, thick, color); }
static void signal(u32 s) { audio_signal(s); }
static int more(void *who, void *to, u32 bytes) { return file_read(who, to, bytes); }

static int draw_photo(u16 *p, const char *path, u32 zoom, u32 x, u32 y)
{
    enum { PIECE = 0x10000 };
    struct jpeg_view v = { p, W, W, H, MAX(zoom, 100), x, y };
    struct jpeg_source s = { .more = more };
    struct file *f;
    int r = file_open(&f, path, FILE_READ);
    if (r < 0) return r;
    s.who = f;
    if (!(s.data = mem_alloc(PIECE))) r = E_NO_MEMORY;
    else if ((r = file_read(f, s.data, PIECE)) >= 0) { s.bytes = r; r = jpeg_draw(&s, &v); }
    mem_free(s.data);
    file_close(f);
    return r;
}

static const struct veedpack offer = {
    sizeof offer,
    now_ms, sleep_ms, rtc_get, mem_alloc, mem_free, mem_available, fmt, rnd,
    picture, show, say, fill_box, draw_frame, shade, feed, draw_photo, note, lamp_set, lamp_get,
    key, keys_down, busy, wake,
    signal, audio_stream,
    file_open, file_read, file_write, file_seek, file_tell, file_size, file_close, file_remove, folder_make, folder_open, folder_next, folder_close,
    camera_start, camera_stop, camera_picture,
    thread_start, sem_wait, sem_post,
};

/* ---------------------------------------------------------------- loading */

struct head { char magic[8]; u32 format, bytes, bss, entry, places, stack, crc; char name[28]; };
struct job { void (*start)(const struct veedpack *v); struct sem done; };

static int look(struct file *f, struct head *h)             /* 0 = a program that we can run */
{
    int r = file_read(f, h, sizeof *h);
    if (r < 0) return r;
    if (r != sizeof *h || memcmp(h->magic, "VPROGRAM", 8) || h->format != 1) return E_BAD_DATA;
    if (h->bytes > 0x600000 || h->bss > 0x600000 || h->places > h->bytes / 4 || h->entry >= h->bytes || file_size(f) != sizeof *h + h->bytes + h->places * 4) return E_BAD_DATA;
    h->name[27] = 0;
    return 0;
}

static int load(struct file *f, const struct head *h, u8 **out)
{
    u32 body = h->bytes + h->places * 4, i, *places;
    u8 *p = mem_alloc(MAX(body, h->bytes + h->bss));
    int r;
    if (!p) return E_NO_MEMORY;
    r = file_read(f, p, body);
    if (r >= 0 && ((u32)r != body || crc32(0, p, body) != h->crc)) r = E_BAD_DATA;
    places = (u32 *)(p + h->bytes);
    for (i = 0; i < h->places && r >= 0; i++) {
        if (places[i] & 3 || places[i] >= h->bytes) r = E_BAD_DATA;
        else *(u32 *)(p + places[i]) += (u32)p;
    }
    if (r < 0) { mem_free(p); return r; }
    memset(p + h->bytes, 0, h->bss);
    *out = p;
    return 0;
}

static void run(void *arg)
{
    struct job *j = arg;
    j->start(&offer);
    sem_post(&j->done);
}

static int run_file(const char *path)
{
    struct job j = { 0 };
    struct head h;
    struct file *f;
    u8 *p = 0;
    u32 before = mem_available(), after;
    int r = file_open(&f, path, FILE_READ);
    if (r < 0) return r;
    if ((r = look(f, &h)) >= 0) r = load(f, &h, &p);
    file_close(f);
    if (r < 0) return r;
    j.start = (void (*)(const struct veedpack *))(p + h.entry);
    if (thread_start("program", run, &j, PRIO_MAIN, MAX(h.stack, 4096))) sem_wait(&j.done, FOREVER); else r = E_NO_MEMORY;
    sleep_ms(20);                                           /* its thread is really gone */
    audio_stream(0, 0);
    mem_free(p);
    after = mem_available();
    if (after + 4096 < before) log_line("%s: %u KB of memory not given back", h.name, (before - after) >> 10);
    return r;
}

/* ---------------------------------------------------------------- the list */

#define PROGRAMS 60
struct found { char name[28], path[80]; };

static u32 search(struct found *out)
{
    struct entry *e = mem_alloc(sizeof *e);
    struct folder *d;
    struct file *f;
    struct head h;
    u32 n = 0, i;
    if (!e || folder_open(&d, "C:/VEEDPACK") < 0) { mem_free(e); return 0; }
    while (n < PROGRAMS && folder_next(d, e) > 0) {
        struct found o;
        if (e->folder || strlen(e->name) > 60) continue;
        fmt(o.path, sizeof o.path, "C:/VEEDPACK/%s", e->name);
        if (file_open(&f, o.path, FILE_READ) < 0) continue;
        if (look(f, &h) >= 0) {
            memcpy(o.name, h.name, sizeof o.name);
            for (i = n++; i && strcmp(out[i - 1].name, o.name) > 0; i--) out[i] = out[i - 1];
            out[i] = o;
        }
        file_close(f);
    }
    folder_close(d);
    mem_free(e);
    return n;
}

void program_page(void)
{
    static u32 place;
    struct found *a;
    struct line l[PROGRAMS];
    u32 n, i;
    if (!with_card() || !(a = mem_alloc(PROGRAMS * sizeof *a))) return;
    n = search(a);
    for (i = 0; i < n; i++) l[i] = (struct line){ a[i].name, 0 };
    if (!n) note("No programs", "Copy .VPP files into the", "folder VEEDPACK of the card.");
    place = MIN(place, n ? n - 1 : 0);
    while (n && (i = list("Programs", l, n, &place)) < n) {
        int r = run_file(a[i].path);
        if (r < 0) note("It did not start", r == E_NO_MEMORY ? "It needs more memory than" : "The file is damaged or", r == E_NO_MEMORY ? "the camera has." : "for another version.");
        if (leave) break;
    }
    mem_free(a);
}
