/* STM8S103F3P6 + TM1637 + XY-MOS + stepper driver.
 * Display: CLK PC6, DIO PC7, open-drain signalling.
 * XY-MOS TRIG/PWM: PD4 / TIM2_CH1, active HIGH, nominal 1 kHz.
 * Heater buttons: PC3 minus, PC4 plus. Speed button: PC5 to GND.
 * Motor driver: PD2 STEP, PD3 DIR (fixed LOW), start stopped.
 * Heater starts at 0%; no temperature regulation is implemented.
 * Target: SDCC 4.5, stm8, internal HSI 16 MHz.
 */
#include <stdint.h>
#include "heater_control.h"
#include "motor_control.h"

#define TIM1_CR1 REG8(0x5250)
#define TIM1_IER REG8(0x5254)
#define TIM1_SR1 REG8(0x5255)
#define TIM1_EGR REG8(0x5257)
#define TIM1_PSCRH REG8(0x5260)
#define TIM1_PSCRL REG8(0x5261)
#define TIM1_ARRH REG8(0x5262)
#define TIM1_ARRL REG8(0x5263)

#define REG8(addr) (*(volatile uint8_t *)(addr))
#define PC_ODR REG8(0x500A)
#define PC_IDR REG8(0x500B)
#define PC_DDR REG8(0x500C)
#define PC_CR1 REG8(0x500D)
#define PC_CR2 REG8(0x500E)
#define PD_ODR REG8(0x500F)
#define PD_DDR REG8(0x5011)
#define PD_CR1 REG8(0x5012)
#define PD_CR2 REG8(0x5013)
#define CLK_CKDIVR REG8(0x50C6)
#define CLK_PCKENR1 REG8(0x50C7)
/* STM8S103 TIM2 has two reserved bytes after CR1. */
#define TIM2_CR1 REG8(0x5300)
#define TIM2_IER REG8(0x5303)
#define TIM2_SR1 REG8(0x5304)
#define TIM2_EGR REG8(0x5306)
#define TIM2_CCMR1 REG8(0x5307)
#define TIM2_CCER1 REG8(0x530A)
#define TIM2_CCER2 REG8(0x530B)
#define TIM2_PSCR REG8(0x530E)
#define TIM2_ARRH REG8(0x530F)
#define TIM2_ARRL REG8(0x5310)
#define TIM2_CCR1H REG8(0x5311)
#define TIM2_CCR1L REG8(0x5312)
#define HEATER_PIN ((uint8_t)0x10)
#define MOTOR_STEP_PIN ((uint8_t)0x04) /* PD2 */
#define MOTOR_DIR_PIN ((uint8_t)0x08)  /* PD3 */
#define BUTTON_SPEED ((uint8_t)0x20)   /* PC5 to GND */
#define BUTTON_ALL ((uint8_t)(BUTTON_BOTH | BUTTON_SPEED))
#define TIM4_CR1 REG8(0x5340)
#define TIM4_SR1 REG8(0x5344)
#define TIM4_EGR REG8(0x5345)
#define TIM4_CNTR REG8(0x5346)
#define TIM4_PSCR REG8(0x5347)
#define TIM4_ARR REG8(0x5348)
#define CLK_PIN ((uint8_t)0x40)
#define DIO_PIN ((uint8_t)0x80)

/* These symbols are intentionally visible in the linker map for diagnostics. */
volatile uint8_t tm_ack_mask;
volatile uint8_t tm_idle_lines;
volatile uint16_t display_value;
volatile uint8_t display_segments[4];
volatile uint16_t frame_count;
volatile HeaterControl heater;
volatile uint8_t buttons_raw;
volatile uint16_t pwm_compare;
volatile uint8_t motor_speed_index;
volatile uint16_t motor_steps_per_second;
/* STEP timing is independent of display transfers and main-loop delays. */
static uint8_t speed_candidate;
static uint8_t speed_ticks;
static uint8_t speed_armed;

static void motor_speed_set(uint8_t index)
{
    uint16_t ticks;
    if (index > MOTOR_SPEED_MAX_INDEX) { index = MOTOR_SPEED_MAX_INDEX; }
    /* Disable the interrupt source before touching timer state. */
    TIM1_IER = 0;
    TIM1_CR1 = 0;
    TIM1_SR1 = 0;
    __asm__("bres 0x500f, #2");
    motor_speed_index = index;
    motor_steps_per_second = motor_rate(index);
    ticks = motor_half_period(motor_steps_per_second);
    TIM1_PSCRH = 0;
    TIM1_PSCRL = 15; /* 16 MHz / 16 = 1 MHz */
    if (ticks) {
        --ticks;
        TIM1_ARRH = (uint8_t)(ticks >> 8);
        TIM1_ARRL = (uint8_t)ticks;
        TIM1_EGR = 1; /* load prescaler, reset counter */
        TIM1_SR1 = 0;
        TIM1_IER = 1;
        TIM1_CR1 = 1;
    }
}

