/* VeedPack example: the speaker. A small melody, made of sine waves while it is being played.
 *
 *     python examples/run.py tone -k 1000:RIGHT 2600:POWER -w tone.wav                 docs/programming/drivers.md */
#include "../src/ui/gfx.h"

#define RATE 16000                                          /* samples per second */

static const struct { u16 hz, ms; } melody[] = {            /* hz 0 = pause */
    { 523, 200 }, { 659, 200 }, { 784, 200 }, { 1047, 400 }, { 0, 100 }, { 784, 200 }, { 1047, 600 }, { 0, 500 },
};

/* The thread of the sound driver calls this every 16 ms for the next 256 samples. It is urgent: only calculate here, never wait */
static void fill(s16 *to)
{
    static u32 angle, note, played;                         /* angle: 65536 * 256 = once around */
    u32 i;
    for (i = 0; i < SOUND_PIECE; i++) {
        u32 length = melody[note].ms * (RATE / 1000), rest = length - played, loud = MIN(MIN(played, rest), 256);    /* the ends are soft, otherwise it clicks */
        angle += melody[note].hz * 0x10000 / RATE * 256;
        to[i] = melody[note].hz ? isin(angle >> 8) * (s32)loud >> 9 : 0;
        if (++played < length) continue;
        played = 0;
        note = (note + 1) % COUNT(melody);
    }
}

void main_thread(void *none)
{
    u16 *p = mem_alloc(W * H * 2);
    u32 k, volume = 5;
    int r;
    (void)none;
    power_init();
    input_init();
    sound_init();                                           /* its analog part needs 0.2 s; it can be used at once all the same */
    lcd_init();
    clear(p);
    text_center(p, W / 2, 80, "Tone", LARGE, WHITE);
    text_center(p, W / 2, 124, "LEFT/RIGHT: volume    POWER: end", MEDIUM, AMBER);
    lcd_show(p);
    lcd_wait();
    light_set(true);

    speaker_volume(volume);                                 /* 0 ... 10 */
    r = speaker_start(RATE, fill);
    log_line("speaker_start: %d", r);
    for (;;) {
        if (!queue_get(&key_queue, &k, 1000)) { log_line("%u samples have been heard", speaker_played()); continue; }
        if (k == (KEY_PRESS | KEY_POWER)) break;
        if (!(k & KEY_PRESS)) continue;                     /* the other events of a key */
        if (k == (KEY_PRESS | KEY_LEFT) && volume > 0) volume--;
        if (k == (KEY_PRESS | KEY_RIGHT) && volume < 10) volume++;
        speaker_volume(volume);
        log_line("volume %u", volume);
    }
    speaker_stop();
    system_restart();
}
