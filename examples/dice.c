/* VeedPack example: a program for the memory card. OK throws the dice, POWER ends it. It remembers in a file how often it has been thrown.
 *
 *     python tools/program.py examples/dice.c -n Dice                 makes DICE.VPP for the folder VEEDPACK of the card
 *     python examples/run.py dice -k 500:OK 2500:POWER                tries it in the model           docs/programming/card-programs.md */
#include "veedpack.h"

static const char path[] = "C:/VEEDPACK/DICE.TXT";
static u32 throws;

static void load(void)
{
    char s[12] = "";
    struct file *f;
    u32 i;
    if (file_open(&f, path, FILE_READ) < 0) return;         /* not there yet: it begins with 0 */
    file_read(f, s, sizeof s - 1);
    file_close(f);
    for (i = 0; s[i] >= '0' && s[i] <= '9'; i++) throws = throws * 10 + s[i] - '0';
}

static bool save(void)
{
    char s[12];
    struct file *f;
    int n = fmt(s, sizeof s, "%u", throws), r = file_open(&f, path, FILE_WRITE | FILE_CREATE | FILE_EMPTY);
    if (r < 0) return false;
    r = file_write(f, s, n);
    return file_close(f) >= 0 && r == n;                    /* closing writes what is still in memory, so it can fail, too */
}

static void draw(u32 number)
{
    static const u16 dots[7] = { 0, 0x10, 0x44, 0x54, 0x145, 0x155, 0x16D };         /* 9 places, 3 rows of 3 */
    u16 *p = picture();                                     /* a new black one, 320 x 240 */
    char s[40];
    u32 i;
    box(p, 95, 30, 130, 130, WHITE);
    for (i = 0; i < 9; i++) if (dots[number] >> i & 1) box(p, 112 + i % 3 * 38, 47 + i / 3 * 38, 20, 20, RED);
    fmt(s, sizeof s, "Thrown %u times", throws);
    text(p, 160 - text(0, 0, 0, s, MEDIUM, 0) / 2, 180, s, MEDIUM, AMBER);          /* with picture 0 it only measures */
    show(p);
}

void program(void)
{
    u32 number = 1, k = 0, i;
    bool changed = false;
    load();
    draw(number);
    while (k != GONE && k != (KEY_CLICK | KEY_POWER)) {     /* GONE: the camera switches off or somebody wants to take a photo. End at once */
        k = key(1000);
        if (k != (KEY_CLICK | KEY_OK)) continue;
        play_signal(SIGNAL_KEY);
        for (i = 0; i < 12; i++) { number = 1 + rnd() % 6; draw(number); sleep_ms(20 + i * 10); }
        throws++;
        changed = true;
        draw(number);
    }
    if (changed && !save()) note("Not saved", "The card is full or", "write protected.");
}
