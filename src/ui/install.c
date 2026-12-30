/* VeedPack: installing firmware from the memory card, used by the settings and by the recovery */
#include "ui.h"
#include "../services/image.h"
#include "../services/storage.h"

#define FILES 8

bool with_card(void)
{
    switch (storage_card()) {
    case CARD_READY: return true;
    case CARD_NONE: note("No memory card", "Please put one in", "and try again."); return false;
    default: note("Card not readable", "It needs FAT32 or FAT16. Settings,", "Format card makes it usable."); return false;
    }
}

struct found { char path[80], title[40], hint[40]; struct image_file image; };

static void working(const char *what, u32 done, u32 all)
{
    u16 *p = picture();
    char s[24];
    fmt(s, sizeof s, "%u %%", (done >> 8) * 100 / MAX(all >> 8, 1));
    text(p, 14, 14, what, LARGE, WHITE);
    text(p, 14, 58, "Do not switch the camera off", MEDIUM, AMBER);
    text(p, 14, 80, "and leave the card inside.", MEDIUM, AMBER);
    frame(p, 14, 130, 292, 30, 2, WHITE);
    box(p, 18, 134, (done >> 8) * 284 / MAX(all >> 8, 1), 22, AMBER);
    text_right(p, 306, 170, s, MEDIUM, WHITE);
    show(p);
    wake();                                                 /* this takes minutes, and nobody touches a key: whoever comes back has to see the result and not a dark screen */
}

static bool is_image_name(const char *s)
{
    u32 n = strlen(s);
    return n > 4 && s[n - 4] == '.' && (s[n - 3] | 32) == 'b' && (s[n - 2] | 32) == 'i' && (s[n - 1] | 32) == 'n';
}

static void describe(struct found *o, const char *name)
{
    const struct image_file *i = &o->image;
    fmt(o->title, sizeof o->title, "%s", name);
    if (i->kind == IMAGE_VEEDPACK) {
        fmt(o->title, sizeof o->title, "VeedPack %s", i->head.version);
        fmt(o->hint, sizeof o->hint, "Update, keeps photos and settings.");
    } else if (i->kind == IMAGE_COPY) fmt(o->hint, sizeof o->hint, "Copy of a chip with VeedPack.");
    else if (i->bytes == FLASH_SIZE) fmt(o->hint, sizeof o->hint, "Another firmware, the whole chip.");
    else fmt(o->hint, sizeof o->hint, "Another firmware, %u.%u MB.", i->bytes >> 20, (i->bytes & 0xFFFFF) * 10 >> 20);
}

static u32 search(struct found *out, u32 which)             /* firmware files in the main folder of the card */
{
    struct folder *d;
    struct entry *e = mem_alloc(sizeof *e);
    struct file *f;
    u32 n = 0;
    if (!e || folder_open(&d, "C:/") < 0) { mem_free(e); return 0; }
    while (n < FILES && folder_next(d, e) > 0) {
        struct found *o = out + n;
        if (e->folder || strlen(e->name) > 70 || !is_image_name(e->name)) continue;
        fmt(o->path, sizeof o->path, "C:/%s", e->name);
        if (file_open(&f, o->path, FILE_READ) < 0) continue;
        if (image_look(f, &o->image) == 0 && which & (o->image.kind == IMAGE_FOREIGN ? OTHER_FILES : VEEDPACK_FILES)) { describe(o, e->name); n++; }
        file_close(f);
    }
    folder_close(d);
    mem_free(e);
    return n;
}

/* ---------------------------------------------------------------- a copy of the chip */

static bool saved;                                          /* since the start: there is a way back */

static bool save(void)
{
    char path[40], s[40];
    bool foreign = chip_look() == CHIP_FOREIGN, there = false;
    const char *name = foreign ? "original-firmware" : "chip-backup";
    struct drive_info card;
    struct entry *e = mem_alloc(sizeof *e);
    u32 n = 1;
    int r = e ? 0 : E_NO_MEMORY;
    fmt(path, sizeof path, "C:/%s.bin", name);              /* never in the place of another copy: it could be the only one of the original */
    while (r >= 0 && (r = file_info(path, e)) == 0) {
        if (foreign && e->size == FLASH_SIZE && chip_compare(path, working) == 0) { there = true; break; }                /* once is enough */
        fmt(path, sizeof path, "C:/%s-%u.bin", name, ++n);
    }
    mem_free(e);
    if (r == E_NOT_THERE) r = drive_get_info(DRIVE_CARD, &card);
    if (r >= 0 && !there && card.free_kb < FLASH_SIZE >> 10) r = E_FULL;
    if (r >= 0 && !there) r = chip_save(path, working);
    if (r >= 0) r = drive_sync(DRIVE_CARD);
    fmt(s, sizeof s, r < 0 ? "Error %d. Try another card." : "%s", r < 0 ? (u32)r : (u32)(path + 3));
    if (r == E_FULL) note("The card is full", "The copy needs 8 MB.", "");
    else if (r < 0) note("It did not work", s, "There is no copy now.");
    else note("Saved", s, "Compared with the chip: the same.");
    saved |= r >= 0;
    return r >= 0;
}

