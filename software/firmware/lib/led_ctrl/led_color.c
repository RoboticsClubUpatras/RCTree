/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <led_ctrl/led_color.h>

/* sin(i * pi / 128) * 32767, i = 0..64 (quarter wave, 256 steps per turn) */
static const int16_t sin_q[65] = {
	0,     804,   1608,  2410,  3212,  4011,  4808,  5602,  6393,  7179,  7962,
	8739,  9512,  10278, 11039, 11793, 12539, 13279, 14010, 14732, 15446, 16151,
	16846, 17530, 18204, 18868, 19519, 20159, 20787, 21403, 22005, 22594, 23170,
	23731, 24279, 24811, 25329, 25832, 26319, 26790, 27245, 27683, 28105, 28510,
	28898, 29268, 29621, 29956, 30273, 30571, 30852, 31113, 31356, 31580, 31785,
	31971, 32137, 32285, 32412, 32521, 32609, 32678, 32728, 32757, 32767,
};

static int32_t sin_step(uint8_t i)
{
	/* i: 0..255, one turn */
	uint8_t q = i >> 6;
	uint8_t k = i & 0x3FU;
	int32_t v;

	switch (q) {
	case 0:
		v = sin_q[k];
		break;
	case 1:
		v = sin_q[64 - k];
		break;
	case 2:
		v = -sin_q[k];
		break;
	default:
		v = -sin_q[64 - k];
		break;
	}
	return v;
}

int16_t led_sin16(uint16_t angle)
{
	uint8_t i = angle >> 8;
	int32_t a = sin_step(i);
	int32_t b = sin_step((uint8_t)(i + 1U));
	int32_t frac = angle & 0xFFU;

	return (int16_t)(a + (((b - a) * frac) >> 8));
}

struct led_color led_hsv(uint8_t h, uint8_t s, uint8_t v)
{
	uint8_t region, rem, p, q, t;

	if (s == 0U) {
		return LED_RGB(v, v, v);
	}

	/* 6 regions of 43 (~256/6) */
	region = h / 43U;
	rem = (uint8_t)((h - region * 43U) * 6U);

	p = (uint8_t)((v * (255U - s)) >> 8);
	q = (uint8_t)((v * (255U - ((s * rem) >> 8))) >> 8);
	t = (uint8_t)((v * (255U - ((s * (255U - rem)) >> 8))) >> 8);

	switch (region) {
	case 0:
		return LED_RGB(v, t, p);
	case 1:
		return LED_RGB(q, v, p);
	case 2:
		return LED_RGB(p, v, t);
	case 3:
		return LED_RGB(p, q, v);
	case 4:
		return LED_RGB(t, p, v);
	default:
		return LED_RGB(v, p, q);
	}
}

static uint32_t rnd_state = 0x12345678U;

void led_random_seed(uint32_t seed)
{
	rnd_state = seed ? seed : 0x12345678U;
}

uint32_t led_random32(void)
{
	uint32_t x = rnd_state;

	x ^= x << 13;
	x ^= x >> 17;
	x ^= x << 5;
	rnd_state = x;
	return x;
}
