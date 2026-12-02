#ifndef HEATER_CONTROL_H
#define HEATER_CONTROL_H
#include <stdint.h>

#define BUTTON_MINUS ((uint8_t)0x08) /* PC3 to GND */
#define BUTTON_PLUS  ((uint8_t)0x10) /* PC4 to GND */
#define BUTTON_BOTH  ((uint8_t)(BUTTON_MINUS | BUTTON_PLUS))

typedef struct {
    uint8_t percent;
    uint8_t armed;
    uint8_t candidate;
    uint8_t stable;
    uint8_t ticks;
    uint8_t event;
} HeaterControl;

static void heater_control_init(volatile HeaterControl *c)
{
    c->percent = 0;
    c->armed = 0;
    c->candidate = BUTTON_BOTH;
    c->stable = BUTTON_BOTH;
    c->ticks = 0;
    c->event = 0;
}

/* Call once per nominal 10 ms. pressed is active HIGH after GPIO inversion. */
static uint8_t heater_control_poll(volatile HeaterControl *c, uint8_t pressed, uint8_t allow_adjust)
{
    uint8_t previous = c->percent;
    pressed &= BUTTON_BOTH;
    c->event = 0;
    if (pressed != c->candidate) {
        c->candidate = pressed;
        c->ticks = 1;
    } else if (c->ticks < 3) {
        ++c->ticks;
    }
    if (c->ticks == 3 && c->stable != pressed) {
        c->stable = pressed;
        if (pressed == 0) {
            c->armed = 1;
        } else if (pressed == BUTTON_BOTH) {
            /* Filter brief overlap/noise just like individual button presses. */
            c->percent = 0;
            c->armed = 0;
        } else if (c->armed) {
            c->armed = 0;
            c->event = pressed;
            if (allow_adjust) {
                if (pressed == BUTTON_PLUS && c->percent <= 95) {
                    c->percent += 5;
                } else if (pressed == BUTTON_MINUS && c->percent >= 5) {
                    c->percent -= 5;
                }
            }
        }
    }
    return (uint8_t)(c->percent != previous);
}

static uint16_t heater_pwm_ticks(uint8_t percent)
{
    if (percent > 100) { percent = 100; }
    return (uint16_t)percent * 160u;
}
#endif
