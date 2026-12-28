/* VeedPack: recording films
 *
 *   sensor or screen -> raw pictures -> thread "pack": JPEG -> packs -> thread "write": the file
 *                                     microphone -> ring ---------------^
 * A card sometimes needs a quarter of a second for one single write. The packs are the reserve for that. When it runs low, the pictures get a lower quality. */
#include "film.h"
#include "avi.h"
#include "listen.h"
#include "usb.h"

enum { RAWS = 3, PACKS = 12, PACK_BYTES = 0x24000, RING = 32768, BEST = 70, WORST = 20, LEAST = 8, SLOT_MS = 1000 / FILM_RATE };         /* quality: normal, for a slow card, for pictures that do not fit into a pack otherwise */
#define END 0xFFFFFFFF
#define KEEP_KB 6144                                        /* so much of the card stays free: the index at the end of a film needs room, too */

struct pack { u8 *data; u32 bytes, gap; };                  /* gap: so many pictures are missing before this one */
struct part { u32 x, y, w, h; };

static struct {
    struct film_plan plan;
    char path[MEDIA_PATH];
    struct avi *avi;
    u8 *raw[RAWS], *other;                                  /* other: the picture in the size that the encoder gets, 0 = the raw one is right already */
    struct part part;                                       /* of the raw picture */
    u32 w, h;                                               /* what the encoder gets: the size in the file or half of it */
    struct pack pack[PACKS];
    u32 packs;
    struct queue raw_free, raw_full, pack_free, pack_full;
    u32 places[4][PACKS + 1];
    struct sem ended;
    volatile bool stop;
    volatile int error;
    u32 start, slot;                                        /* slot: number of the last picture since the start */
    u32 quality, lost, pictures, all_pictures;              /* pictures: in this file */
    u64 bytes;                                              /* of the files before this one */
} film;
static struct { s16 *data; volatile u32 in, out; u32 missing; } ring;               /* in and out only grow */

/* ---------------------------------------------------------------- sound */

static void put_sound(const s16 *s)
{
    s16 *to = ring.data + ring.in % RING;
    if (s) memcpy(to, s, SOUND_PIECE * 2); else memset(to, 0, SOUND_PIECE * 2);
    ring.in += SOUND_PIECE;
}

static void hear(const s16 *s)
{
    if (!ring.data) return;
    while (ring.missing && ring.in - ring.out <= RING - SOUND_PIECE) { put_sound(0); ring.missing--; }                /* silence, or everything after it would be too early */
    if (!ring.missing && ring.in - ring.out <= RING - SOUND_PIECE) put_sound(s); else ring.missing++;
}

static int write_sound(u32 least)
{
    int r = 0;
    while (ring.data && r >= 0 && ring.in - ring.out >= least) {
        u32 at = ring.out % RING, n = MIN(ring.in - ring.out, RING - at);
        r = avi_add_sound(film.avi, ring.data + at, n);
        ring.out += n;
    }
    return r;
}

/* ---------------------------------------------------------------- packing */

/* Where the picture belongs that is ready now: the number of pictures that are missing before it, or END = it came too early.
 * Small differences do not count, only when a whole picture has got lost. */
static u32 gap_before(void)
{
    s32 late = now_ms() - film.start - (film.slot + 1) * SLOT_MS;
    u32 gap = late >= SLOT_MS ? late / SLOT_MS : 0;
    if (late <= -SLOT_MS) return END;
    film.slot += gap + 1;
    return gap;
}

static bool shapes(void)                                    /* true = the raw pictures have to be scaled */
{
    const struct film_plan *p = &film.plan;
    u32 zoom = MAX(p->zoom, 100), w = p->w * 100 / zoom, h = p->h * 100 / zoom;
    bool half = p->to_w > p->w || (p->to_w > 640 && zoom > 100);                    /* only as a webcam: the computer gets the size that it wants, the encoder doubles the picture */
    film.w = p->to_w >> half;
    film.h = p->to_h >> half;
    if (w * p->to_h > h * p->to_w) w = h * p->to_w / p->to_h; else h = w * p->to_h / p->to_w;
    film.part = (struct part){ (p->w - w) / 2 & ~1u, (p->h - h) / 2 & ~1u, w & ~1u, h & ~1u };
    return film.part.w != film.w || film.part.h != film.h || film.w != p->w || film.h != p->h;
}

static const u8 *scaled(const u8 *picture)
{
    const struct part *t = &film.part;
    struct scale_job j = { picture, LAYOUT_420, film.plan.w, film.plan.h, t->x, t->y, t->w, t->h, film.other, LAYOUT_420, film.w, film.h, film.w };
    if (!film.other) return picture;
    return picture_scale(&j) < 0 ? 0 : film.other;
}

