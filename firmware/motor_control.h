#ifndef MOTOR_CONTROL_H
#define MOTOR_CONTROL_H
#include <stdint.h>
#define MOTOR_SPEED_MAX_INDEX 24
static uint16_t motor_rate(uint8_t index)
{
    static const uint16_t rates[MOTOR_SPEED_MAX_INDEX + 1] = {
        0, 25, 50, 75, 100, 125, 200, 250, 333, 400, 500,
        750, 1000, 1250, 1500, 1750, 2000, 2250, 2500,
        3000, 4000, 5000, 6000, 7500, 10000
    };
    if (index > MOTOR_SPEED_MAX_INDEX) { index = MOTOR_SPEED_MAX_INDEX; }
    return rates[index];
}
/* TIM1 counts at 1 MHz; each update toggles STEP, two updates per step. */
static uint16_t motor_half_period(uint16_t rate)
{
    if (!rate) { return 0; }
    return (uint16_t)((500000UL + rate / 2u) / rate);
}
#endif
