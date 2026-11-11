/*
 * Breathe: quadrants alternate red / green and breathe in a wave running
 * down the tree; colours swap every breath.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define BREATH_MS 3000U

static void render(struct led_fx_ctx *ctx)
{
	uint32_t n = ctx->t_ms / BREATH_MS;
	uint8_t base = (uint8_t)((ctx->t_ms % BREATH_MS) * 256U / BREATH_MS);

	FX_FOREACH_PIXEL(i, p, ctx) {
		bool red = (((p->azimuth / 90U) + n) & 1U) != 0U;
		uint8_t v = led_sin8(base + p->tier * 24U - 64U);

		led_ctrl_set(i, led_color_scale(red ? LED_RED : LED_GREEN, led_scale8(v, v)));
	}
}

LED_FX_DEFINE(fx_60_breathe, "breathe", NULL, render, NULL, 0, false);
