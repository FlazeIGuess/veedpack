/* VeedPack: films
 *
 * What a film of ours looks like:
 *      0   one sector with everything that changes: sizes, rate, length. It is always written as a whole, so its numbers fit together. It ends with the word "movi"
 *          and the head of the first piece: some players work out from these two how the places in the index are meant, so nothing may stand in between
 *    512   the pieces one behind the other: "00dc" = picture, "01wb" = sound, "JUNK" = filling, which players skip
 *    end   "idx1", the index
 *
 * Recording. Memory cards are quick only with large pieces, and the file system can write straight from the memory of the caller if they begin at a multiple of 512.
 * So the head of a picture lies at the very end of a sector and the picture begins with the next one. What comes between two pictures (the last bytes of the first
 * one, sound, filling, the head of the second one) is collected and written together. That makes two writes for a picture, and no sector is written twice.
 *
 * The index has 16 bytes for each piece, 1.4 MB in half an hour. But as the pieces lie one behind the other, it is enough to remember their sizes. When 1013 of them
 * have come together, this part of the index goes into the film as JUNK and the memory is free again. avi_finish makes the real index out of the parts, and
 * avi_repair has to look only at what comes behind the last one.
 *
 * Playing goes from head to head and needs no index; only avi_jump uses it. Nothing that is read is trusted: every place and every size is compared with the size
 * of the file. */
#include "avi.h"

#define SECTOR 512
#define LARGE 0x4000                                        /* so much is collected before it is written */
#define DIRECT 0x1000                                       /* smaller pictures are copied, that is quicker than one more write */
#define ENTRIES 1013                                        /* in one part of the index */
#define PARTS 1024                                          /* of one film: enough for more than five hours */
#define MARK 64                                             /* without an index: every 64th picture is remembered */
#define SEARCH 0x100000                                     /* so far we look for the next piece behind a damaged place */
#define PATIENCE 1000                                       /* so many unknown pieces in a row are skipped */

#define ID(a, b, c, d) ((a) | (b) << 8 | (c) << 16 | (d) << 24)
enum {
    RIFF = ID('R', 'I', 'F', 'F'), LIST = ID('L', 'I', 'S', 'T'), JUNK = ID('J', 'U', 'N', 'K'), AVI = ID('A', 'V', 'I', ' '), HDRL = ID('h', 'd', 'r', 'l'),
    AVIH = ID('a', 'v', 'i', 'h'), STRL = ID('s', 't', 'r', 'l'), STRH = ID('s', 't', 'r', 'h'), STRF = ID('s', 't', 'r', 'f'), INDX = ID('i', 'n', 'd', 'x'),
    VIDS = ID('v', 'i', 'd', 's'), AUDS = ID('a', 'u', 'd', 's'), MJPG = ID('M', 'J', 'P', 'G'), JPEG = ID('J', 'P', 'E', 'G'),
    MOVI = ID('m', 'o', 'v', 'i'), IDX1 = ID('i', 'd', 'x', '1'), DC = ID('0', '0', 'd', 'c'), WB = ID('0', '1', 'w', 'b'),
    OURS = ID('V', 'P', 'F', '1'), PART = ID('V', 'P', 'I', 'X'),                       /* the first words of our own JUNK */
};
enum { HAS_INDEX = 0x10, INTERLEAVED = 0x100, KEY_PICTURE = 0x10 };                     /* flags of the format */

struct sums { u32 pictures, sounds, sound_bytes, largest_picture, largest_sound; };     /* sounds: number of pieces */

enum { FILLING, SOUND, SMALL_PICTURE, PICTURE };            /* PICTURE: there is filling in front of it, as much as gap() says */
struct part {                                               /* a part of the index, 4 KB */
    u32 magic, crc;                                         /* crc: of everything behind it */
    u32 number, before;                                     /* 0, 1, 2 ...; where the part with the number before lies */
    u32 start, count;                                       /* the list begins with the piece at this place and leaves nothing out */
    struct sums sums;                                       /* of all pieces before */
    u32 list[ENTRIES];                                      /* kind << 30 | bytes */
};
_Static_assert(sizeof(struct part) == 4096, "a part of the index has to consist of whole sectors");

struct avi {
    struct file *file;
    int error;                                              /* of the card. While we write, the first one stays and nothing is written any more */
    u32 movi;                                               /* where this word stands; the places in the index count from there */
    u32 width, height, rate;
    u32 picture_id, sound_id;                               /* names of the pieces */
    struct sums sums;

    /* writing */
    u32 at, used;                                           /* the place in the file where "large" belongs, a multiple of 512; bytes in it */
    u32 sound;                                              /* inside of "large": data of the last piece of sound, which can still grow; 0 = there is none */
    u32 begun;                                              /* now_ms() at the first picture */
    u32 first_id, first_bytes;                              /* head of the first piece, because it belongs to the first sector; 0 = nothing has been recorded yet */
    u32 parts, safe;                                        /* parts of the index in the file; place of the last one that a power failure cannot take away any more */

    /* reading */
    u32 size, end, promised;                                /* of the file; pieces end here at the latest; so far the header says that there are pieces */
    u32 seen, seen_bytes;                                   /* what of the file is in "small" */
    u32 next, id, data, left;                               /* place of the next head; the piece before it: name, place and number of the bytes nobody has taken yet */
    u32 channels, bits, us, stream_us, pictures;            /* microseconds for each picture; stream_us: what the header of the stream says, 0 = nonsense */
    u32 number, shown;                                      /* of the next picture, of the last one */
    u32 index, index_bytes, base, marked;                   /* place of the first entry of idx1, 0 = none; base: is added to the places in it; marked: size of "table" */

