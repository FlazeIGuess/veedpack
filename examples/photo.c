/* VeedPack example: takes a photo with SHUTTER, writes it to the card as C:/PHOTO.JPG and shows the file.
 *
 *     python examples/run.py photo -s 6 -c -o photos -k 2000:SHUTTER 4500:POWER -p 4000:photo.png              docs/programming/drivers.md */
#include "../src/ui/gfx.h"
#include "../src/files/files.h"

enum { WIDTH = 960, HEIGHT = CAMERA_LINES, RAW = WIDTH * HEIGHT * 3 / 2, ROOM = 0x80000 };                    /* bytes of the picture as it comes from the camera, and for the JPEG file */

static struct disk card = { 0, card_read, card_write, card_flush };

static int write_file(const char *path, const void *data, u32 bytes)
{
    struct file *f;
    int r = file_open(&f, path, FILE_WRITE | FILE_CREATE | FILE_EMPTY), closed;
    if (r < 0) return r;
    r = file_write(f, data, bytes);
    closed = file_close(f);
    return r < 0 ? r : closed;
}

/* The large picture goes around the screen: camera -> raw -> JPEG unit -> jpeg -> card */
static int take(u8 *raw, u8 *jpeg, u16 *screen)
{
    struct jpeg_order order = { .picture = raw, .w = WIDTH, .h = HEIGHT, .quality = 85, .to = jpeg, .room = ROOM };
    struct jpeg_source file = { .data = jpeg };
    struct jpeg_view view = { .to = screen, .line = W, .w = W, .h = H, .zoom = 100, .x = 500, .y = 500 };       /* everything, the middle of the picture in the middle */
    u32 start = now_ms();
    int bytes, r = camera_large(raw);                       /* an order: one of the next pictures goes there */
    if (r < 0) return r;
    if (!camera_large_ready(1000)) return E_TIMEOUT;
    log_line("the picture is there after %u ms", now_ms() - start);
    start = now_ms();
    bytes = jpeg_encode(&order);
    if (bytes < 0) return bytes;
    log_line("%u x %u packed into %d bytes in %u ms", WIDTH, HEIGHT, bytes, now_ms() - start);
    r = write_file("C:/PHOTO.JPG", jpeg, bytes);
    if (r < 0) return r;
    log_line("C:/PHOTO.JPG is written");
    file.bytes = bytes;
    return jpeg_draw(&file, &view);                         /* unpacks and scales it into a picture for the screen */
}

void main_thread(void *none)
{
    u8 *raw = mem_alloc(RAW), *jpeg = mem_alloc(ROOM);
    u16 *still = mem_alloc(W * H * 2), *p;
    u32 k;
    int r;
    bool lit = false;
    (void)none;
    if (!raw || !jpeg || !still) panic("no memory");
    power_init();
    rtc_init();
    input_init();
    lcd_init();
    r = card_start();
    if (r >= 0) { card.sectors = card_sectors(); r = drive_mount(DRIVE_CARD, &card); }
    if (r < 0) log_line("no usable card: error %d", r);
    r = camera_start(WIDTH);
    if (r < 0) panic("the image sensor does not answer (%d)", r);
    for (;;) {
        if (!(p = camera_picture(1000))) continue;
        lcd_show(p);
        if (!lit) { lcd_wait(); light_set(lit = true); }
        if (!queue_get(&key_queue, &k, 0)) continue;
        if (k == (KEY_PRESS | KEY_POWER)) break;
        if (k != (KEY_PRESS | KEY_SHUTTER)) continue;
        r = take(raw, jpeg, still);
        if (r < 0) { log_line("no photo: error %d", r); continue; }
        lcd_show(still);
        sleep_ms(2000);
    }
    lcd_wait();
    camera_stop();
    if (drive_ready(DRIVE_CARD)) drive_unmount(DRIVE_CARD, false);
    system_restart();
}