static void pack_one(const u8 *picture, u32 gap)
{
    struct jpeg_order o = { .picture = scaled(picture), .w = film.w, .h = film.h, .twice = film.plan.to_w > film.w, .quality = film.quality, .room = PACK_BYTES };
    struct pack *k;
    u32 i;
    int r;
    queue_get(&film.pack_free, &i, FOREVER);
    k = film.pack + i;
    o.to = k->data;
    r = o.picture ? jpeg_encode(&o) : E_HARDWARE;
    k->bytes = r < 0 ? 0 : r;                               /* 0: the picture before stays */
    k->gap = gap;
    if (r == E_FULL) film.quality = MAX(film.quality, LEAST + 10) - 10;
    else if (film.pack_free.count < film.packs / 2) film.quality = MIN(film.quality, MAX(film.quality, WORST + 3) - 3);
    else if (film.pack_free.count > film.packs - 3 && film.quality < BEST && r < PACK_BYTES * 3 / 4 && film.slot % 4 == 0) film.quality++;
    film.lost += gap + (r < 0);
    queue_put(&film.pack_full, i);
}

static void pack_thread(void *none)
{
    u32 i, gap, orders = 0;
    (void)none;
    if (film.plan.screen) while (queue_get(&film.raw_full, &i, FOREVER) && i != END) {
        pack_one(film.raw[i & 3], i >> 2);
        queue_put(&film.raw_free, i & 3);
    } else while (!film.stop) {
        u8 *p;
        while (queue_get(&film.raw_free, &i, 0)) {          /* the sensor always finds an empty one */
            if (camera_large(film.raw[i]) < 0) { queue_put(&film.raw_free, i); break; }
            orders++;
        }
        if (!(p = camera_large_ready(200))) continue;
        orders--;
        for (i = 0; i < RAWS - 1 && film.raw[i] != p; i++) ;
        if ((gap = gap_before()) != END) pack_one(p, gap);
        queue_put(&film.raw_free, i);
    }
    while (orders && camera_large_ready(300)) orders--;     /* the sensor must not write into memory that belongs to somebody else in a moment */
    if (orders) panic("film: the image sensor has stopped");
    queue_put(&film.pack_full, END);
    sem_post(&film.ended);
}

void film_screen(const u16 *picture)
{
    u32 i, gap;
    if (film.stop || !film.plan.screen || !queue_get(&film.raw_free, &i, 0)) return;
    if ((gap = gap_before()) == END) { queue_put(&film.raw_free, i); return; }
    picture_from_rgb(film.raw[i], picture, film.plan.w, film.plan.h);
    queue_put(&film.raw_full, i | gap << 2);
}

/* ---------------------------------------------------------------- writing */

static bool ours(const char *path) { return strlen(path) == 28 && !memcmp(path, "C:/DCIM/", 8) && !memcmp(path + 11, "VEED/VEED", 9); }

static int make_room(u32 kb)
{
    struct media_list l = { 0 };
    struct drive_info d;
    u32 i;
    int r = drive_get_info(DRIVE_CARD, &d);
    if (r < 0 || d.free_kb >= kb) return r;
    if (!film.plan.minutes) return E_FULL;
    r = media_find(&l, MEDIA_FILM);
    for (i = 0; i < l.count && r >= 0 && d.free_kb < kb; i++) {
        const struct media *m = l.item[i];
        if (m->locked || !ours(m->path) || !strcmp(m->path, film.path)) continue;
        log_line("deleted for the new film: %s", m->path);
        if ((r = file_remove(m->path)) >= 0) r = drive_get_info(DRIVE_CARD, &d);
    }
    media_forget(&l);
    return r < 0 ? r : d.free_kb < kb ? E_FULL : 0;
}

static int open_file(void)
{
    struct avi_plan a = { film.plan.to_w, film.plan.to_h, film.plan.sound ? LISTEN_RATE : 0, 0 };
    u32 room = KEEP_KB * 2 + film.plan.minutes * 60 * 2500; /* 2.5 MB per second */
    int r = make_room(room);
    if (r < 0 || (r = media_new(film.path, MEDIA_FILM)) < 0) return r;
    film.pictures = 0;
    return avi_create(&film.avi, film.path, &a);
}

static int close_file(void)
{
    int r;
    if (!film.avi) return 0;
    write_sound(1);
    film.bytes += avi_size(film.avi);
    r = avi_finish(film.avi, film.pictures * SLOT_MS);
    film.avi = 0;
    return r;
}