    /* repairing */
    u32 main_header, picture_header, sound_header;          /* where they lie */
    u32 flags, block, streams, list;                        /* from the header: flags, bytes of one sample, number of streams; the last LIST between the pieces */
    u32 hole;                                               /* a damaged place that "step" has jumped over, 0 = there was none */
    bool ours, tired;                                       /* tired: "step" gave up because of too many unknown pieces, so this is not the end */
    bool survey;                                            /* idx1 is not written yet, we only look what it will contain */

    u32 table[PARTS];                                       /* writing: places of the parts. Playing: pictures before each 16 KB of idx1, or places of some pictures */
    ALIGN(32) union { struct part part; u8 small[4096]; };
    ALIGN(32) u8 large[LARGE];
};

static struct avi *new_film(void)
{
    struct avi *a = mem_alloc(sizeof *a);
    if (a) memset(a, 0, sizeof *a - sizeof a->large);       /* "large" is only a buffer, everybody fills it before he uses it */
    return a;
}

/* ---------------------------------------------------------------- the parts of the index */

static u32 gap(u32 at)                                      /* filling in front of a head at this place, so that what follows the head begins at a multiple of 512 */
{
    u32 n = -(at + 8) % SECTOR;
    return n && n < 8 ? n + SECTOR : n;                     /* the filling has a head, too */
}

static u32 pass(u32 entry, u32 *at)                         /* goes over one piece of a list; returns the place of its head */
{
    u32 head = *at + (entry >> 30 == PICTURE ? gap(*at) : 0), bytes = entry << 2 >> 2;
    *at = head + 8 + bytes + (bytes & 1);
    return head;
}

static void count(struct sums *s, u32 entry)
{
    u32 bytes = entry << 2 >> 2;
    if (entry >> 30 == SOUND) {
        s->sounds++;
        s->sound_bytes += bytes;
        s->largest_sound = MAX(s->largest_sound, bytes);
    } else if (entry >> 30 != FILLING) {
        s->pictures++;
        s->largest_picture = MAX(s->largest_picture, bytes);
    }
}

static void note(struct avi *a, u32 kind, u32 bytes)
{
    u32 entry = kind << 30 | bytes;
    if (a->part.count < ENTRIES) a->part.list[a->part.count++] = entry;
    count(&a->sums, entry);
    if (a->first_id) return;
    a->first_id = kind == SOUND ? a->sound_id : a->picture_id;
    a->first_bytes = bytes;
}

static void begin_part(struct avi *a)                       /* a new list, from here on */
{
    struct part *p = &a->part;
    p->magic = PART;
    p->number = a->parts;
    p->before = a->parts ? a->table[a->parts - 1] : 0;
    p->start = a->at + a->used;
    p->count = 0;
    p->sums = a->sums;
}

static int read_at(struct avi *a, u32 at, void *to, u32 bytes)          /* number of bytes, less only at the end of the file */
{
    int r = file_seek(a->file, at);
    if (r >= 0) r = file_read(a->file, to, bytes);
    if (r < 0) a->error = r;
    return r;
}

static bool load_part(struct avi *a, u32 place)
{
    const struct part *p = &a->part;
    a->seen_bytes = 0;                                      /* it shares the memory with "small" */
    return read_at(a, place, &a->part, sizeof *p) == sizeof *p && p->magic == PART && p->number < PARTS && p->count <= ENTRIES
        && p->crc == crc32(0, &p->number, sizeof *p - 8);
}

/* ---------------------------------------------------------------- writing: after an error these functions do nothing any more */

static void write_at(struct avi *a, u32 at, const void *from, u32 bytes)
{
    int r = 0;
    if (a->error || !bytes) return;
    if (file_tell(a->file) != at) r = file_seek(a->file, at);
    if (r >= 0) r = file_write(a->file, from, bytes);
    if (r < 0) a->error = r;
}

static void write_word(struct avi *a, u32 at, u32 value) { write_at(a, at, &value, 4); }

static void append(struct avi *a, const void *from, u32 bytes)
{
    write_at(a, a->at, from, bytes);
    if (!a->error) a->at += bytes;
}

static void flush(struct avi *a)                            /* writes the whole sectors that have been collected; the rest moves to the beginning */
{
    u32 whole = a->used & ~(SECTOR - 1);
    append(a, a->large, whole);
    if (a->error) return;
    a->used -= whole;
    memcpy(a->large, a->large + whole, a->used);
}

static void put(struct avi *a, const void *data, u32 bytes)
{
    const u8 *from = data;
    u32 n;
    for (; bytes && !a->error; from += n, bytes -= n) {
        if (a->used == LARGE || (bytes >= DIRECT && a->used % SECTOR == 0)) flush(a);
        if (bytes >= DIRECT && !a->used) append(a, from, n = bytes & ~(SECTOR - 1));
        else {
            n = MIN(bytes, LARGE - a->used);
            memcpy(a->large + a->used, from, n);
            a->used += n;
        }
    }
}

static void head(struct avi *a, u32 id, u32 bytes)
{
    u32 h[2] = { id, bytes };
    put(a, h, sizeof h);
}

