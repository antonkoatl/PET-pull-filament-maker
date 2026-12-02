/* Run the actual controller code on the STM8 instruction-set simulator. */
#include "heater_control.h"
#include "motor_control.h"
volatile __at(0x03F0) uint8_t test_result[4];
static volatile HeaterControl c;
static void check(uint8_t ok)
{
    ++test_result[1];
    if (!ok && test_result[2] == 0) { test_result[2] = test_result[1]; }
}
static void poll(uint8_t buttons, uint8_t count)
{
    while (count--) { heater_control_poll(&c, buttons, 1); }
}
static void release(void) { poll(0, 3); }
static void press(uint8_t buttons) { release(); poll(buttons, 3); }
static void check_both_buttons(void)
{
    uint8_t mode;
    uint8_t samples;
    uint8_t power;
    uint8_t i;
    uint8_t ok;
    uint8_t changed;
    /* Check every nonzero setpoint in heater and motor modes. */
    for (mode = 0; mode <= 1; ++mode) {
        for (samples = 1; samples <= 2; ++samples) {
            ok = 1;
            for (power = 5; power <= 100; power += 5) {
                heater_control_init(&c);
                release();
                c.percent = power;
                for (i = 0; i < samples; ++i) {
                    changed = heater_control_poll(&c, BUTTON_BOTH, mode);
                    if (changed || c.percent != power || !c.armed || c.event) { ok = 0; }
                }
                release();
                for (i = 0; i < 3; ++i) { heater_control_poll(&c, BUTTON_MINUS, mode); }
                if (c.percent != (mode ? power - 5 : power) ||
                    c.event != BUTTON_MINUS || c.armed) { ok = 0; }
            }
            check(ok); /* A transient BOTH must neither stop nor consume the next press. */

            heater_control_init(&c);
            release();
            c.percent = 50;
            poll(BUTTON_PLUS, 3);
            for (i = 0; i < samples; ++i) { heater_control_poll(&c, BUTTON_BOTH, mode); }
            for (i = 0; i < 3; ++i) { heater_control_poll(&c, BUTTON_MINUS, mode); }
            check(c.percent == 55 && !c.armed && !c.event); /* Brief overlap between held keys. */
        }
        for (samples = 0; samples <= 1; ++samples) {
            heater_control_init(&c);
            release();
            c.percent = 50;
            if (samples) { poll(BUTTON_PLUS, 3); } /* Stop also works after a held key. */
            changed = 0;
            for (i = 0; i < 2; ++i) { changed |= heater_control_poll(&c, BUTTON_BOTH, mode); }
            check(!changed && c.percent == (samples ? 55 : 50));
            changed = heater_control_poll(&c, BUTTON_BOTH, mode);
            check(changed && c.percent == 0 && !c.armed && !c.event);
            ok = 1;
            for (i = 0; i < 10; ++i) {
                changed = heater_control_poll(&c, BUTTON_BOTH, mode);
                if (changed || c.percent || c.armed || c.event) { ok = 0; }
            }
            check(ok);
            poll(BUTTON_PLUS, 3);
            check(c.percent == 0 && !c.event); /* Releasing one key cannot restart heating. */
            press(BUTTON_PLUS);
            check(c.percent == 5);
        }
    }
}
void tests_done(void) { for (;;) { __asm__("nop"); } }
void main(void)
{
    uint8_t i;
    test_result[0] = 0;
    test_result[1] = 0;
    test_result[2] = 0;
    test_result[3] = 0;
    heater_control_init(&c);
    check(c.percent == 0 && !c.armed);
    poll(BUTTON_PLUS, 100);
    check(c.percent == 0); /* Held at boot must not start heating. */
    release();
    check(c.armed);
    poll(BUTTON_PLUS, 2);
    check(c.percent == 0); /* Debounce requires three consecutive samples. */
    poll(0, 1);
    poll(BUTTON_PLUS, 2);
    check(c.percent == 0); /* Bounce restarts debounce. */
    poll(BUTTON_PLUS, 1);
    check(c.percent == 5);
    poll(BUTTON_PLUS, 100);
    check(c.percent == 5); /* No hold-to-repeat. */
    poll(BUTTON_MINUS, 3);
    check(c.percent == 5); /* Must release before another command. */
    for (i = 0; i < 25; ++i) { press(BUTTON_PLUS); }
    check(c.percent == 100); /* Upper clamp. */
    for (i = 0; i < 25; ++i) { press(BUTTON_MINUS); }
    check(c.percent == 0); /* Lower clamp, no underflow. */
    for (i = 0; i < 10; ++i) { press(BUTTON_PLUS); }
    check(c.percent == 50);
    poll(BUTTON_BOTH, 1);
    check(c.percent == 50); /* A raw two-button sample must not stop heating. */
    poll(BUTTON_BOTH, 1);
    check(c.percent == 50); /* Two samples are still below debounce. */
    poll(BUTTON_BOTH, 1);
    check(c.percent == 0 && !c.armed); /* Debounced software off. */
    poll(BUTTON_PLUS, 100);
    check(c.percent == 0); /* Release only one button after stop: still off. */
    poll(0, 2);
    poll(BUTTON_PLUS, 10);
    check(c.percent == 0); /* Short release cannot re-arm. */
    press(BUTTON_PLUS);
    check(c.percent == 5);
    heater_control_init(&c);
    release();
    for (i = 0; i < 3; ++i) { heater_control_poll(&c, BUTTON_PLUS, 0); }
    check(c.percent == 0 && c.event == BUTTON_PLUS); /* Speed mode gets the key event only. */
    for (i = 0; i < 3; ++i) { heater_control_poll(&c, 0, 0); }
    for (i = 0; i < 3; ++i) { heater_control_poll(&c, BUTTON_MINUS, 0); }
    check(c.percent == 0 && c.event == BUTTON_MINUS);
    heater_control_init(&c);
    poll(BUTTON_MINUS, 100);
    check(c.percent == 0);
    for (i = 0; i <= 100; ++i) {
        check(heater_pwm_ticks(i) == (uint16_t)i * 160u);
    }
    check(heater_pwm_ticks(255) == 16000u);
    check(motor_rate(0) == 0 && motor_half_period(0) == 0);
    check(motor_rate(10) == 500 && motor_half_period(500) == 1000);
    check(motor_rate(MOTOR_SPEED_MAX_INDEX) == 10000);
    check(motor_rate(255) == 10000 && motor_half_period(10000) == 50);
    check(motor_half_period(333) != motor_half_period(400));
    for (i = 1; i <= MOTOR_SPEED_MAX_INDEX; ++i) {
        uint16_t rate = motor_rate(i);
        uint16_t ticks = motor_half_period(rate);
        uint32_t product = (uint32_t)ticks * rate;
        check(rate > motor_rate((uint8_t)(i - 1)));
        check(ticks >= 50 && ticks <= 20000);
        check(product >= 500000UL - rate / 2u && product <= 500000UL + rate / 2u);
    }
    check_both_buttons();
    test_result[0] = test_result[2] ? 0xEE : 0xA5;
    test_result[3] = 0x5A;
    tests_done();
}
