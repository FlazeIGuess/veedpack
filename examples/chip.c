/* VeedPack example: what is on the flash chip. It only reads; no example ever writes to this chip.
 *
 *     python examples/run.py chip                       an empty chip, the program is in the RAM
 *     python examples/run.py chip --chip                the boot ROM has loaded the program from the chip          docs/programming/drivers.md */
#include "../src/drivers/drv.h"

enum { BYTES = 0x40000 };

struct header { u32 magic, source, target, start, bytes, check; };                  /* the start of what the boot ROM reads, docs/hardware/flash.md */

void main_thread(void *none)
{
    u8 *p = mem_alloc(BYTES);
    struct header *h = (void *)p;
    u32 t, ms;
    int r = flash_init();
    (void)none;
    power_init();
    log_line("flash_init: %d%s", r, r ? ", this chip is unknown: it can be read, but not written" : "");
    t = now_ms();
    r = flash_read(0, p, BYTES);
    ms = now_ms() - t;
    log_line("flash_read: %d, %u KB in %u ms", r, BYTES >> 10, ms);
    if (h->magic == 0x49495053 && h->check == (h->source ^ h->magic)) log_line("the boot ROM loads %u bytes from %x to %x and starts them at %x", h->bytes & 0x7FFFFFFF, h->source, h->target, h->start);
    else log_line("no header: with this chip the boot ROM would wait for a PC");
    log_line("CRC-32 of the first %u KB: %08x", BYTES >> 10, crc32(0, p, BYTES));
    mem_free(p);
    system_restart();
}