static void fill(struct avi *a, u32 bytes)                  /* takes so much room, nothing or at least 8 bytes */
{
    u32 n;
    if (!bytes) return;
    head(a, JUNK, bytes - 8);
    for (bytes -= 8; bytes && !a->error; bytes -= n) {
        if (a->used == LARGE) flush(a);
        n = MIN(bytes, LARGE - a->used);
        memset(a->large + a->used, 0, n);
        a->used += n;
    }
}

static void empty(struct avi *a)                            /* writes everything that has been collected, also the last piece of a sector: only at the end of the file */
{
    flush(a);
    append(a, a->large, a->used);
    a->used = 0;
}

static void end_sound(struct avi *a)                        /* now its size is known */
{
    u32 bytes = a->used - a->sound;
    if (!a->sound) return;
    memcpy(a->large + a->sound - 4, &bytes, 4);
    a->sound = 0;
    note(a, SOUND, bytes);
}

static void store_part(struct avi *a)
{
    struct part *p = &a->part;
    if (!p->count) return;
    fill(a, gap(a->at + a->used));
    head(a, JUNK, sizeof *p);
    flush(a);
    p->crc = crc32(0, &p->number, sizeof *p - 8);
    append(a, p, sizeof *p);
    if (a->error) return;
    a->table[a->parts++] = a->at - sizeof *p;
    begin_part(a);
}

static void make_safe(struct avi *a)
{
    int r = a->error ? a->error : file_sync(a->file);
    if (r < 0) a->error = r;
    else a->safe = a->parts ? a->table[a->parts - 1] : 0;
}

static u32 pace(const struct avi *a, u32 ms)                /* microseconds for each picture. ms = 0: still unknown, so the sound or the clock has to tell the length */
{
    const struct sums *s = &a->sums;
    if (!ms) ms = s->sound_bytes ? s->sound_bytes / 2 * 1000ull / a->rate : now_ms() - a->begun;
    return s->pictures && ms ? MAX(((u64)ms * 1000 + s->pictures / 2) / s->pictures, 1) : 40000;
}

static void header(struct avi *a, u32 ms, u32 index)        /* index: where idx1 begins, 0 = there is none yet. "large" has to be empty */
{
    const struct sums *s = &a->sums;
    u32 us = pace(a, ms), speed = a->at / (us / 1000 * s->pictures / 1000 + 1), frame = a->width | a->height << 16, *h = (u32 *)a->large, n;
    const u32 film[] = {
        RIFF, a->at - 8, AVI, LIST, a->rate ? 292 : 192, HDRL,
        AVIH, 56, us, speed, 0, INTERLEAVED | (index ? HAS_INDEX : 0), s->pictures, 0, a->rate ? 2 : 1, MAX(s->largest_picture, s->largest_sound),
        a->width, a->height, 0, 0, 0, 0,
        LIST, 116, STRL, STRH, 56, VIDS, MJPG, 0, 0, 0, us, 1000000, 0, s->pictures, s->largest_picture, 0xFFFFFFFF, 0, 0, frame,
        STRF, 40, 40, a->width, a->height, 1 | 24 << 16, MJPG, a->width * a->height * 3, 0, 0, 0, 0,
    };
    const u32 sound[] = {
        LIST, 92, STRL, STRH, 56, AUDS, 0, 0, 0, 0, 2, a->rate * 2, 0, s->sound_bytes / 2, s->largest_sound, 0xFFFFFFFF, 2, 0, 0,
        STRF, 16, 1 | 1 << 16, a->rate, a->rate * 2, 2 | 16 << 16,
    };
    memset(h, 0, SECTOR);
    memcpy(h, film, sizeof film);
    n = COUNT(film);
    if (a->rate) { memcpy(h + n, sound, sizeof sound); n += COUNT(sound); }
    h[n] = JUNK;                                            /* up to the LIST with the pieces */
    h[n + 1] = a->movi - 8 - (n + 2) * 4;
    h[n + 2] = OURS;
    h[n + 3] = a->safe;
    n = a->movi / 4;
    h[n - 2] = LIST;
    h[n - 1] = (index ? index : a->at) - a->movi;
    h[n] = MOVI;
    h[n + 1] = a->first_id ? a->first_id : IDX1;            /* a film without any piece has an empty index here */
    h[n + 2] = a->first_bytes;
    write_at(a, 0, h, SECTOR);
}

/* ---------------------------------------------------------------- recording */

int avi_create(struct avi **out, const char *path, const struct avi_plan *plan)
{
    struct avi *a = new_film();
    int r;
    if (!a) return E_NO_MEMORY;
    a->width = plan->width;
    a->height = plan->height;
    a->rate = plan->rate;
    a->picture_id = DC;
    a->sound_id = WB;
    a->movi = SECTOR - 12;
    if ((r = file_open(&a->file, path, FILE_READ | FILE_WRITE | FILE_CREATE | FILE_EMPTY)) < 0) { mem_free(a); return r; }
    r = plan->reserve ? file_reserve(a->file, plan->reserve) : 0;
    if (r < 0 && r != E_FULL) a->error = r;                 /* E_FULL: there is less room than hoped for, but perhaps enough */
    a->at = SECTOR;
    header(a, 0, a->movi + 4);
    a->at = 0;                                              /* this sector stays in "large" and is written once more together with the head of the first piece */
    a->used = a->movi + 4;
    begin_part(a);
    if ((r = a->error) < 0) {
        file_close(a->file);
        file_remove(path);
        mem_free(a);
        return r;
    }
    *out = a;
    return 0;
}

