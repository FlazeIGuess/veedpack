/* VeedPack: the camera at a computer, as a drive or as a webcam. One of them at a time */
#ifndef VEEDPACK_USB_H
#define VEEDPACK_USB_H
#include "../files/files.h"

extern u32 usb_number;                                      /* becomes the serial number of the device, so that the computer can tell two cameras apart. Set it before the first start */

bool usb_computer(void);                                    /* is there a computer at the other end of the cable? Takes up to 2 s; false also for a charger and without a cable */

int usb_drive_start(const struct disk *d, bool read_only);  /* the computer sees a drive with these sectors. Nobody else may use them until usb_stop. If read says E_NOT_THERE, the computer hears that no medium is in the drive */
int webcam_start(void);                                     /* the computer sees a camera: motion JPEG, 640 x 480, 1280 x 720 or 320 x 240, 25 pictures per second */
void usb_stop(void);                                        /* as if the cable was pulled out. Everything that the computer has written is on the disk when it returns */

enum usb_state {
    USB_ALONE,                                              /* no cable, or nobody asks */
    USB_THERE,                                              /* the computer knows the device and does nothing with it at the moment */
    USB_AT_WORK,                                            /* drive: something was read or written in the last second. Webcam: somebody is watching */
    USB_EJECTED,                                            /* drive: the user has told the computer to eject it, the cable can be pulled out */
};
struct usb_info { enum usb_state state; bool high_speed; u32 read_kb, written_kb, pictures; };      /* since the start; read, written: seen from the computer */
void usb_get_info(struct usb_info *i);

bool webcam_wanted(u32 *w, u32 *h);                         /* true = somebody is watching, in this size */

/* One complete JPEG file, w = width of this picture, address a multiple of 32. Returns when the buffer can be used again. E_TIMEOUT = the computer
 * does not take it. E_NOT_THERE = nobody is watching any more, or in another size: such a picture is not sent */
int webcam_send(const u8 *jpeg, u32 bytes, u32 w, u32 wait_ms);
#endif
