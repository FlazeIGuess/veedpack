/* Stand-ins for tests of the services: flash chip and card are played by Python (class Host in test_image.py) through a block of registers
 * that only exists in the model */
#include "../src/services/image.h"

#define HOST(o) REG(0xC0290000 + (o))
enum { READ = 1, ERASE, WRITE, FILE_GET, FILE_PUT, DONE, FILE_AWAY };

static int host(u32 what, u32 a, u32 b, u32 c) { HOST(0) = a; HOST(4) = b; HOST(8) = c; HOST(12) = what; return (int)HOST(16); }

int flash_read(u32 at, void *to, u32 n) { return host(READ, at, (u32)to, n); }
int flash_erase(u32 at, u32 n) { return host(ERASE, at, n, 0); }
int flash_write(u32 at, const void *from, u32 n) { return host(WRITE, at, (u32)from, n); }

struct file { u32 at; };
static struct file file;
u32 file_size(const struct file *f) { (void)f; return HOST(20); }
int file_seek(struct file *f, u32 at) { f->at = at; return 0; }
int file_read(struct file *f, void *to, u32 n) { int r = host(FILE_GET, f->at, (u32)to, n); if (r > 0) f->at += r; return r; }
int file_write(struct file *f, const void *from, u32 n) { int r = host(FILE_PUT, f->at, (u32)from, n); if (r > 0) f->at += r; return r; }
int file_open(struct file **out, const char *path, u32 mode) { (void)path; (void)mode; file.at = 0; *out = &file; return 0; }
int file_reserve(struct file *f, u32 n) { (void)f; (void)n; return 0; }
int file_close(struct file *f) { (void)f; return 0; }
int file_remove(const char *path) { (void)path; return host(FILE_AWAY, 0, 0, 0); }

/* seven blocks of the same size are enough here; a block that is not given back shows at the end */
static u32 used, places;
#define ROOM 0x20000
void *mem_alloc(u32 n) { u32 i; for (i = 0; i < 7 && n <= ROOM; i++) if (!(used >> i & 1)) { used |= 1u << i; if (i >= places) places = i + 1; return (void *)(0x200000 + i * ROOM); } return 0; }
void mem_free(void *p) { if (p) used &= ~(1u << ((u32)p - 0x200000) / ROOM); }

void *memset(void *d, int c, size_t n) { u8 *a = d; while (n--) *a++ = c; return d; }
void *memcpy(void *d, const void *s, size_t n) { u8 *a = d; const u8 *b = s; while (n--) *a++ = *b++; return d; }
int memcmp(const void *a, const void *b, size_t n) { const u8 *x = a, *y = b; if (!(((u32)a | (u32)b) & 3)) for (; n > 3 && *(const u32 *)x == *(const u32 *)y; n -= 4) x += 4, y += 4; for (; n; n--, x++, y++) if (*x != *y) return *x - *y; return 0; }
u32 crc32(u32 crc, const void *data, u32 n)
{
    static u32 table[256];
    const u8 *p = data;
    u32 i, k;
    if (!table[1]) for (i = 0; i < 256; i++) { u32 c = i; for (k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ c >> 1 : c >> 1; table[i] = c; }
    for (crc = ~crc; n--; ) crc = table[(crc ^ *p++) & 255] ^ crc >> 8;
    return ~crc;
}