u32 avi_size(const struct avi *a)                           /* with everything that avi_finish still adds: the last part of the index, filling, idx1 */
{
    return a->at + a->used + sizeof(struct part) + 3 * SECTOR + 16 * (a->sums.pictures + a->sums.sounds + 1);
}

static int ready(struct avi *a, u32 bytes)                  /* for one more piece */
{
    if (a->error) return a->error;
    if (bytes >> 30 || avi_size(a) + bytes > AVI_LIMIT - 2 * sizeof(struct part)) return E_FULL;        /* an entry of the list has 30 bits for the size */
    if (a->part.count < ENTRIES) return 0;
    if (a->parts == PARTS - 1) return E_FULL;               /* avi_finish needs the last one */
    store_part(a);
    return a->error;
}

int avi_add_picture(struct avi *a, const void *jpeg, u32 bytes)
{
    u32 kind = bytes < DIRECT ? SMALL_PICTURE : PICTURE;
    int r;
    end_sound(a);
    if ((r = ready(a, bytes)) < 0) return r;
    if (!a->sums.pictures) a->begun = now_ms();
    if (kind == PICTURE) fill(a, gap(a->at + a->used));
    head(a, DC, bytes);
    put(a, jpeg, bytes);
    if (bytes & 1) put(a, "", 1);
    if (!a->error) note(a, kind, bytes);
    return a->error;
}

int avi_add_sound(struct avi *a, const s16 *samples, u32 count)
{
    const u8 *from = (const u8 *)samples;
    u32 bytes = a->rate ? count * 2 : 0, n;
    int r;
    for (; bytes && !a->error; from += n, bytes -= n) {
        if (!a->sound) {
            if ((r = ready(a, bytes)) < 0) return r;
            if (a->used > LARGE - SECTOR) flush(a);
            head(a, WB, 0);
            a->sound = a->used;
        }
        n = MIN(bytes, LARGE - a->used);
        memcpy(a->large + a->used, from, n);
        a->used += n;
        if (a->used == LARGE) { end_sound(a); flush(a); }
    }
    return a->error;
}

int avi_sync(struct avi *a)
{
    u32 n;
    int r;
    end_sound(a);
    if ((r = ready(a, 0)) < 0) return r;
    if (a->first_id) {
        if ((n = -a->used % SECTOR)) {                      /* the piece that comes next begins with a sector of its own, so nothing has to be written again */
            if (n < 8) n += SECTOR;
            fill(a, n);
            note(a, FILLING, n - 8);
        }
        flush(a);
        header(a, 0, 0);
    }
    make_safe(a);
    return a->error;
}

static void add_entry(struct avi *a, u32 id, u32 place, u32 bytes)      /* to idx1 */
{
    u32 e[4] = { id, bytes ? KEY_PICTURE : 0, place - a->movi, bytes };
    if (!a->survey) put(a, e, sizeof e);
}

static void add_part(struct avi *a, u32 number)             /* a list from the file becomes entries of idx1 */
{
    u32 at, i, entry, place;
    if (!load_part(a, a->table[number]) && !a->error) a->error = E_BAD_DATA;
    if (a->error) return;
    for (at = a->part.start, i = 0; i < a->part.count; i++) {
        entry = a->part.list[i];
        place = pass(entry, &at);
        if (entry >> 30 != FILLING) add_entry(a, entry >> 30 == SOUND ? a->sound_id : a->picture_id, place, entry << 2 >> 2);
    }
}

static void complete(struct avi *a, u32 ms)                 /* everything that comes behind the last piece, then the header */
{
    u32 bytes = 16 * (a->sums.pictures + a->sums.sounds), size = file_size(a->file) & ~1, index, n;
    if (!a->first_id) return;                               /* avi_create has already written all there is */
    store_part(a);                                          /* now all of them are in the file, and the memory is free to read them one after the other */
    n = a->at + 8 + bytes;
    fill(a, size > n + SECTOR ? size - n : gap(a->at));     /* the first one only after go_back: nothing of what was there before may stay behind the index */
    index = a->at + a->used;
    head(a, IDX1, bytes);
    for (n = 0; n < a->parts && !a->error; n++) add_part(a, n);
    empty(a);
    make_safe(a);                                           /* the header may speak of the index only when it is really there */
    header(a, ms, index);
}

/* The card is full or something could not be written. The room that the file has already is enough if the film ends a little earlier: looks for the last piece
 * behind which the index fits, and continues there */
static bool go_back(struct avi *a)
{
    u32 written = a->at, size = MAX(file_size(a->file), written), place = 0, at, i, n;
    struct part *p = &a->part;
    struct sums s;
    a->error = 0;
    if (p->number != a->parts) p->count = 0;                /* it is in the file already */
    for (;;) {
        for (i = n = 0, at = p->start, s = p->sums; i < p->count; i++) {
            pass(p->list[i], &at);
            count(&s, p->list[i]);
            if (at > written || at + 3 * SECTOR + sizeof *p + 16 * (s.pictures + s.sounds) > size) break;
            n = i + 1;
            place = at;
            a->sums = s;
        }
        if (n) break;
        if (!a->parts || !load_part(a, a->table[a->parts - 1])) return false;
        a->parts--;
    }
    p->count = n;
    a->at = place & ~(SECTOR - 1);
    a->used = place % SECTOR;
    return read_at(a, a->at, a->large, a->used) == (int)a->used;
}