void backup_page(void)
{
    if (ask("Save the chip?", "Writes a copy of the whole chip", "to the card (8 MB).", "Save") == 1) save();
}

/* The old firmware belongs to its maker, so nobody else may hand it out. Who has no copy of his own can never go back: nothing is installed before there is one. */
static bool way_back(void)
{
    if (saved || chip_look() != CHIP_FOREIGN) return true;
    return ask("Save the old one first", "This copy (8 MB) is the only way", "back. Nothing is installed without it.", "Save") == 1 && save();
}

/* ---------------------------------------------------------------- installing */

/* The original firmware installs a file with this name at every start and asks nobody, so it must not find ours again */
static void hide_update(void)
{
    struct entry *e = mem_alloc(sizeof *e);
    if (e && file_info("C:/xno_upgrade.bin", e) == 0) {
        file_remove("C:/xno_upgrade_used.bin");
        file_rename("C:/xno_upgrade.bin", "C:/xno_upgrade_used.bin");
        drive_sync(DRIVE_CARD);
    }
    mem_free(e);
}

/* The next firmware finds the camera as if we had never been there: the chip is exactly the file, and the clock is one that nobody has set yet */
static void leave_nothing(void)
{
    hide_update();
    rtc_forget();
    memset(SURVIVOR, 0, 4096);
}

static int install(struct found *a)
{
    static const char *const question[] = { 0, "Install VeedPack?", "Replace everything?", "Replace everything?" };
    bool first = chip_look() != CHIP_VEEDPACK, own = a->image.kind == IMAGE_VEEDPACK, all = first || !own;
    struct file *f;
    int r;
    if (!way_back()) return 1;
    if (ask(question[a->image.kind], a->title, all ? "Everything in the camera is erased." : "The version before stays as a reserve.", all && !first ? "Replace" : "Install") != 1) return 1;
    if (power_charger() == 0 && battery_level() < 2) { note("Battery too low", "Connect the camera to a", "charger and try again."); return 1; }
    if ((r = file_open(&f, a->path, FILE_READ)) < 0) return r;
    if (all && drive_ready(DRIVE_STORE)) drive_unmount(DRIVE_STORE, false);         /* nobody may write there from now on */
    r = own ? image_install(f, &a->image, working) : image_replace_all(f, &a->image, working);
    file_close(f);
    if (r >= 0 && a->image.kind == IMAGE_FOREIGN) leave_nothing();
    if (r >= 0) SURVIVOR->starts = 0;
    return r;
}

static void failed(int r)
{
    char s[40];
    bool works = chip_look() == CHIP_VEEDPACK;
    if (r == E_BAD_DATA) fmt(s, sizeof s, "The file is damaged."); else fmt(s, sizeof s, "Error %d. Try another card.", r);
    note("It did not work", s, works ? "The camera still starts." : "Do not switch off, try again.");
}

void install_page(u32 which)                                /* restarts the camera after an installation */
{
    struct found *a = mem_alloc(FILES * sizeof *a);
    struct line l[FILES];
    u32 n = a ? search(a, which) : 0, i, place = 0;
    for (i = 0; i < n; i++) l[i] = (struct line){ a[i].title, a[i].hint };
    if (!n && which == OTHER_FILES) note("No copy found", "original-firmware.bin has to be in", "the main folder of the memory card.");
    else if (!n) note("No firmware found", "Copy the .bin file into the", "main folder of the memory card.");
    while (n && (i = list(which == OTHER_FILES ? "Back to" : "Install", l, n, &place)) < n) {
        int r = install(a + i);
        if (r == 1) continue;
        if (r < 0) { failed(r); continue; }
        note("Done", a[i].image.kind == IMAGE_FOREIGN ? "The chip is exactly this file now." : "The camera starts again now.", a[i].image.kind == IMAGE_FOREIGN ? "Switch the camera on again." : "");
        lcd_wait();
        light_set(false);
        system_restart();
    }
    mem_free(a);
}