void motor_timer_isr(void) __interrupt(11)
{
    TIM1_SR1 = 0;
    /* Atomic bit operation cannot overwrite the heater bit on the same port. */
    __asm__("bcpl 0x500f, #2");
}

static void heater_set_power(uint8_t percent)
{
    uint16_t compare = heater_pwm_ticks(percent);
    /* Disconnect the peripheral before updates and keep GPIO output LOW.
     * In particular, 0% does not depend on timer output behaviour.
     */
    TIM2_CCER1 = 0;
    PD_ODR &= (uint8_t)~HEATER_PIN;
    TIM2_CCR1H = (uint8_t)(compare >> 8);
    TIM2_CCR1L = (uint8_t)compare;
    TIM2_EGR = 1;
    TIM2_SR1 = 0;
    if (compare != 0) { TIM2_CCER1 = 1; }
    pwm_compare = compare;
}

static void heater_init(void)
{
    PD_ODR &= (uint8_t)~HEATER_PIN;
    PD_CR1 |= HEATER_PIN;  /* push-pull 3.3 V */
    PD_CR2 &= (uint8_t)~HEATER_PIN;
    PD_DDR |= HEATER_PIN;
    TIM2_CR1 = 0;
    TIM2_CCER1 = 0;
    TIM2_CCER2 = 0;
    TIM2_IER = 0;
    TIM2_PSCR = 0;        /* 16 MHz / 1 */
    TIM2_ARRH = 0x3E;
    TIM2_ARRL = 0x7F;     /* 15999: 16000 ticks, nominal 1 kHz */
    TIM2_CCMR1 = 0x68;    /* PWM mode 1, compare preload */
    heater_control_init(&heater);
    heater_set_power(0);
    TIM2_CR1 = 0x81;      /* auto-reload preload and counter enable */
    PC_DDR &= (uint8_t)~BUTTON_ALL;
    PC_CR1 |= BUTTON_ALL; /* input pull-ups, buttons connect to GND */
    PC_CR2 &= (uint8_t)~BUTTON_ALL;
    PD_ODR &= (uint8_t)~(MOTOR_STEP_PIN | MOTOR_DIR_PIN);
    PD_CR1 |= MOTOR_STEP_PIN | MOTOR_DIR_PIN;
    PD_CR2 &= (uint8_t)~(MOTOR_STEP_PIN | MOTOR_DIR_PIN);
    PD_DDR |= MOTOR_STEP_PIN | MOTOR_DIR_PIN;
    motor_speed_set(0);
    speed_candidate = BUTTON_SPEED;
    speed_ticks = 0;
    speed_armed = 0;
}

static const uint8_t segments[10] = {
    0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F
};

static void bit_delay(void)
{
    volatile uint8_t i;
    for (i = 0; i < 40; ++i) {
        __asm__("nop");
    }
}

/* ODR always stays zero. DDR=1 sinks the line, DDR=0 releases it. */
static void clk_low(void) { PC_DDR |= CLK_PIN; }
static void clk_release(void) { PC_DDR &= (uint8_t)~CLK_PIN; }
static void dio_low(void) { PC_DDR |= DIO_PIN; }
static void dio_release(void) { PC_DDR &= (uint8_t)~DIO_PIN; }

static void tm_start(void)
{
    dio_release();
    clk_release();
    bit_delay();
    dio_low();
    bit_delay();
    clk_low();
}

static void tm_stop(void)
{
    clk_low();
    dio_low();
    bit_delay();
    clk_release();
    bit_delay();
    dio_release();
    bit_delay();
}

static uint8_t tm_write(uint8_t value)
{
    uint8_t i;
    uint8_t acknowledged;
    for (i = 0; i < 8; ++i) {
        clk_low();
        if (value & 1) {
            dio_release();
        } else {
            dio_low();
        }
        bit_delay();
        clk_release();
        bit_delay();
        value >>= 1;
    }
    clk_low();
    dio_release();
    bit_delay();
    clk_release();
    bit_delay();
    acknowledged = (PC_IDR & DIO_PIN) ? 0 : 1;
    clk_low();
    bit_delay();
    return acknowledged;
}

