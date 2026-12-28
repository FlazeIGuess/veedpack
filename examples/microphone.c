/* VeedPack example: how loud is it? The microphone as a bar on the screen.
 *
 *     python examples/run.py microphone -k 2500:POWER -p 2000:microphone.png           docs/programming/drivers.md */
#include "../src/ui/gfx.h"

static volatile u32 peak;                                   /* largest value of the last piece, 0 ... 32768 */

static void take(const s16 *samples)                        /* called by the thread of the sound driver, every 16 ms: be quick, never wait */
{
    u32 i, top = 0;
    for (i = 0; i < SOUND_PIECE; i++) top = MAX(top, (u32)ABS(samples[i]));
    peak = top;
}

void main_thread(void *none)
{
    u16 *buffer[2];
    u32 k, n, shown = 0, second = 0;
    int r;
    (void)none;
    power_init();
    input_init();
    sound_init();
    lcd_init();
    for (n = 0; n < 2; n++) if (!(buffer[n] = mem_alloc(W * H * 2))) panic("no memory for the pictures");
    microphone_gain(15);                                    /* 0 ... 31 */
    r = microphone_start(16000, take);
    log_line("microphone_start: %d", r);
    for (n = 0; ; n++) {
        u16 *p = buffer[n & 1];
        u32 now = peak;
        shown = now > shown ? now : shown - shown / 8;      /* up at once, down slowly */
        clear(p);
        text(p, 14, 8, "Microphone", MEDIUM, WHITE);
        frame(p, 14, 100, 292, 40, 2, AMBER);
        box(p, 18, 104, shown * 284 / 32768, 32, shown > 30000 ? RED : WHITE);
        lcd_show(p);
        if (n == 0) { lcd_wait(); light_set(true); }
        if (now_ms() / 1000 != second) { second = now_ms() / 1000; log_line("loudest value: %u of 32768", now); }
        if (queue_get(&key_queue, &k, 20) && k == (KEY_PRESS | KEY_POWER)) break;
    }
    microphone_stop();
    system_restart();
}
