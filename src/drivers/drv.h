/* VeedPack: what the drivers offer. Registers are described in docs/hardware/ and are used nowhere else. */
#ifndef VEEDPACK_DRV_H
#define VEEDPACK_DRV_H
#include "../kernel/kernel.h"

/* ---- system.c: clock, watchdog, cache, restart ---- */
void system_init(void);                 /* first call after the start: clock gates, watchdog, cache */
u32 system_clock(void);                 /* Hz */
void watchdog_feed(void);
_Noreturn void system_restart(void);    /* like switching off and on, the camera stays on */

/* ---- reg.c: registers ---- */
void reg_change(u32 address, u32 clear, u32 set);               /* single bits of a register that several drivers share; safe against interrupts */
bool reg_wait(u32 address, u32 bits, u32 before, u32 limit_ms); /* until one of the bits is not like in `before`; false = the time is over. Sleeps after the first 50 us */

/* ---- dma.c: moves data without the processor. Each user has its own channel ---- */
enum { DMA_FOR_CARD, DMA_FOR_COPY, DMA_FOR_SOUND, DMA_FOR_MICROPHONE };                              /* channels */
enum { DMA_COPY = 0x0109, DMA_FILL = 0x0189, DMA_FROM_UNIT = 0x498D, DMA_TO_UNIT = 0x454D };         /* kinds; FILL: from = address of the value */
enum { DMA_BYTES = 0, DMA_HALF_WORDS = 0x1000, DMA_WORDS = 0x2000 };                                 /* + size of the data; addresses have to be multiples of it */
enum { REQUEST_NONE = 0, REQUEST_SOUND = 0x0A, REQUEST_MICROPHONE = 0x0F, REQUEST_CARD = 0x18 };     /* the unit that sets the pace, more in docs/hardware/system.md */
void dma_start(u32 channel, u32 kind, u32 to, u32 from, u32 count, u32 request);
int dma_wait(u32 channel, u32 limit_ms);                        /* 0 = everything is there; E_TIMEOUT = nothing has moved for so long, the transfer has been given up */
void dma_stop(u32 channel);                                     /* for transfers with a unit. Never while a copy is running: after that all other channels stand still until the chip is reset. dma_start on a busy channel is the same */
void dma_handler(u32 channel, void (*handler)(void));           /* for endless streams, before dma_start: the interrupt calls it after every piece, instead of dma_wait */
void dma_next(u32 channel, u32 to, u32 from, u32 count);        /* the next piece. One can wait behind the running one: right after dma_start, then in the handler for the piece after the next = no gap */
int dma_copy(void *to, const void *from, u32 bytes);            /* from RAM or the flash window; everything a multiple of 4, faster with 32. Others work meanwhile */

/* ---- gpio.c ---- */
enum { PIN_SENSOR = 0x24, PIN_LIGHT = 0x25, PIN_LAMP = 0x26, PIN_LED = 0x27 };
enum pin_mode { PIN_IN, PIN_IN_UP, PIN_IN_DOWN, PIN_OUT };
void pin_setup(u32 pin, enum pin_mode mode);
void pin_write(u32 pin, u32 value);
u32 pin_read(u32 pin);

/* ---- power.c ---- */
enum start_cause { START_KEY, START_ALARM, START_CHARGER, START_RESTART };
void power_init(void);                  /* keeps the camera on */
enum start_cause power_start_cause(void);
_Noreturn void power_off(void);         /* with a charger connected this may end in a restart */
u32 power_charger(void);                /* 1 = something with 5 V is connected */
u32 power_charging(void);               /* 1 = the battery is being charged */
bool power_key(void);                   /* POWER is down in this moment, the contact may still bounce. For keys.c */
void power_analog_on(void);             /* what the image sensor and perhaps the speaker need: pin 0x24 = 1 and the level of the regulator. Stays on, may be called again */

/* ---- rtc.c: clock and alarm; they run on while the camera is off ---- */
struct date { u16 year; u8 month, day, weekday, hour, minute, second; };            /* weekday 0 = Monday */
void rtc_init(void);
void rtc_get(struct date *d);           /* quick, may be called for every picture */
int rtc_set(const struct date *d);      /* weekday is not looked at */
int rtc_alarm_set(const struct date *d);                    /* one single alarm; 0 = none any more. A camera that is off is switched on by it (START_ALARM) */
bool rtc_alarm_get(struct date *d);     /* false = none is set */
bool rtc_alarm_rang(void);              /* true once after the time has come while the camera is on */
void rtc_forget(void);                  /* another firmware takes over: no alarm, and a clock that has never been set. After it only rtc_get and rtc_set work */
int always_on_read(u32 number);         /* a register of the always-on part, for every thread. E_HARDWARE = it does not answer */
int always_on_write(u32 number, u32 value);