static void show_value(uint16_t value, uint8_t prefix)
{
    uint8_t data[4];
    uint8_t i;
    uint8_t ack = 0;
    uint8_t ack_bit = 0x04;
    display_value = value;
    for (i = 4; i != 0; --i) {
        data[i - 1] = segments[value % 10];
        value /= 10;
    }
    if (prefix) { data[0] = prefix; } /* >=1000 uses all four digits. */
    if (display_value == 10000 && !prefix) {
        /* Four digits: " 10.0", in thousands of STEP pulses/s. */
        data[0] = 0;
        data[1] = segments[1];
        data[2] = segments[0] | 0x80;
        data[3] = segments[0];
    }
    for (i = 0; i < 4; ++i) { display_segments[i] = data[i]; }
    dio_release();
    clk_release();
    bit_delay();
    tm_idle_lines = PC_IDR & (CLK_PIN | DIO_PIN);
    tm_start();
    if (tm_write(0x40)) { ack |= 0x01; } /* auto increment */
    tm_stop();
    tm_start();
    if (tm_write(0xC0)) { ack |= 0x02; } /* first digit */
    for (i = 0; i < 4; ++i) {
        if (tm_write(data[i])) { ack |= ack_bit; }
        ack_bit <<= 1;
    }
    tm_stop();
    tm_start();
    if (tm_write(0x8A)) { ack |= 0x40; } /* display on, brightness 2/7 */
    tm_stop();
    tm_ack_mask = ack;
    ++frame_count;
}

static void delay_ms(uint16_t duration)
{
    TIM4_CNTR = 0;
    TIM4_SR1 = 0;
    while (duration) {
        if (TIM4_SR1 & 1) {
            TIM4_SR1 = 0;
            --duration;
        }
    }
}

void main(void)
{
    uint8_t refresh = 0;
    uint8_t pressed;
    uint8_t speed_pressed;
    uint8_t speed_stable = BUTTON_SPEED;
    uint8_t mode = 0; /* 0=heater, 1=motor */
    uint8_t heater_changed;
    uint8_t mode_changed = 0;
    CLK_CKDIVR = 0x00; /* HSI 16 MHz, no divider */
    CLK_PCKENR1 |= 0xB0; /* TIM1, TIM2 and TIM4 clocks */
    heater_init();
    PC_DDR &= (uint8_t)~(CLK_PIN | DIO_PIN);
    PC_ODR &= (uint8_t)~(CLK_PIN | DIO_PIN);
    PC_CR1 &= (uint8_t)~(CLK_PIN | DIO_PIN);
    PC_CR2 &= (uint8_t)~(CLK_PIN | DIO_PIN);
    TIM4_CR1 = 0;
    TIM4_PSCR = 7;     /* 16 MHz / 128 = 125 kHz */
    TIM4_ARR = 124;    /* 125 ticks = 1 millisecond */
    TIM4_EGR = 1;
    TIM4_SR1 = 0;
    TIM4_CR1 = 1;

    __asm__("rim"); /* enable TIM1 update interrupts */
    show_value(heater.percent, 0x74); /* H000 */
    for (;;) {
        pressed = (uint8_t)~PC_IDR & BUTTON_ALL;
        buttons_raw = pressed;
        heater_changed = heater_control_poll(&heater, pressed, (uint8_t)(mode == 0));
        if (heater_changed) { heater_set_power(heater.percent); }

        if (mode == 1 && heater.event == BUTTON_PLUS && motor_speed_index < MOTOR_SPEED_MAX_INDEX) {
            motor_speed_set((uint8_t)(motor_speed_index + 1));
            mode_changed = 1;
        } else if (mode == 1 && heater.event == BUTTON_MINUS && motor_speed_index > 0) {
            motor_speed_set((uint8_t)(motor_speed_index - 1));
            mode_changed = 1;
        }

        speed_pressed = pressed & BUTTON_SPEED;
        if (speed_pressed != speed_candidate) {
            speed_candidate = speed_pressed;
            speed_ticks = 1;
        } else if (speed_ticks < 3) {
            ++speed_ticks;
        }
        if (speed_ticks == 3 && speed_stable != speed_pressed) {
            speed_stable = speed_pressed;
            if (speed_stable == 0) {
                speed_armed = 1;
            } else if (speed_armed) {
                speed_armed = 0;
                mode ^= 1;
                mode_changed = 1;
            }
        }

        if (mode_changed || heater_changed || ++refresh >= 10) {
            refresh = 0;
            if (mode == 0) {
                show_value(heater.percent, 0x74); /* H000..H100 */
            } else {
                show_value(motor_steps_per_second, motor_steps_per_second >= 1000 ? 0 : 0x50); /* r */
            }
        }
        mode_changed = 0;
        delay_ms(10);
    }
}
