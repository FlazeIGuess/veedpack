/* VeedPack: the memory card comes and goes */
#include "storage.h"

static struct disk card = { 0, card_read, card_write, card_flush };
static struct mutex lock;                                   /* several threads ask */
static enum card_state state;
static bool known;                                          /* the card in the slot has been looked at already */
bool storage_lent;                                          /* the computer has it, or the internal store */

static void forget(void)
{
    if (drive_ready(DRIVE_CARD)) drive_unmount(DRIVE_CARD, true);
    known = false;
    state = CARD_NONE;
}

static enum card_state look(void)
{
    if (storage_lent) return CARD_NONE;
    if (!card_present()) { forget(); return state; }
    if (known) return state;
    known = true;
    state = CARD_BAD;
    if (card_start() < 0) return state;
    card.sectors = card_sectors();
    if (drive_mount(DRIVE_CARD, &card) >= 0) state = CARD_READY;
    return state;
}

enum card_state storage_card(void)
{
    enum card_state s;
    mutex_lock(&lock);
    s = look();
    mutex_unlock(&lock);
    return s;
}

int storage_format(void)
{
    int r;
    mutex_lock(&lock);
    look();
    if (drive_ready(DRIVE_CARD)) drive_unmount(DRIVE_CARD, false);
    if ((r = card_start()) >= 0) {
        card.sectors = card_sectors();
        r = drive_format(DRIVE_CARD, &card, "VEEDPACK");
    }
    known = false;                                          /* mount it again, also if nothing has come of it */
    look();
    mutex_unlock(&lock);
    return r < 0 ? r : state == CARD_READY ? 0 : E_HARDWARE;
}

const struct disk *storage_lend(bool *is_card)
{
    const struct disk *d = 0;
    mutex_lock(&lock);
    look();
    *is_card = card_present();
    if (drive_ready(DRIVE_CARD)) drive_unmount(DRIVE_CARD, false);
    if (*is_card && card_sectors()) { card.sectors = card_sectors(); d = &card; }                   /* also one without a file system: the computer can format it */
    else if (!*is_card && storage_internal()) { drive_unmount(DRIVE_STORE, false); d = &storage_internal_disk; }
    known = false;
    state = CARD_NONE;
    storage_lent = d != 0;
    mutex_unlock(&lock);
    return d;
}

void storage_return(void) { storage_lent = false; }         /* storage_card and storage_internal mount it again when somebody asks */
