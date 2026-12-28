/* VeedPack: what the camera remembers when it is switched off */
#ifndef VEEDPACK_SETTINGS_H
#define VEEDPACK_SETTINGS_H
#include "../drivers/drv.h"

/* New values are only added at the end, with a default that is right for people who come from an older version. */
struct settings {
    u8 volume;                                              /* 0 = off ... 10 */
    u8 dark_after, off_after;                               /* minutes without a key, 0 = never */
    u8 mains;                                               /* 50 or 60 Hz: against dark stripes in lamp light */
    u8 photo_size, video_size;                              /* enum below */
    u8 video_sound, loop_minutes;                           /* loop: minutes for each file, the oldest ones are deleted; 0 = off */
    u8 effect, strength, motion, delay, sound, picture, clean;      /* the effect menu of the live picture */
    u8 alarm, alarm_hour, alarm_minute;                     /* enum alarm */
    u8 key_sound;
    u8 self_timer;                                          /* seconds, 0 = off */
    u8 series;                                              /* photos with one press */
    u32 usb_number;                                         /* the serial number for the computer: random, so that it can tell two cameras apart. 0 = not needed until now */
};
enum alarm { ALARM_OFF, ALARM_ONCE, ALARM_DAILY };
enum photo_size { PHOTO_4_3, PHOTO_16_9 };                  /* 960 x 720, 1280 x 720 */
enum video_size { VIDEO_4_3, VIDEO_16_9, VIDEO_SMALL };     /* 960 x 720, 1280 x 720 (all that the sensor has), 640 x 480 */
extern struct settings settings;

void settings_load(void);                                   /* defaults for everything that was never stored */
int settings_save(void);                                    /* writes only if something has changed; survives a power failure at any moment */
void settings_reset(void);                                  /* back to the defaults, not stored yet */
#endif
