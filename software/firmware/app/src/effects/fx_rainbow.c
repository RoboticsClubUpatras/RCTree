/*
 * Rainbow rising up the tree; slightly twisted by the azimuth.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

static void render(struct led_fx_ctx *ctx)
{
	uint8_t shift = (uint8_t)(ctx->t_ms / 12U);

	FX_FOREACH_PIXEL(i, p, ctx) {
		uint8_t hue = (uint8_t)(p->height + fx_az8(p) / 4U - shift);

		led_ctrl_set(i, led_hsv(hue, 240, 255));
	}
}

LED_FX_DEFINE(fx_20_rainbow, "rainbow", NULL, render, NULL, 0, false);
