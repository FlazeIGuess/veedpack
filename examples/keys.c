/* VeedPack example: all six keys, the LED, the lamp of the projector and the battery.
 *
 *     python examples/run.py keys -s 5 -k 1000:LEFT 1500:OK:1000 3000:SHUTTER+RIGHT:200 4500:POWER -p 3150:keys.png             docs/programming/drivers.md */
#include "../src/ui/gfx.h"

static const struct { u32 key; const char *name; } keys[] = {
    { KEY_OK, "OK" }, { KEY_PROJECTOR, "PROJECTOR" }, { KEY_LEFT, "LEFT" }, { KEY_RIGHT, "RIGHT" }, { KEY_SHUTTER, "SHUTTER" }, { KEY_POWER, "POWER" },
};

static const char *key_name(u32 k)
{
    u32 i;
    for (i = 0; i < COUNT(keys); i++) if (k & keys[i].key) return keys[i].name;
    return "?";
}

static const char *event_name(u32 k)
{
    return k & KEY_PRESS ? "PRESS" : k & KEY_CLICK ? "CLICK" : k & KEY_HOLD ? "HOLD" : k & KEY_REPEAT ? "REPEAT" : "UP";
}

static void draw(u16 *p)
{
    char s[60];
    u32 down = keys_down(), i;
    clear(p);
    text(p, 14, 8, "Keys", MEDIUM, WHITE);
    for (i = 0; i < COUNT(keys); i++) {
        bool on = down & keys[i].key;
        if (on) box(p, 0, 34 + i * 26, W, 26, WHITE);
        text(p, 14, 36 + i * 26, keys[i].name, MEDIUM, on ? BLACK : AMBER);
    }
    fmt(s, sizeof s, "Battery %u of 4 (%u), charger: %s", battery_level(), battery_raw(), power_charger() ? "yes" : "no");
    text(p, 14, 208, s, MEDIUM, ORANGE);
    lcd_show(p);
    lcd_wait();
}

void main_thread(void *none)
{
    u16 *p = mem_alloc(W * H * 2);
    u32 k;
    (void)none;
    power_init();
    input_init();
    lcd_init();
    draw(p);
    light_set(true);
    for (;;) {
        if (queue_get(&key_queue, &k, 200)) {               /* false = 0.2 s without an event */
            log_line("%s %s", event_name(k), key_name(k));
            if (k == (KEY_PRESS | KEY_POWER)) break;
            if (k == (KEY_HOLD | KEY_PROJECTOR)) lamp_set(!lamp_get());
        }
        pin_write(PIN_LED, keys_down() != 0);               /* the LED is on as long as a key is down */
        draw(p);
    }
    lamp_set(false);
    pin_write(PIN_LED, 0);
    system_restart();
}