static int write_one(const struct pack *k)
{
    u32 i;
    int r = 0;
    for (i = 0; i < k->gap && r >= 0; i++) r = avi_add_picture(film.avi, 0, 0);
    if (r >= 0) r = avi_add_picture(film.avi, k->data, k->bytes);
    film.pictures += k->gap + 1;
    film.all_pictures += k->gap + 1;
    if (r >= 0) r = write_sound(LISTEN_RATE / 8);
    if (r >= 0 && film.pictures % (FILM_RATE * 5) < k->gap + 1) { r = avi_sync(film.avi); if (r >= 0) r = make_room(KEEP_KB); }
    if (r >= 0 && ((film.plan.minutes && film.pictures >= film.plan.minutes * 60 * FILM_RATE) || avi_size(film.avi) > AVI_LIMIT - 0x1000000))
        if ((r = close_file()) >= 0) r = open_file();
    return r;
}

static int send_one(const struct pack *k)                   /* to the computer */
{
    int r = k->bytes && !film.pack_full.count ? webcam_send(k->data, k->bytes, film.plan.to_w, 200) : E_TIMEOUT;           /* not if a newer one is ready */
    film.all_pictures++;
    if (r != E_TIMEOUT) return r;
    film.lost++;
    film.quality = MAX(film.quality - 5, WORST);
    return 0;
}

static void write_thread(void *none)
{
    u32 i;
    int r = 0;
    (void)none;
    while (queue_get(&film.pack_full, &i, FOREVER) && i != END) {
        if (r >= 0 && (r = film.plan.cable ? send_one(film.pack + i) : write_one(film.pack + i)) < 0) { film.error = r; close_file(); }                 /* the rest is thrown away until somebody calls film_stop */
        queue_put(&film.pack_free, i);
    }
    if (r >= 0) r = close_file();
    if (r >= 0 && !film.plan.cable) r = drive_sync(DRIVE_CARD);
    if (r < 0 && !film.error) film.error = r;
    sem_post(&film.ended);
}

/* ---------------------------------------------------------------- start and end */

static void free_all(void)
{
    u32 i;
    for (i = 0; i < RAWS; i++) mem_free(film.raw[i]);
    for (i = 0; i < PACKS; i++) mem_free(film.pack[i].data);
    mem_free(film.other);
    mem_free(ring.data);
    ring.data = 0;
}

static int prepare(void)
{
    const struct film_plan *p = &film.plan;
    u32 i;
    if (p->sound && !(ring.data = mem_alloc(RING * 2))) return E_NO_MEMORY;
    if (shapes() && !(film.other = mem_alloc(film.w * JPEG_LINES(film.h) * 3 / 2))) return E_NO_MEMORY;
    for (i = 0; i < RAWS; i++) if (!(film.raw[i] = mem_alloc(p->w * p->h * 3 / 2))) return E_NO_MEMORY;
    film.packs = p->cable ? 4 : PACKS;                      /* the computer always gets the newest picture, a reserve would only make it late */
    for (i = 0; i < film.packs; i++) if (!(film.pack[i].data = mem_alloc(PACK_BYTES))) return E_NO_MEMORY;
    queue_init(&film.raw_free, film.places[0], RAWS);
    queue_init(&film.raw_full, film.places[1], RAWS + 1);
    queue_init(&film.pack_free, film.places[2], PACKS);
    queue_init(&film.pack_full, film.places[3], PACKS + 1);
    for (i = 0; i < RAWS; i++) queue_put(&film.raw_free, i);
    for (i = 0; i < film.packs; i++) queue_put(&film.pack_free, i);
    return p->cable ? 0 : open_file();
}

int film_start(const struct film_plan *p)
{
    int r;
    if (!p->cable && storage_card() != CARD_READY) return E_NOT_THERE;
    memset(&film, 0, sizeof film);
    memset(&ring, 0, sizeof ring);
    film.plan = *p;
    film.quality = BEST - 10;
    if ((r = prepare()) < 0) { free_all(); return r; }
    film.start = now_ms();
    if (p->sound) listen_start(hear);
    if (thread_start("write", write_thread, 0, PRIO_FILES, 4096) && thread_start("pack", pack_thread, 0, PRIO_FILES, 2048)) return 0;
    panic("no memory for the threads of a film");           /* there were some MB a moment ago */
}

void film_get_state(struct film_state *s)
{
    struct avi *a = film.avi;
    *s = (struct film_state){ film.all_pictures * SLOT_MS, (film.bytes + (a ? avi_size(a) : 0)) >> 10, film.lost, film.quality, film.error };
}

int film_stop(void)
{
    film.stop = true;
    if (film.plan.screen) queue_put(&film.raw_full, END);
    if (film.plan.sound) listen_start(0);                   /* the microphone stays on, but the ring gets nothing more */
    sem_wait(&film.ended, FOREVER);
    sem_wait(&film.ended, FOREVER);
    free_all();
    return film.error;
}