/* ---- adc.c + keys.c ---- */
enum key { KEY_OK = 1, KEY_PROJECTOR = 2, KEY_LEFT = 4, KEY_RIGHT = 8, KEY_POWER = 16, KEY_SHUTTER = 32 };
enum key_event { KEY_PRESS = 0x100, KEY_CLICK = 0x200, KEY_HOLD = 0x400, KEY_REPEAT = 0x800, KEY_UP = 0x1000 };   /* CLICK: released after a short press, UP: released after a hold */
void input_init(void);                  /* starts the converter and the thread that looks at the keys */
u32 keys_down(void);                    /* sum of the keys that are down right now */
extern struct queue key_queue;          /* messages: event | key */
u32 battery_raw(void);                  /* middle of the last measurements, 0 = none yet */
u32 battery_level(void);                /* 0 empty ... 4 full */
bool battery_empty(void);               /* true = switch off now, otherwise the chip may fail while it is writing. Known 0.2 s after input_init */
void adc_init(void);                    /* adc.c, only for keys.c */
u32 adc_look(void);                     /* every 10 ms: result of the conversion that the last call has started, 0 = none. Starts the next one */

/* ---- lcd.c ---- */
#define LCD_W 320
#define LCD_H 240
void lcd_init(void);                    /* panel on, picture black, light still off */
void lcd_show(const u16 *picture);      /* 320 x 240, RGB565, upright; waits for the one before, then returns while this one is being sent */
void lcd_wait(void);                    /* until the last picture is on the panel */
void lcd_sleep(bool sleep);             /* pictures that are shown meanwhile appear when it wakes up */
void lcd_show_raw(const u16 *picture);  /* only for panic(): works without interrupts, without lcd_init and whatever state the screen is in */
void light_set(bool on);                /* light behind the screen */
bool light_get(void);
void lamp_set(bool on);                 /* projector */
bool lamp_get(void);

/* ---- flash.c: the chip that contains the firmware ---- */
#define FLASH_SIZE 0x800000
#define FLASH_BLOCK 0x1000              /* smallest piece that can be erased */
int flash_init(void);                   /* E_HARDWARE = an unknown chip: reading works, writing is refused */
int flash_read(u32 at, void *to, u32 bytes);
int flash_peek(u32 at, void *to, u32 bytes);                /* for interrupts, some words: E_BUSY = the chip is erasing or writing at the moment */
int flash_erase(u32 at, u32 bytes);     /* both multiples of FLASH_BLOCK */
int flash_write(u32 at, const void *from, u32 bytes);       /* the place has to be erased. 0 = compared, everything is there */

/* ---- card.c: memory card, sectors of 512 bytes. Any address in the RAM will do, with a multiple of 32 nothing has to be copied. One call for many sectors is much faster than many calls ---- */
bool card_present(void);                /* something is in the slot. Mostly the last answer, from time to time it asks (6 ms without a card); never waits for other threads. After a change of cards it says no at least once */
int card_start(void);                   /* after it has been put in; 0 = ready. Takes 0.2 s, up to 2 s with a bad card. E_NOT_THERE = nobody answers */
u32 card_sectors(void);                 /* 0 = not started */
int card_read(u32 sector, void *to, u32 count);             /* E_NOT_THERE = the card has gone (noticed after 1 s at most), it needs a new card_start; other errors: one more try has failed, too */
int card_write(u32 sector, const void *from, u32 count);    /* 0 = everything is really on the card */
int card_flush(void);                   /* nothing to do, only tells whether the card is still there */

/* ---- camera.c: image sensor ---- */
#define CAMERA_LINES 720
int camera_start(u32 width);            /* 960 (4:3) or 1280 (16:9) = width of the large pictures. The live picture begins, exposure and colours adjust themselves. Takes about 600 KB of memory. Returns with the first picture, usually after 0.2 s. E_HARDWARE = the sensor does not answer or sends no pictures, also not at the third try (after 1.6 s) */
void camera_stop(void);                 /* its pictures are gone, its memory is free. Orders that are not carried out yet are forgotten */
u16 *camera_picture(u32 wait_ms);       /* the newest live picture, 320 x 240, RGB565, with 1280 black above and below; 0 = none came in time. It belongs to the caller, who may draw in it, until this function gives him the one after the next */
void camera_zoom(u32 percent);          /* 100 ... 400: the live picture shows only the middle; large pictures always show everything */
void camera_mains(u32 hz);              /* 50 or 60: the exposure is a multiple of the time in which lamps flicker. Also before camera_start; stays in force */
int camera_large(u8 *to);               /* order: one of the next pictures goes there in full size, width x 720 x 3 / 2 bytes, "4:2:0 in lines" of docs/hardware/jpeg.md. Two orders can wait, E_BUSY = there are two already. For films: hand in the next buffer while one is being filled */
u8 *camera_large_ready(u32 wait_ms);    /* the oldest order that has been carried out; 0 = none came in time */
struct camera_info { u32 pictures, lost, large, lines, gain, red, blue, brightness; };                                 /* lost: nobody has fetched it in time or no buffer was free; gain, red, blue: 64 = 1.0; brightness: 0 ... 255 */
void camera_get_info(struct camera_info *i);                    /* for the live values page */

