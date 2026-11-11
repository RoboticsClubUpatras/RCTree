/*
 * Small integer colour / math helpers for LED effects (no FPU needed).
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef LED_CTRL_LED_COLOR_H_
#define LED_CTRL_LED_COLOR_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

struct led_color {
	uint8_t r, g, b;
};

#define LED_RGB(_r, _g, _b) ((struct led_color){.r = (_r), .g = (_g), .b = (_b)})

#define LED_BLACK      LED_RGB(0, 0, 0)
#define LED_WHITE      LED_RGB(255, 255, 255)
#define LED_RED        LED_RGB(255, 0, 0)
#define LED_GREEN      LED_RGB(0, 255, 0)
#define LED_BLUE       LED_RGB(0, 0, 255)
#define LED_YELLOW     LED_RGB(255, 180, 0)
#define LED_CYAN       LED_RGB(0, 255, 255)
#define LED_MAGENTA    LED_RGB(255, 0, 255)
#define LED_WARM_WHITE LED_RGB(255, 150, 60)
#define LED_GOLD       LED_RGB(255, 120, 0)

/** a * s / 256 (s = 256 -> unchanged when passed as uint16_t) */
static inline uint8_t led_scale8(uint8_t a, uint8_t s)
{
	return (uint8_t)(((uint16_t)a * (uint16_t)(s + 1U)) >> 8);
}

static inline struct led_color led_color_scale(struct led_color c, uint8_t s)
{
	return LED_RGB(led_scale8(c.r, s), led_scale8(c.g, s), led_scale8(c.b, s));
}

/** Linear blend: amount 0 -> a, 255 -> b */
static inline struct led_color led_color_blend(struct led_color a, struct led_color b,
					       uint8_t amount)
{
	uint8_t inv = 255U - amount;

	return LED_RGB(led_scale8(a.r, inv) + led_scale8(b.r, amount),
		       led_scale8(a.g, inv) + led_scale8(b.g, amount),
		       led_scale8(a.b, inv) + led_scale8(b.b, amount));
}

static inline uint8_t led_qadd8(uint8_t a, uint8_t b)
{
	uint16_t s = (uint16_t)a + b;

	return s > 255U ? 255U : (uint8_t)s;
}

/** Saturating per-channel add */
static inline struct led_color led_color_add(struct led_color a, struct led_color b)
{
	return LED_RGB(led_qadd8(a.r, b.r), led_qadd8(a.g, b.g), led_qadd8(a.b, b.b));
}

/** HSV to RGB, all components 0..255 (hue wraps: 0 = red, 85 = green, 170 = blue) */
struct led_color led_hsv(uint8_t h, uint8_t s, uint8_t v);

/** sin over a full turn of 65536: returns -32767..32767 */
int16_t led_sin16(uint16_t angle);

static inline int16_t led_cos16(uint16_t angle)
{
	return led_sin16(angle + 16384U);
}

/** sin over a full turn of 256: returns 0..255 (128 = zero crossing) */
static inline uint8_t led_sin8(uint8_t theta)
{
	return (uint8_t)((led_sin16((uint16_t)theta << 8) + 32768) >> 8);
}

static inline uint8_t led_cos8(uint8_t theta)
{
	return led_sin8(theta + 64U);
}

/** Triangle wave 0..255..0 over 0..255 */
static inline uint8_t led_triwave8(uint8_t x)
{
	return (x & 0x80U) ? (uint8_t)(255U - ((x & 0x7FU) << 1)) : (uint8_t)(x << 1);
}

/** Fast pseudo random numbers (xorshift32, not for crypto) */
uint32_t led_random32(void);

static inline uint8_t led_random8(void)
{
	return (uint8_t)(led_random32() >> 24);
}

/** Random value in [lo, hi) */
static inline uint32_t led_random_range(uint32_t lo, uint32_t hi)
{
	return hi > lo ? lo + led_random32() % (hi - lo) : lo;
}

void led_random_seed(uint32_t seed);

#ifdef __cplusplus
}
#endif

#endif /* LED_CTRL_LED_COLOR_H_ */
