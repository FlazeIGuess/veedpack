/* VeedPack: the cable to a computer: drive, webcam or only charging */
#include "ui.h"
#include "../services/settings.h"
#include "../services/storage.h"
#include "../services/usb.h"

/* ---------------------------------------------------------------- has somebody connected a computer? */

static struct mutex unit;                                   /* who has it uses the USB unit: a page or the thread that looks for computers */
static volatile bool computer;                              /* one has been connected and nobody has asked for it yet */

static void look(void *none)                                /* a thread, because it takes up to 2 s until it is sure that it is only a charger */
{
    bool was = false;
    (void)none;
    for (;;) {
        bool in = power_charger();
        if (in && !was) {
            sleep_ms(300);                                  /* until the plug sits firmly */
            mutex_lock(&unit);
            computer = power_charger() && usb_computer();
            mutex_unlock(&unit);
        }
        if (!in) computer = false;
        was = in;
        sleep_ms(200);
    }
}

void usb_watch(void) { thread_start("usb", look, 0, PRIO_BACKGROUND, 2048); }

bool usb_new(void)
{
    bool c = computer;
    computer = false;
    return c;
}

/* ---------------------------------------------------------------- drive */

static bool drive_page(bool card)                           /* true = another medium, the computer has to look again */
{
    static const char *const words[][2] = {
        [USB_ALONE] = { "Waiting for the computer.", "" },
        [USB_THERE] = { "Eject it on the computer before", "you pull out the cable." },
        [USB_AT_WORK] = { "The computer reads or writes.", "Do not pull out the cable." },
        [USB_EJECTED] = { "Ejected. You can pull out", "the cable now." },
    };
    for (;;) {
        struct usb_info u;
        char s[48];
        u32 k = key(50);
        u16 *p;
        usb_get_info(&u);
        if (k == (KEY_CLICK | KEY_POWER)) {
            if (u.state == USB_ALONE || u.state == USB_EJECTED) return false;
            if (ask("Disconnect?", "Better eject the drive on", "the computer first.", "Disconnect") == 1) return false;
        }
        if (leave) return false;
        busy();
        if (card_present() != card) return true;
        if (!(p = page(200))) continue;
        head(p, "USB drive", 0, 0);
        box(p, 0, 48, W, 36, WHITE);
        text(p, 14, 50, card ? "Memory card" : "Internal store", LARGE, BLACK);
        text(p, 14, 106, words[u.state][0], MEDIUM, u.state == USB_AT_WORK ? ORANGE : AMBER);
        text(p, 14, 128, words[u.state][1], MEDIUM, u.state == USB_AT_WORK ? ORANGE : AMBER);
        fmt(s, sizeof s, "read %u MB    written %u MB", (u.read_kb + 1023) >> 10, (u.written_kb + 1023) >> 10);
        text(p, 14, 172, s, SMALL, EMBER);
        foot(p, "POWER: back");
        show(p);
    }
}

static void drive(void)
{
    bool card, next = true;
    while (next) {
        const struct disk *d = storage_lend(&card);
        if (!d) { note("No drive", card ? "The memory card does not work." : "There is no memory card.", ""); return; }
        next = usb_drive_start(d, false) >= 0;
        if (!next) note("USB does not work", "Switch the camera off", "and on again.");
        else next = drive_page(card);
        usb_stop();                                         /* everything is written when it returns */
        storage_return();
        if (next) sleep_ms(500);                            /* long enough for the computer to notice it */
    }
}

/* ---------------------------------------------------------------- the choice */

void usb_page(void)
{
    static const struct line l[] = {
        { "USB drive", "Photos and videos for the computer." },
        { "Webcam", "With all effects." },
        { "Only charge", "The camera can be used meanwhile." },
    };
    static u32 place;
    u32 i;
    if (!power_charger()) { note("No cable", "Connect the camera to a", "computer."); return; }
    if (!settings.usb_number) settings.usb_number = now_us() | 1;                    /* nobody knows how long it takes until somebody comes here for the first time */
    usb_number = settings.usb_number;
    settings_save();
    needs_cable = true;
    mutex_lock(&unit);
    computer = false;                                       /* it is this one */
    while ((i = list("USB", l, COUNT(l), &place)) < 2) if (i) webcam(); else drive();
    mutex_unlock(&unit);
    needs_cable = false;
}