/* ---- sound.c: speaker and microphone, 16 bits, one channel. Both may run at the same time ---- */
enum { SOUND_PIECE = 256 };             /* samples per call of the functions below; they are called by a thread with PRIO_SOUND and must not wait for anything */
void sound_init(void);                  /* once; the speaker is ready after about 200 ms, nobody has to wait for that */
int speaker_start(u32 rate, void (*fill)(s16 *to));             /* 8000 ... 48000 samples per second. fill writes the next piece, all of it; 0 = silence. E_BUSY = it is running already */
void speaker_stop(void);                /* what fill has delivered so far is still played, then silence. Not from fill */
u32 speaker_played(void);               /* samples that have been heard since speaker_start: the clock for films */
void speaker_volume(u32 volume);        /* 0 = off ... 10 */
int microphone_start(u32 rate, void (*take)(const s16 *samples));                                               /* 8000 ... 16000. take gets piece after piece, the offset is already removed. E_BUSY = it is running already */
void microphone_stop(void);             /* take is not called any more. Not from take */
void microphone_gain(u32 gain);         /* 0 ... 31, 15 at the start */

/* ---- rescue.c: the way in when nothing else works ---- */
_Noreturn void rescue_mode(void);       /* the boot ROM waits for a PC on USB, see docs/hardware/boot-rom.md. Ends when the PC restarts the camera or when POWER is held */

/* ---- picture.c: the two JPEG units and scaler 0. Every function sleeps until its work is done; threads may call them at the same time ---- */
enum layout { LAYOUT_422 = 0, LAYOUT_RGB565 = 4, LAYOUT_420 = 6 };                  /* docs/hardware/jpeg.md, "Pictures in RAM"; 420 = in lines, like camera_large */
struct scale_job {
    const void *from; enum layout from_layout; u32 from_w, from_h;                  /* the whole source, 422 or 420; the width is a multiple of 16 */
    u32 x, y, w, h;                                                                 /* the part of it that is used */
    void *to; enum layout to_layout; u32 to_w, to_h;
    u32 to_line;                                                                    /* RGB565: dots from one line to the next, at least to_w; the others: = to_w */
};
int picture_scale(const struct scale_job *j);
void picture_from_rgb(u8 *to, const u16 *rgb, u32 w, u32 h);                        /* RGB565 -> 420, w and h even. The processor calculates it */

/* 420 -> a complete JPEG file, returns its length or E_FULL if room is too small. w: multiple of 16, h: even; both twice as large in the file if twice is set.
   quality: 1 ... 100. extra: segments that are put behind the start marker (Exif), 0 = none. to: multiple of 32, room: multiple of 16 */
struct jpeg_order { const u8 *picture; u32 w, h; bool twice; u32 quality; const void *extra; u32 extra_bytes; u8 *to; u32 room; };
#define JPEG_LINES(h) ((h) + 15 & ~15u)                                             /* the encoder reads whole blocks, so the memory of the picture needs so many lines. Nobody sees what is in the last ones */
int jpeg_encode(const struct jpeg_order *o);

struct jpeg_source {                    /* a file in the RAM, or one that comes in pieces */
    u8 *data; u32 bytes;                /* the whole file, any address; or its first piece in the buffer that is used for all pieces: multiple of 32, at least 32 KB, contains the head up to SOS */
    int (*more)(void *who, void *to, u32 bytes);                                    /* 0 = everything is there. Else: the next bytes of the file, returns how many; fewer = the end, negative = error */
    void *who;
};
int jpeg_size(const u8 *data, u32 bytes, u32 *w, u32 *h);                           /* 0 = the units can show it; E_BAD_DATA = no JPEG file or a kind that they cannot decode (progressive ...); E_FULL = more bytes needed */
struct jpeg_view {
    u16 *to; u32 line, w, h;            /* place on the screen buffer, RGB565; line = dots from one line to the next. The picture keeps its shape, the rest gets black */
    u32 zoom, x, y;                     /* percent, 100 = the whole picture fits; x, y = point of the picture that shall be in the middle, 0 ... 1000 of its width and height */
};
int jpeg_draw(const struct jpeg_source *s, const struct jpeg_view *v);              /* E_BAD_DATA: damaged, but what could be read is on the screen */
#endif
