/* Test of services/image.c, driven by tests/test_image.py */
#include "host.h"

static u32 last_done;
static void shown(const char *what, u32 done, u32 all) { (void)what; if (done > all) last_done = 0xFFFFFFFF; else if (last_done != 0xFFFFFFFF) last_done = done; }

__attribute__((used)) void run(void)
{
    struct image_head h;
    struct image_file i;
    int r = -100, look = 0;
    u32 job = HOST(24), slot = 0;
    if (job != 4) look = image_look(&file, &i);
    if (job == 1 && !look) r = image_install(&file, &i, shown);
    if (job == 2 && !look) r = image_replace_all(&file, &i, shown);
    if (job == 3) r = chip_save("C:/chip.bin", shown);
    if (job == 5) r = chip_compare("C:/chip.bin", shown);
    if (job == 4) { slot = slot_newest(&h); r = slot ? (int)h.number : 0; }
    HOST(32) = (u32)r; HOST(36) = (u32)look; HOST(40) = job == 4 ? slot : i.kind; HOST(44) = used | places << 8; HOST(48) = last_done; HOST(52) = chip_look();
    HOST(12) = DONE;
    for (;;) ;
}
__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0x1F0000\n b run\n .ltorg"); }
