/* VeedPack: the places where files are kept: the memory card, which comes and goes, and the internal store in the flash chip */
#ifndef VEEDPACK_STORAGE_H
#define VEEDPACK_STORAGE_H
#include "../files/files.h"

enum card_state { CARD_NONE, CARD_BAD, CARD_READY };        /* BAD: does not answer or has no file system that we know */
enum card_state storage_card(void);                         /* mounts a card that has just been put in, forgets one that has been pulled out; cheap, call it as often as you like */
int storage_format(void);                                   /* makes the card empty and usable */

const struct disk *storage_lend(bool *is_card);             /* for the computer: the card or, without one, the internal store; 0 = there is nothing. Nobody else can use it until it comes back */
void storage_return(void);
extern bool storage_lent;

bool storage_internal(void);                                /* the internal store (D:, almost 4 MB) can be used; makes it when it is needed for the first time */
int storage_internal_format(void);                          /* makes it empty */
extern const struct disk storage_internal_disk;             /* its sectors, for storage_lend */
#endif
