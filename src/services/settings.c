/* VeedPack: settings in the flash chip
 *
 * 16 blocks of 16 pages. Every change is written into the next free page with a higher number, so a block is erased only after 16 changes
 * and the values from before stay until the new ones are complete. */
#include "settings.h"
#include "image.h"

#define PAGE 256
#define PAGES (0x10000 / PAGE)
#define PER_BLOCK (FLASH_BLOCK / PAGE)
#define MAGIC 0x45535056                                    /* "VPSE" */

struct record { u32 magic, number, bytes, crc; u8 data[PAGE - 16]; };
_Static_assert(sizeof(struct settings) <= PAGE - 16, "the settings do not fit into a page any more");

static const struct settings defaults = { .volume = 7, .dark_after = 1, .off_after = 5, .mains = 50, .video_sound = 1, .strength = 1, .alarm_hour = 7, .key_sound = 1, .series = 1 };
struct settings settings;
static struct settings stored;
static u32 number, place;                                   /* of the newest record */
static bool found;

void settings_reset(void) { settings = defaults; }

static bool good(const struct record *r)
{
    return r->magic == MAGIC && r->bytes <= sizeof r->data && r->crc == crc32(r->number, r->data, r->bytes);
}

void settings_load(void)
{
    struct record r;
    u32 i;
    found = false;
    settings = defaults;
    for (i = 0; i < PAGES; i++) {
        if (flash_read(SETTINGS_AT + i * PAGE, &r, sizeof r) < 0 || !good(&r)) continue;
        if (found && (s32)(r.number - number) < 0) continue;
        found = true;
        number = r.number;
        place = i;
        settings = defaults;                                /* a shorter record comes from an older version */
        memcpy(&settings, r.data, MIN(r.bytes, sizeof settings));
    }
    stored = settings;
}

static bool blank(const struct record *r)
{
    const u32 *p = (const u32 *)r;
    u32 i;
    for (i = 0; i < sizeof *r / 4; i++) if (p[i] != 0xFFFFFFFF) return false;
    return true;
}

int settings_save(void)
{
    struct record r, back;
    u32 tries;
    if (found && !memcmp(&settings, &stored, sizeof settings)) return 0;
    if (chip_look() != CHIP_VEEDPACK) return E_NOT_THERE;   /* there are other things at this place */
    memset(&r, 0xFF, sizeof r);
    r.magic = MAGIC;
    r.number = number + 1;
    r.bytes = sizeof settings;
    memcpy(r.data, &settings, sizeof settings);
    r.crc = crc32(r.number, r.data, r.bytes);
    for (tries = 0; tries < 2 * PER_BLOCK; tries++) {       /* a page that is not empty or does not keep the values is left out */
        u32 at;
        place = found || tries ? (place + 1) % PAGES : 0;
        at = SETTINGS_AT + place * PAGE;
        if (place % PER_BLOCK == 0 && flash_erase(at, FLASH_BLOCK) < 0) continue;
        if (flash_read(at, &back, sizeof back) < 0 || !blank(&back)) continue;
        if (flash_write(at, &r, sizeof r) < 0 || flash_read(at, &back, sizeof back) < 0 || memcmp(&r, &back, sizeof r)) continue;
        found = true;
        number = r.number;
        stored = settings;
        return 0;
    }
    return E_HARDWARE;
}
