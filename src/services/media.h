/* VeedPack: the photos and films on the card and in the internal store */
#ifndef VEEDPACK_MEDIA_H
#define VEEDPACK_MEDIA_H
#include "storage.h"

enum media_kind { MEDIA_PHOTO = 1, MEDIA_FILM = 2 };
#define MEDIA_PATH 160                                      /* bytes for a path; files with longer names are not shown */

struct media { u32 bytes; u8 kind; bool locked; struct date taken; char path[]; };  /* taken: when the file was written */
struct media_list { struct media **item; u32 count, room; };

int media_new(char *path, enum media_kind kind);            /* the next free name, on the card or, only photos, in the internal store. E_NOT_THERE = no place */
int media_find(struct media_list *l, u32 kinds);            /* everything in the folders of DCIM and in the main folder; sorted by name, the newest ones at the end. The number of them, or an error */
void media_drop(struct media_list *l, u32 i);               /* only from the list, not from the card */
void media_forget(struct media_list *l);                    /* gives the memory back; also for a list that is still empty: all 0 */
#endif
