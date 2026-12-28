/* VeedPack: the system, everything that runs after the recovery has done its work */
#include "ui/ui.h"
#include "services/settings.h"

static void it_works(void *none)                            /* the recovery counts the starts; after three in a row that do not get this far it takes the version before */
{
    (void)none;
    sleep_ms(10000);
    SURVIVOR->starts = 0;
}

void main_thread(void *none)
{
    int r;
    (void)none;
    log_line("VeedPack " VERSION ", start %u, crashes %u", SURVIVOR->starts, SURVIVOR->crashes);
    power_init();
    rtc_init();
    if ((r = flash_init()) < 0) log_line("flash chip: error %d", r);
    settings_load();
    input_init();
    lcd_init();
    alarm_plan();
    thread_start("it works", it_works, 0, PRIO_BACKGROUND, 1024);
    home();
}