int avi_finish(struct avi *a, u32 ms)                       /* 0 also if an error has ended the recording before: the film is fine then, only a little shorter */
{
    u32 all = a->sums.pictures;
    int r, c;
    end_sound(a);
    if (!a->error) complete(a, ms);
    if ((r = a->error) < 0 && go_back(a)) {
        complete(a, all ? (u64)ms * a->sums.pictures / all : ms);           /* the pictures that are missing now do not count for the time either */
        r = a->error;
    }
    c = file_close(a->file);
    mem_free(a);
    return r < 0 ? r : c;
}

/* ---------------------------------------------------------------- reading */

static u32 half(const u8 *p) { return p[0] | p[1] << 8; }   /* numbers can lie anywhere, but the processor reads words only at multiples of 4 */
static u32 word(const u8 *p) { return half(p) | half(p + 2) << 16; }

static const u8 *look(struct avi *a, u32 at, u32 bytes)     /* at some bytes of the file, at most 512, until the next look; 0 = they are not there */
{
    int r;
    if (at > a->size || bytes > a->size - at) return 0;
    if (at < a->seen || at + bytes > a->seen + a->seen_bytes) {
        a->seen = at & ~(SECTOR - 1);
        a->seen_bytes = 0;
        if ((r = read_at(a, a->seen, a->small, sizeof a->small)) < 0) return 0;
        a->seen_bytes = r;
        if (at + bytes > a->seen + a->seen_bytes) return 0;
    }
    return a->small + (at - a->seen);
}

static bool is_name(u32 id)                                 /* four characters that can be printed */
{
    u32 i;
    for (i = 0; i < 4; i++, id >>= 8) if ((id & 255) < ' ' || (id & 255) > '~') return false;
    return true;
}

static enum avi_kind kind_of(const struct avi *a, u32 id)
{
    if ((id | 1 << 24) == a->picture_id) return AVI_PICTURE;                            /* "00db" is the same as "00dc" */
    return id && id == a->sound_id ? AVI_SOUND : AVI_END;
}

static bool is_jpeg(u32 id) { id &= ~0x20202020; return id == MJPG || id == JPEG; }     /* in upper or lower case */

static u32 rate_us(u32 scale, u32 rate)                     /* microseconds of one picture, 0 = nonsense */
{
    u64 us = rate ? ((u64)scale * 1000000 + rate / 2) / rate : 0;
    return us >= 1000 && us <= 100000000 ? us : 0;
}

/* One stream. We play the first one with pictures in JPEG and the first one with simple sound. header, format: where the data of "strh" and "strf" lies */
static void read_stream(struct avi *a, u32 number, u32 header, u32 format, u32 bytes)
{
    u32 name = ID('0' + number / 10 % 10, '0' + number % 10, 0, 0), type, handler, us, length;
    const u8 *p = look(a, header, 48);
    if (!p) return;
    type = word(p);
    handler = word(p + 4);
    us = rate_us(word(p + 20), word(p + 24));
    length = word(p + 32);
    if (!(p = look(a, format, 20))) return;
    if (type == VIDS && !a->picture_id && bytes >= 40 && (is_jpeg(handler) || is_jpeg(word(p + 16)))) {
        a->picture_id = name | (DC & 0xFFFF0000);
        a->picture_header = header;
        a->width = word(p + 4);
        a->height = word(p + 8);
        if ((s32)a->height < 0) a->height = -a->height;     /* "upside down", which means nothing in JPEG */
        a->stream_us = us;
        if (us) a->us = us;
        if (length) a->pictures = length;
    }
    if (type == AUDS && !a->sound_id && half(p) == 1 && half(p + 2) - 1 < 2 && (half(p + 14) == 8 || half(p + 14) == 16) && word(p + 4) - 1 < 200000) {
        a->sound_id = name | (WB & 0xFFFF0000);
        a->sound_header = header;
        a->channels = half(p + 2);
        a->rate = word(p + 4);
        a->bits = half(p + 14);
        a->block = a->channels * a->bits / 8;
    }
}

static bool read_header(struct avi *a)                      /* up to the word "movi" */
{
    u32 at = 12, stream = 0, id, bytes, type, n;
    const u8 *h = look(a, 0, 12);
    if (!h || word(h) != RIFF || word(h + 8) != AVI) return false;
    for (n = 0; n < PATIENCE && (h = look(a, at, 12)); n++) {
        id = word(h);
        bytes = word(h + 4);
        type = word(h + 8);
        if (id == LIST && type == MOVI) {
            a->movi = at + 8;
            return a->main_header && a->picture_id && a->width && a->height;
        }
        if (id == LIST && (type == HDRL || type == STRL)) { at += 12; continue; }
        if (bytes > a->size - at - 8) return false;
        if (id == AVIH && bytes >= 40 && (h = look(a, at + 8, 40))) {
            a->main_header = at + 8;
            a->us = rate_us(word(h), 1000000);
            a->flags = word(h + 12);
            a->pictures = word(h + 16);
        }
        if (id == STRH && bytes >= 48) { stream = at + 8; a->streams++; }
        if (id == STRF && bytes >= 16 && stream) { read_stream(a, a->streams - 1, stream, at + 8, bytes); stream = 0; }
        if (id == INDX) a->streams = 99;                    /* a very large film of another kind: we can play its beginning, but not repair it */
        if (id == JUNK && type == OURS && (h = look(a, at + 12, 4))) { a->ours = true; a->safe = word(h); }
        at += 8 + bytes + (bytes & 1);
    }
    return false;
}

