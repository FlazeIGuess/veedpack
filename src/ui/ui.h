/* VeedPack: how programs talk to the user */
#ifndef VEEDPACK_UI_H
#define VEEDPACK_UI_H
#include "gfx.h"

/* ---- pictures ---- */
extern u16 *last;                                           /* the picture that is on the screen now, 0 = none yet */
u16 *picture(void);                                         /* a black one to draw in, never the one on the screen */
void show(u16 *pic);                                        /* puts it on the screen */

/* ---- keys ---- */
enum leave { STAY, LEAVE_HOME, LEAVE_CAMERA, LEAVE_USB, LEAVE_OFF };
extern enum leave leave;                                    /* why every program has to end now; the main program looks at it */
#define GONE 0xFFFFFFFF
u32 key(u32 wait_ms);                                       /* event | key, 0 = nothing happened, GONE = return at once, leave says why */
u32 page_key(u32 wait_ms);                                  /* for lists and pages: SHUTTER leads to the camera */
u16 *page(u32 pause_ms);                                    /* picture(), but 0 while there is nothing to draw: the screen is dark, or nobody is there and the last one is younger than pause_ms */
void wake(void);                                            /* like a key: screen on, all timers start again */
void busy(void);                                            /* something is running: the camera must not switch itself off now, the screen may. Call it at least once per second */
bool is_busy(void);                                         /* somebody has done that in the last second */
extern bool needs_cable;                                    /* every page ends when the cable is pulled out */
extern void (*besides)(u32 event);                          /* key() calls it with every event, and with 0 when nothing happens: key sound, alarm clock. 0 = nobody wants to know, as in the recovery */

/* ---- lists ---- */
struct line { const char *name, *hint; };
u32 moved(u32 k, u32 i, u32 n);                             /* new place in a list of n lines after LEFT or RIGHT */
s32 approach(s32 now, s32 goal);                            /* half the way with every picture */
void head(u16 *p, const char *title, u32 i, u32 n);
void foot(u16 *p, const char *s);
void draw_lines(u16 *p, const struct line *l, u32 n, u32 chosen, s32 slide, void (*value)(u32 i, char *out), bool edit);
u32 list(const char *title, const struct line *l, u32 n, u32 *place);               /* the chosen line, n = back, GONE */
u32 ask(const char *title, const char *a, const char *b, const char *yes);          /* 1 = yes, 0 = no, GONE */
void note(const char *title, const char *a, const char *b);                         /* waits for a key */
struct field { u32 value, min, max; s32 x, y; const char *f; const char *const *names; };            /* a number (f: how it is written) or one of several names */
bool fields(const char *title, struct field *a, u32 n, void (*extra)(u16 *p, struct field *a));      /* changes them one after the other; true = the last one has been confirmed. extra: p = 0: adapt limits, else draw what is around them */

/* ---- volume, in every program that plays something ---- */
bool volume_key(u32 k);                                     /* SHUTTER opens it, then LEFT and RIGHT belong to it; true = the key is used up */
bool draw_volume(u16 *p);                                   /* true = it is on the picture now */

/* ---- dates ---- */
u32 month_days(u32 year, u32 month);
u32 weekday(u32 year, u32 month, u32 day);                  /* 0 = Monday */
extern const char *const month_names[12];

/* ---- pages ---- */
void hello(void);                                           /* start picture; switches the screen on */
void bye(void);
void home(void);                                            /* the main program: never returns */
void camera(void);                                          /* live picture with effects, photos */
void video(void);                                           /* the same for films */
void album(void);
void play_film(const char *path);
void music(void);
void program_page(void);                                    /* programs from the card */
void usb_page(void);                                        /* drive, webcam or only charging */
void webcam(void);
void usb_watch(void);                                       /* starts to look for computers */
bool usb_new(void);                                         /* one has been connected since the last question */
void setup(void);
void about(void);
void stopwatch(void);
void countdown(void);
void calculator(void);
void calendar(void);
void alarm_page(void);
void alarm_plan(void);                                      /* tells the clock when to ring next; after every start and when the time has been changed */
bool alarm_ring(void);                                      /* false = nobody has heard it */
bool with_card(void);                                       /* true = there is a card that can be used; if not, it has told the user why */
enum { VEEDPACK_FILES = 1, OTHER_FILES = 2 };
void install_page(u32 which);                               /* firmware from the card; restarts the camera when something has been installed */
void backup_page(void);                                     /* the whole flash chip into a file */
#endif
