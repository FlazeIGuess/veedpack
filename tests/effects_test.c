/* The effects without kernel and drivers; test_effects.py gives the pictures */
#include "../src/ui/effects.h"

struct order { volatile u32 go; u32 t, level, beat, end; struct settings s; };
#define ORDER ((struct order *)0x7E0000)
#define PICTURE ((u16 *)0x7D0000 - W * H)                   /* fences of 64 KB on both sides are looked at by the test */
#define POOL 0x100000

struct settings settings;
u32 heap_bytes = 0x500000;                                  /* what mem_alloc has in all, the test changes it */
static struct { u32 at, bytes; } block[96];

u32 mem_available(void)
{
    u32 i, n = 0;
    for (i = 0; i < COUNT(block); i++) n += block[i].bytes;
    return heap_bytes - n;
}

void *mem_alloc(u32 bytes)                                  /* first gap that is large enough */
{
    u32 at = POOL, i, slot = COUNT(block);
    bytes = (bytes + 31) & ~31;
    for (i = 0; i < COUNT(block); i++) if (!block[i].bytes) slot = i;
    for (i = 0; i < COUNT(block); i++) if (block[i].bytes && at < block[i].at + block[i].bytes && block[i].at < at + bytes) { at = block[i].at + block[i].bytes; i = -1; }
    if (slot == COUNT(block) || at + bytes > POOL + heap_bytes) return 0;
    block[slot].at = at;
    block[slot].bytes = bytes;
    return (void *)at;
}

void mem_free(void *p)
{
    u32 i;
    if (!p) return;
    for (i = 0; i < COUNT(block); i++) if (block[i].bytes && block[i].at == (u32)p) { block[i].bytes = 0; return; }
    REG(0xE0000000) = (u32)p;                               /* not one of ours: the model stops here */
}

void *memset(void *d, int c, size_t n) { u8 *a = d; while (n--) *a++ = c; return d; }
void *memcpy(void *d, const void *s, size_t n) { u8 *a = d; const u8 *b = s; while (n--) *a++ = *b++; return d; }

__attribute__((noreturn, used)) void run(void)
{
    struct order *o = ORDER;
    for (;;) {
        while (!o->go) REG(0xD000002C) = 0xA005;            /* nothing to do */
        settings = o->s;
        if (o->end) effects_end(); else effects(PICTURE, o->t, o->level, o->beat);
        o->s = settings;
        o->end = mem_available();
        o->go = 0;
    }
}

__attribute__((naked, section(".text.start"))) void start(void) { __asm__("ldr sp, =0x7F0000\n b run\n .ltorg"); }