static bool entry_fits(struct avi *a, u32 id, u32 place)    /* the places in an index count from "movi" or from the beginning of the file: look at both */
{
    const u8 *h;
    u32 i;
    for (i = 0; i < 2; i++) {
        a->base = i ? 0 : a->movi;
        if ((h = look(a, a->base + place, 4)) && word(h) == id) return true;
    }
    return false;
}

static void find_index(struct avi *a)
{
    u32 at, bytes, n, id, all;
    const u8 *h = look(a, a->movi - 4, 4);
    a->end = a->promised = a->size;
    if (!h || (bytes = word(h)) > a->size - a->movi) return;                            /* the film was cut off */
    a->promised = at = a->movi + bytes + (bytes & 1);
    for (n = 0; n < 8 && (h = look(a, at, 8)); n++) {
        id = word(h);
        if ((bytes = word(h + 4)) > a->size - at - 8) return;
        if (id == IDX1) break;
        if (a->ours || kind_of(a, id) != AVI_END) return;   /* not finished: the header does not know these pieces, or the index does not come at once (in ours it does) */
        at += 8 + bytes + (bytes & 1);
    }
    if (n == 8 || !h) return;
    all = bytes / 16;
    for (n = 0; n < 64 && n < all && !a->error; n++) {      /* one entry that fits is enough. If the beginning of the film is damaged, one of the last 32 does */
        if (!(h = look(a, at + 8 + 16 * (n < 32 ? n : all + 31 - n), 16))) return;
        if (kind_of(a, id = word(h)) == AVI_END || !entry_fits(a, id, word(h + 8))) continue;
        a->index = at + 8;
        a->index_bytes = bytes & ~15;
        a->end = a->promised = at;
        return;
    }
}

static void begin_table(struct avi *a)
{
    a->marked = 1;
    a->table[0] = a->index ? 0 : a->movi + 4;               /* 0 pictures before the index begins; or the first picture comes behind this place */
}

static int open_film(struct avi **out, const char *path, u32 mode)
{
    struct avi *a = new_film();
    int r;
    if (!a) return E_NO_MEMORY;
    if ((r = file_open(&a->file, path, mode)) < 0) { mem_free(a); return r; }
    a->size = MIN(file_size(a->file), 0xFFFFFF00);          /* so that adding a few bytes to a place cannot go wrong */
    if (read_header(a)) find_index(a);
    else if (!a->error) a->error = E_BAD_DATA;
    if ((r = a->error) < 0) {                               /* also if the card could not be read: otherwise a film without its sound or its index would be the result */
        avi_close(a);
        return r;
    }
    if (!a->us) a->us = 40000;
    if (a->pictures > a->size / 8) a->pictures = 0;
    begin_table(a);
    a->next = a->movi + 4;
    *out = a;
    return 0;
}

static bool fits(const struct avi *a, u32 at, u32 bytes) { return at + 8 <= a->end && bytes <= a->end - at - 8; }      /* a piece with its head at this place */

static bool is_piece(struct avi *a, u32 at)                 /* surely, not only by chance */
{
    const u8 *h = look(a, at, 8);
    enum avi_kind k = h ? kind_of(a, word(h)) : AVI_END;
    u32 bytes;
    if (k == AVI_END || !fits(a, at, bytes = word(h + 4))) return false;
    if (k == AVI_PICTURE && bytes > 1 && (h = look(a, at + 8, 2)) && half(h) == 0xD8FF) return true;        /* every JPEG begins like this */
    at += 8 + bytes + (bytes & 1);
    return at >= a->end || ((h = look(a, at, 8)) && is_name(word(h)) && word(h + 4) <= a->size - at - 8);
}

/* The next piece behind a damaged place, 0 = none is near. Where the header does not say that there is anything, we do not look: old films could lie there */
static u32 search(struct avi *a, u32 at)
{
    u32 end = a->end, n, all;
    const u8 *h;
    if (at >= a->promised) return 0;
    if (end - at > SEARCH) end = at + SEARCH;
    for (at--; at < end && (h = look(a, at, 1)); at += n) { /* begins one before: some programs forget the byte that fills up odd sizes */
        all = a->seen + a->seen_bytes - at;
        for (n = 0; n < all && h[n] != (a->picture_id & 255); n++) ;                    /* quickly to the first character of a name */
        if (n == all) continue;
        if (is_piece(a, at + n)) return at + n;
        n++;
    }
    return 0;
}

static enum avi_kind step(struct avi *a)                    /* to the next picture or sound */
{
    enum avi_kind k;
    u32 at, bytes, n;
    const u8 *h;
    a->left = 0;
    for (n = 0; n < PATIENCE && (h = look(a, a->next, 8)); n++) {
        at = a->next;
        a->id = word(h);
        bytes = word(h + 4);
        if (a->id == IDX1) break;
        if (a->id == LIST) { a->list = at; a->next += 12; continue; }                   /* go inside */
        if (!is_name(a->id) || !fits(a, at, bytes)) {
            a->hole = at;
            if (!(at = search(a, at))) break;
            a->next = at;
            continue;
        }
        a->data = at + 8;
        a->next = a->data + bytes + (bytes & 1);
        if ((k = kind_of(a, a->id)) == AVI_END) continue;
        a->left = bytes;
        return k;
    }
    a->tired = n == PATIENCE;
    return AVI_END;
}

