/*
 * Candy cane: red / white stripes spiralling slowly around and up the tree
 * (the effect the tree shows after power-up).
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define TURN_MS 6000U /* one turn of the stripes */

static void render(struct led_fx_ctx *ctx)
{
	uint8_t rot = (uint8_t)((ctx->t_ms % TURN_MS) * 256U / TURN_MS);

	FX_FOREACH_PIXEL(i, p, ctx) {
		uint8_t phase = (uint8_t)(fx_az8(p) + p->height - rot);
		uint8_t m = led_sin8(phase);

		m = led_scale8(m, m);
		led_ctrl_set(i, led_color_blend(LED_RGB(255, 255, 255), LED_RED, m));
	}
}

LED_FX_DEFINE(fx_50_candy, "candy", NULL, render, NULL, 0, false);
