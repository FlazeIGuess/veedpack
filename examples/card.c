/* VeedPack example: the memory card without a file system. How large is it, what is in its first sector, how fast is it? Only reads.
 *
 *     python examples/run.py card -c                                                   docs/programming/drivers.md */
#include "../src/drivers/drv.h"

enum { PIECE = 128 };                                       /* sectors for each card_read. One large piece is much faster than many small ones */

static u32 word(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }

static void look_at_card(void)
{
    u32 start = now_ms(), i;
    u8 *p;
    int r = card_start();                                   /* 0.2 s; again after every change of cards */
    if (r < 0) { log_line("card_start: error %d", r); return; }
    log_line("the card is ready after %u ms: %u sectors = %u MB", now_ms() - start, card_sectors(), card_sectors() / 2048);

    p = mem_alloc(PIECE * 512);                             /* a multiple of 32 like everything from mem_alloc: nothing has to be copied */
    if (!p) panic("no memory");
    r = card_read(0, p, 1);
    if (r < 0) log_line("card_read: error %d", r);
    else if (p[510] != 0x55 || p[511] != 0xAA) log_line("the first sector belongs to no computer");
    else for (i = 446; i < 510; i += 16) if (p[i + 4]) log_line("partition: kind %02x, from sector %u on, %u MB", p[i + 4], word(p + i + 8), word(p + i + 12) / 2048);

    start = now_ms();
    for (i = 0; i < 2048 && r >= 0; i += PIECE) r = card_read(i, p, PIECE);
    if (r < 0) log_line("card_read: error %d", r);
    else log_line("1 MB read in %u ms", now_ms() - start);
    mem_free(p);
}

void main_thread(void *none)
{
    (void)none;
    power_init();
    if (card_present()) look_at_card();
    else log_line("there is no card in the slot");
    system_restart();
}
