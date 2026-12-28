/* VeedPack: the USB unit as its two services see it, services/usb_drive.c and services/webcam.c. Everybody else uses services/usb.h
 *
 * The driver has a thread that waits for the cable, switches the unit on and calls work() of the service for every conversation with the
 * computer. One begins when the computer has chosen the configuration, another setting, or has asked for a new beginning (usb_again).
 * It ends with the next one, with a bus reset, when the cable goes out and with usb_stop: then every function that waits says so, and
 * work() has to return. Only work() may use the functions for transfers. */
#ifndef VEEDPACK_USB_UNIT_H
#define VEEDPACK_USB_UNIT_H
#include "../services/usb.h"

/* Who we are. The numbers are meant for tests only and will change before the first release */
enum { USB_VENDOR = 0x1209, USB_DRIVE = 0x0001, USB_WEBCAM = 0x0002, USB_RELEASE = 0x0010 };  /* test numbers of pid.codes: not unique, only for trying out */
#define USB_MAKER "VeedPack"

enum { USB_LONGEST = 256 };                                 /* bytes of a configuration, or of anything else that goes over endpoint 0 */
struct usb_request { u8 type, number; u16 value, index, length; };                  /* the setup packet of a control transfer */
enum { USB_REFUSED = -1, USB_LATER = 0x1000 };              /* answers of request() that are no length. LATER: accepted, but the computer hears it only when the thread waits for a packet */

struct usb_device {
    u16 product;
    u8 class, subclass, protocol;
    bool video;                                             /* the unit has to be prepared for pictures */
    const char *name;
    const u8 *configuration;                                /* with all interfaces and endpoints, for high speed. For full speed the driver reduces the sizes of the packets */
    int (*request)(const struct usb_request *r, u8 *data);  /* class request, in the interrupt. To the computer: writes the answer and returns its length, at most 64; else data has come from the computer, 0 = fine */
    void (*work)(bool reset);                               /* one conversation, in the thread. reset: the computer begins from the start, it does not know anything about us any more */
    void (*info)(struct usb_info *i);
};

bool usb_started(void);
int usb_begin(const struct usb_device *d, void *memory);    /* memory: usb_stop gives it back (mem_free), or usb_begin itself if it fails */
void usb_again(void);                                       /* for request(): stalls are ended, nothing more of a picture goes out, the thread begins a new conversation */
u32 usb_setting(void);                                      /* which one of interface 1 the computer has chosen; 0 also if there is no computer */
bool usb_pause(u32 ms);                                     /* until something happens or the time is over; false = the conversation has ended */
void usb_wake(void);                                        /* ends usb_pause, for other threads */
void usb_serial(char *to);                                  /* 12 characters and a 0 */

/* ---- one transfer at a time: start it, then bulk_wait ---- */
u32 usb_packet(void);                                       /* bytes in the largest bulk packet: 512, or 64 in full speed */
void bulk_move(bool to_computer, void *data, u32 bytes);    /* starts a transfer that the unit does alone. bytes: multiple of 512, address: multiple of 16 */
void bulk_send(const void *data, u32 bytes);                /* one packet, 1 byte or more */
void bulk_listen(void *to);                                 /* one packet of any length, there must be room for 512 bytes */
int bulk_wait(u32 limit_ms);                                /* until the transfer is done: 0, or how many bytes bulk_listen has got. E_TIMEOUT = it is still running, E_NOT_THERE = the conversation has ended */
int bulk_take(void);                                        /* after bulk_listen and E_TIMEOUT: fetches a packet that has been there before. Nobody knows whether the unit reports it once more */
void bulk_stall(bool both);                                 /* tells the computer that nothing more comes; both: and that nothing more is taken */
int video_send(const void *jpeg, u32 bytes, u32 limit_ms);  /* one picture of less than 256 KB, nobody knows whether the unit can count further. Afterwards it does not need the memory any more, whatever has happened */
#endif
