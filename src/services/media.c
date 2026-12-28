/* VeedPack: the photos and films on the card and in the internal store
 *
 * Folders and names follow the rule of all cameras (DCF): DCIM/100VEED/VEED0001.JPG. Photos and films share one row of numbers. */
#include "media.h"

#define PER_FOLDER 999

static u32 digits(const char *s, u32 n)                     /* 0 = these are no digits, or 0 */
{
    u32 v = 0;
    for (; n; n--, s++) { if (*s < '0' || *s > '9') return 0; v = v * 10 + *s - '0'; }
    return v;
}

static char upper(char c) { return c >= 'a' && c <= 'z' ? c - 32 : c; }

static bool ends(const char *s, const char *with)
{
    u32 n = strlen(s), m = strlen(with), i;
    if (n <= m) return false;
    for (i = 0; i < m; i++) if (upper(s[n - m + i]) != with[i]) return false;
    return true;
}

/* ---------------------------------------------------------------- a new name */

static int highest(const char *path, bool folders, u32 *number, u32 *files)
{
    struct entry *e = mem_alloc(sizeof *e);
    struct folder *f;
    int r = e ? folder_open(&f, path) : E_NO_MEMORY;
    *number = *files = 0;
    if (r >= 0) {
        while ((r = folder_next(f, e)) > 0) {
            u32 v = 0;
            if (folders && e->folder && strlen(e->name) == 8 && ends(e->name, "VEED")) v = digits(e->name, 3);
            if (!folders && !e->folder) { ++*files; if (strlen(e->name) == 12 && !memcmp(e->name, "VEED", 4)) v = digits(e->name + 4, 4); }
            *number = MAX(*number, v);
        }
        folder_close(f);
    }
    mem_free(e);
    return r;
}

int media_new(char *path, enum media_kind kind)
{
    char drive = storage_card() == CARD_READY ? 'C' : kind == MEDIA_PHOTO && storage_internal() ? 'D' : 0, folder[24];
    u32 n, file, files;
    int r;
    if (!drive) return E_NOT_THERE;
    fmt(folder, sizeof folder, "%c:/DCIM", drive);
    if ((r = folder_make(folder)) < 0 || (r = highest(folder, true, &n, &files)) < 0) return r;
    n = MAX(n, 100);
    fmt(folder, sizeof folder, "%c:/DCIM/%03uVEED", drive, n);
    if ((r = folder_make(folder)) < 0 || (r = highest(folder, false, &file, &files)) < 0) return r;
    if (files >= PER_FOLDER || file >= 9999) {
        if (n == 999) return E_FULL;
        fmt(folder, sizeof folder, "%c:/DCIM/%03uVEED", drive, n + 1);
        if ((r = folder_make(folder)) < 0) return r;
        file %= 9999;
    }
    fmt(path, MEDIA_PATH, "%s/VEED%04u.%s", folder, file + 1, kind == MEDIA_PHOTO ? "JPG" : "AVI");
    return 0;
}

/* ---------------------------------------------------------------- the list */

static u32 kind_of(const char *name) { return ends(name, ".JPG") || ends(name, ".JPEG") ? MEDIA_PHOTO : ends(name, ".AVI") ? MEDIA_FILM : 0; }

static int add(struct media_list *l, const char *folder, const struct entry *e, u32 kind)
{
    struct media *m;
    if (l->count == l->room) {
        u32 room = l->room ? l->room * 2 : 64;
        struct media **p = mem_alloc(room * sizeof *p);
        if (!p) return E_NO_MEMORY;
        memcpy(p, l->item, l->count * sizeof *p);
        mem_free(l->item);
        l->item = p;
        l->room = room;
    }
    if (!(m = mem_alloc(sizeof *m + strlen(folder) + strlen(e->name) + 2))) return E_NO_MEMORY;
    *m = (struct media){ .bytes = e->size, .kind = kind, .locked = e->read_only, .taken = e->changed };
    fmt(m->path, MEDIA_PATH, "%s/%s", folder, e->name);
    l->item[l->count++] = m;
    return 0;
}

static int search(struct media_list *l, const char *path, u32 kinds, bool inside)           /* inside: also in the folders of this one */
{
    struct entry *e = mem_alloc(sizeof *e);
    struct folder *f;
    int r = e ? folder_open(&f, path) : E_NO_MEMORY;
    if (r >= 0) {
        while ((r = folder_next(f, e)) > 0) {
            u32 kind = kind_of(e->name);
            if (e->name[0] == '.' || strlen(path) + strlen(e->name) + 2 > MEDIA_PATH) continue;
            if (e->folder && inside) {
                char s[MEDIA_PATH];
                fmt(s, sizeof s, "%s/%s", path, e->name);
                r = search(l, s, kinds, false);
            } else if (!e->folder && kind & kinds) r = add(l, path, e, kind);
            if (r < 0) break;
        }
        folder_close(f);
    }
    mem_free(e);
    return r;
}

static bool later(const char *a, const char *b)
{
    while (*a && upper(*a) == upper(*b)) { a++; b++; }
    return upper(*a) > upper(*b);
}

static void sort(struct media_list *l)
{
    u32 gap, i, k;
    for (gap = l->count / 2; gap; gap /= 2)
        for (i = gap; i < l->count; i++) {
            struct media *m = l->item[i];
            for (k = i; k >= gap && later(l->item[k - gap]->path, m->path); k -= gap) l->item[k] = l->item[k - gap];
            l->item[k] = m;
        }
}

int media_find(struct media_list *l, u32 kinds)
{
    int r = 0;
    media_forget(l);
    if (storage_card() == CARD_READY) {
        r = search(l, "C:", kinds, false);                  /* photos that somebody has just copied there */
        if (r >= 0) r = search(l, "C:/DCIM", kinds, true);
    }
    if ((r >= 0 || r == E_NOT_THERE) && storage_internal()) r = search(l, "D:/DCIM", kinds, true);
    sort(l);
    return r < 0 && r != E_NOT_THERE ? r : (int)l->count;
}

void media_drop(struct media_list *l, u32 i)
{
    mem_free(l->item[i]);
    memmove(l->item + i, l->item + i + 1, (--l->count - i) * sizeof *l->item);
}

void media_forget(struct media_list *l)
{
    u32 i;
    for (i = 0; i < l->count; i++) mem_free(l->item[i]);
    mem_free(l->item);
    memset(l, 0, sizeof *l);
}