/* ---------------------------------------------------------------- playing */

int avi_open(struct avi **out, const char *path, struct avi_info *info)
{
    struct avi *a;
    int r = open_film(&a, path, FILE_READ);
    if (r < 0) return r;
    info->width = a->width;
    info->height = a->height;
    info->pictures = a->pictures;
    info->ms = (u64)a->pictures * a->us / 1000;
    info->us_per_picture = a->us;
    info->rate = a->rate;
    info->channels = a->channels;
    info->bits = a->bits;
    *out = a;
    return 0;
}

enum avi_kind avi_next(struct avi *a, u32 *bytes)
{
    enum avi_kind k;
    a->error = 0;
    k = step(a);
    *bytes = a->left;
    if (k != AVI_PICTURE) return k;
    if (!a->index && a->number == a->marked * MARK && a->marked < PARTS) a->table[a->marked++] = a->data - 8;
    a->shown = a->number++;
    return k;
}

/* Whoever has less room than the piece needs calls it again for the rest. After AVI_END the result tells whether it was the end (0) or an error of the card */
int avi_take(struct avi *a, void *to, u32 room)
{
    u32 all = MIN(room, a->left), rest, n, skip;
    const u8 *from;
    u8 *p = to;
    if (!a->left) return a->error;
    a->error = 0;
    for (rest = all; rest; rest -= n, p += n, a->data += n, a->left -= n) {
        if (rest >= sizeof a->small && a->data % SECTOR == 0 && a->data - a->seen >= a->seen_bytes) {       /* whole sectors go directly to the caller, */
            skip = ((u8 *)to - p) & 3;                      /* but only to a multiple of 4: in films of other programs the pictures can begin at any even place */
            n = (rest - skip) & ~(SECTOR - 1);
            if (read_at(a, a->data, p + skip, n) != (int)n) break;
            if (skip) memmove(p, p + skip, n);
        } else {                                            /* the rest together with the next head */
            if (!(from = look(a, a->data, 1))) break;
            n = MIN(rest, a->seen + a->seen_bytes - a->data);
            memcpy(p, from, n);
        }
    }
    return !rest ? (int)all : a->error ? a->error : E_BAD_DATA;
}

/* Goes through the index up to this picture; the next jump begins where the table says. An empty picture means that the one before stays, so that one is taken */
static bool find_by_index(struct avi *a, u32 number)
{
    u32 k = a->marked, n, i, all, place = 0;
    const u32 *e = (const u32 *)a->large;
    const u8 *h;
    bool found = false;
    while (a->table[--k] > number) ;
    for (n = a->table[k]; n <= number && k * LARGE < a->index_bytes; k++) {
        all = MIN(a->index_bytes - k * LARGE, LARGE);
        if (read_at(a, a->index + k * LARGE, a->large, all) != (int)all) return false;
        if (k == a->marked && k < PARTS) a->table[a->marked++] = n;
        for (i = 0; i < all / 4 && n <= number; i += 4) {
            if (kind_of(a, e[i]) != AVI_PICTURE) continue;
            if (e[i + 3] || !found) { found = true; place = a->base + e[i + 2]; a->number = n; }
            n++;
        }
    }
    a->next = place;
    return found && (h = look(a, place, 8)) && kind_of(a, word(h)) == AVI_PICTURE && fits(a, place, word(h + 4));
}

static bool walk(struct avi *a, u32 number)                 /* from head to head up to this picture */
{
    u32 place = 0, n = 0, bytes;
    enum avi_kind k = AVI_SOUND;
    while (a->number <= number && k != AVI_END) {
        k = avi_next(a, &bytes);
        if (k == AVI_PICTURE && (bytes || !place)) { place = a->data - 8; n = a->shown; }
    }
    if (!place || a->error) return false;
    a->next = place;
    a->number = a->shown = n;
    return true;
}

int avi_jump(struct avi *a, u32 ms)
{
    u64 n = ((u64)ms * 1000 + 999) / a->us;                 /* rounded so that the time of a picture leads to this picture */
    u32 number = a->pictures && n >= a->pictures ? a->pictures - 1 : MIN(n, 0x7FFFFFFF), back;
    a->left = 0;
    a->error = 0;
    if (a->index) {                                         /* if this entry is damaged, one of those before will do */
        for (back = 0; back <= number && !a->error; back = 2 * back + 1) if (find_by_index(a, number - back)) break;
        if (a->error) return a->error;
        if (back > number) { a->index = 0; begin_table(a); }
    }
    if (!a->index) {
        back = MIN(number / MARK, a->marked - 1);
        a->next = a->table[back];
        a->number = back * MARK;
    }
    if (!walk(a, number)) return a->error ? a->error : E_BAD_DATA;
    return avi_time(a);
}

u32 avi_time(const struct avi *a) { return a->shown * (a->us / 1000) + a->shown * (a->us % 1000) / 1000; }

void avi_close(struct avi *a)
{
    if (!a) return;
    file_close(a->file);
    mem_free(a);
}

/* ---------------------------------------------------------------- repairing */

