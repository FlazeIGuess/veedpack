/* Test of services/settings.c, driven by tests/test_settings.py */
#include "host.h"
#include "../src/services/settings.h"

/* HOST(24): number of changes; HOST(28): value of the first one. Every change is one save; the answer is what a new start finds afterwards. */
__attribute__((used)) void test(void)
{
    u32 n = HOST(24), v = HOST(28), i, bad = 0;
    settings_load();
    HOST(32) = settings.effect | settings.strength << 8 | settings.volume << 16;
    for (i = 0; i < n; i++, v++) { settings.effect = v; settings.strength = v >> 8; if (settings_save() < 0) bad++; if (settings_save() < 0) bad++; }
    settings_load();
    HOST(36) = settings.effect | settings.strength << 8; HOST(40) = bad;
    HOST(12) = DONE;
    for (;;) ;
}
__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0x1F0000\n b test\n .ltorg"); }
