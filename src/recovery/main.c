/* VeedPack recovery: the first program of ours that runs, in the first 128 KB of the flash chip. It is replaced only when it has to be.
 *
 * It starts the newest undamaged system. It stays and shows its menu if SHUTTER is held while the camera is switched on, or if there is no
 * undamaged system. If the system has not managed to run for ten seconds three times in a row, it takes the version before; after six times it
 * shows the menu. If the recovery itself crashes again and again, it lets a PC in. If only a charger has been plugged in, the camera stays off.
 *
 * It can also be started over USB with tools/rescue.py while the original firmware is still in the chip. Then it writes nothing on its own: it offers to save
 * the original, and to install VeedPack. */
#include "../ui/ui.h"
#include "../services/image.h"
#include "../services/settings.h"

#define TRIES 3                                             /* of a system */
#define OWN_TRIES 5                                         /* of the recovery */

struct settings settings;                                   /* nobody loads them here: 0 = the screen stays on, the camera, too */

_Noreturn void start_program(const void *program, u32 bytes);                       /* jump.S: copies it to address 0 and starts it */

/* The very first thing, before anything that could go wrong. The number of tries is kept in a spare register of the always-on part, which survives every restart. */
enum { COUNTER = 0xA8, MARK = 0x50 };                       /* MARK + number, anything else = 0 */

static void count_try(void)
{
    int n = always_on_read(COUNTER);
    n = n >= 0 && (n & 0xF0) == MARK ? (n & 15) + 1 : 1;
    always_on_write(COUNTER, n > OWN_TRIES ? 0 : MARK + n);
    if (n > OWN_TRIES) rescue_mode();
}

static void got_through(void) { always_on_write(COUNTER, 0); }

static void *load(u32 slot, struct image_head *h)           /* 0 = damaged */
{
    void *p;
    if (slot_head(slot, h) < 0 || !(p = mem_alloc(h->bytes))) return 0;
    if (flash_read(slot + IMAGE_AT, p, h->bytes) >= 0 && crc32(0, p, h->bytes) == h->crc) return p;
    mem_free(p);
    return 0;
}

static void start_system(bool other)                        /* returns only if there is none; other: not the newest one */
{
    struct image_head a, b;
    u32 first = SLOT_A, i;
    bool have_a = slot_head(SLOT_A, &a) == 0, have_b = slot_head(SLOT_B, &b) == 0;
    if (have_b && (!have_a || (s32)(b.number - a.number) > 0)) first = SLOT_B;
    if (other && have_a && have_b) first = first == SLOT_A ? SLOT_B : SLOT_A;
    for (i = 0; i < 2; i++) {
        void *p = load(first, &a);
        if (p) { log_line("starting %s from %x", a.version, first); SURVIVOR->slot = first; lcd_wait(); got_through(); start_program(p, a.bytes); }
        first = first == SLOT_A ? SLOT_B : SLOT_A;
    }
}

static void usb_help(void)                                  /* the boot ROM listens on USB, tools/rescue.py talks to it */
{
    if (ask("Help from a PC?", "Connect the USB cable and start", "tools/rescue.py on the PC.", "Go on") != 1) return;
    note("Waiting for the PC", "The screen goes dark after OK.", "Hold POWER to switch off.");
    lcd_wait();
    light_set(false);
    rescue_mode();
}

static void menu(const char *why)
{
    static const struct line l[] = {
        { "Start VeedPack", 0 },
        { "Install from card", "Update, or another firmware." },
        { "Save the chip", "A copy of everything on the card." },
        { "Help from a PC", "Over USB, if nothing else works." },
        { "Switch off", 0 },
    };
    bool foreign = chip_look() == CHIP_FOREIGN;
    u32 place = foreign ? 2 : why ? 1 : 0;
    lcd_init();
    show(picture());
    wake();                                                 /* light: after a crash nobody has pressed a key */
    got_through();                                          /* screen, keys and memory work */
    if (foreign) note("Recovery", "Another firmware is in the chip.", "Save it first, then install.");
    else if (why) note("Recovery", why, "Install a new version.");
    for (;;) {
        u32 i = list("VeedPack recovery", l, COUNT(l), &place);
        if (leave == LEAVE_OFF || i == 4) { light_set(false); power_off(); }
        leave = STAY;                                       /* there is no camera and no home screen here */
        if (i == 0) { start_system(false); note("No VeedPack found", "Install it from a", "memory card."); }
        if (i == 1 && with_card()) install_page(VEEDPACK_FILES | OTHER_FILES);
        if (i == 2 && with_card()) backup_page();
        if (i == 3) usb_help();
    }
}

void main_thread(void *none)
{
    bool wanted;
    u32 n;
    (void)none;
    count_try();
    power_init();
    if (power_start_cause() == START_CHARGER) { got_through(); power_off(); }
    input_init();
    flash_init();
    sleep_ms(60);                                           /* the keys have been looked at a few times */
    wanted = keys_down() & KEY_SHUTTER;                     /* POWER may still be held, too */
    n = ++SURVIVOR->starts;                                 /* the system sets it to 0 when it has been running for a while */
    if (!wanted && n <= 2 * TRIES) start_system(n > TRIES);
    SURVIVOR->starts = 0;
    menu(wanted ? 0 : n > 2 * TRIES ? "The system crashes at every start." : "There is no undamaged system.");
}