static bool find_parts(struct avi *a)                       /* a film of ours: all parts of the index, beginning with the last one that the header knows */
{
    u32 place = a->safe, n = 0;
    while (place && place < a->size && a->size - place >= sizeof(struct part) && load_part(a, place)) {
        if (!a->parts) n = a->parts = a->part.number + 1;
        if (a->part.number != --n) break;
        a->table[n] = place;
        if (!n) return true;
        place = a->part.before;
    }
    a->parts = 0;
    return false;
}

static void add_parts(struct avi *a)                        /* the last one alone knows the sums of all of them and where it goes on */
{
    u32 n;
    for (n = a->survey ? a->parts - 1 : 0; n < a->parts && !a->error; n++) add_part(a, n);
    if (a->error) return;
    a->sums = a->part.sums;
    for (n = 0; n < a->part.count; n++) count(&a->sums, a->part.list[n]);
    a->next = a->table[a->parts - 1] + sizeof(struct part);
}

static void repair_header(struct avi *a, u32 index)
{
    const struct sums *s = &a->sums;
    if (a->ours && s->sound_bytes) a->us = pace(a, 0);      /* the sound knows how long the film is; the header can come from another moment */
    if (a->us != a->stream_us) {
        write_word(a, a->picture_header + 20, a->us);
        write_word(a, a->picture_header + 24, 1000000);
    }
    write_word(a, a->picture_header + 32, s->pictures);
    write_word(a, a->picture_header + 36, s->largest_picture);
    if (a->sound_id) {
        write_word(a, a->sound_header + 32, s->sound_bytes / a->block);
        write_word(a, a->sound_header + 36, s->largest_sound);
    }
    write_word(a, a->main_header, a->us);
    write_word(a, a->main_header + 12, a->flags | HAS_INDEX);
    write_word(a, a->main_header + 16, s->pictures);
    write_word(a, a->main_header + 28, MAX(s->largest_picture, s->largest_sound));
    write_word(a, 4, a->at - 8);
    make_safe(a);
    write_word(a, a->movi - 4, index - a->movi);            /* the last one: only now the index can be found, so until here a power failure does no harm */
}

/* What lies between two pieces becomes JUNK, so that whoever goes from head to head gets over it. This is necessary, too: the file grows, and a damaged size that was
 * too large for it before could fit then and hide everything that comes behind */
static void cover(struct avi *a, u32 from, u32 to)
{
    if (a->survey || to < from + 8) return;
    write_word(a, from, JUNK);
    write_word(a, from + 4, to - from - 8);
}

static int collect(struct avi *a)                           /* all pieces: their sums for the header and their entries for idx1 */
{
    enum avi_kind k;
    if (a->ours && find_parts(a)) add_parts(a);
    while (!a->error && (k = step(a)) != AVI_END) {
        if (a->hole) cover(a, a->hole, a->data - 8);
        a->hole = 0;
        count(&a->sums, (u32)(k == AVI_SOUND ? SOUND : SMALL_PICTURE) << 30 | MIN(a->left, 0x3FFFFFFF));
        add_entry(a, a->id, a->data - 8, a->left);
    }
    if (a->error) return a->error;
    if (!a->sums.pictures || a->tired) return E_BAD_DATA;
    return a->next < a->promised && a->size - a->next > SEARCH ? E_BAD_DATA : 0;        /* a large damaged place: there may be more behind it */
}

/* Can the film be repaired, and how many bytes will be added? This is settled before the first one is written, so that a film that has to stay as it is really does */
static int survey(struct avi *a)
{
    u64 room;
    int r;
    if (a->streams != (a->sound_id ? 2 : 1)) return E_BAD_DATA;                     /* there is something in it that we do not know, and the new index would not have it */
    a->survey = true;
    if ((r = collect(a)) < 0) return r;
    room = 2 * SECTOR + 16ull * (a->sums.pictures + a->sums.sounds);
    return room > 0x7FFFFFFF || a->size + room > 0xFFFFFFFF ? E_FULL : (int)room;
}

/* Nothing that is there is moved or lost: the index comes behind the end of the file, and what lies between the last whole piece and the index becomes JUNK */
static int rebuild(struct avi *a)
{
    const u8 *h;
    u32 index, end;
    int r;
    a->at = (a->size + SECTOR - 1) & ~(SECTOR - 1);
    a->used = SECTOR - 8;
    memset(a->large, 0, a->used);
    index = a->at + a->used;
    head(a, IDX1, 0);
    if ((r = collect(a)) < 0) return r;
    end = a->next;
    empty(a);
    if (a->list && (h = look(a, a->list + 4, 4)) && word(h) > end - a->list - 8) write_word(a, a->list + 4, end - a->list - 8);
    cover(a, end, index);
    write_word(a, index + 4, 16 * (a->sums.pictures + a->sums.sounds));
    make_safe(a);
    repair_header(a, index);
    return a->error;
}

int avi_repair(const char *path)
{
    struct avi *a;
    int r = open_film(&a, path, FILE_READ), room, c;
    if (r < 0) return r;
    room = a->index ? 0 : survey(a);                        /* 0: it is fine */
    avi_close(a);
    if (room <= 0) return room;
    if ((r = open_film(&a, path, FILE_READ | FILE_WRITE)) < 0) return r;
    if ((r = file_reserve(a->file, room)) >= 0) r = rebuild(a);
    c = file_close(a->file);
    mem_free(a);
    return r < 0 ? r : c;
}
