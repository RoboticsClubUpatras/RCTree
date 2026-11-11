/*
 * Lighthouse: a beam rotating around the tree, hue drifting slowly.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define TURN_MS 1600U
#define WIDTH   56U /* half width of the beam, 256 = full turn */

static void render(struct led_fx_ctx *ctx)
{
	uint8_t beam = (uint8_t)((ctx->t_ms % TURN_MS) * 256U / TURN_MS);
	uint8_t hue = (uint8_t)(ctx->t_ms / 60U);

	FX_FOREACH_PIXEL(i, p, ctx) {
		/* lower tiers lag a little -> slight spiral */
		uint8_t d = fx_angle_dist8(fx_az8(p) + p->tier * 10U, beam);
		uint8_t lvl = d < WIDTH ? (uint8_t)(255U - (d * 255U) / WIDTH) : 0U;

		lvl = led_scale8(lvl, lvl); /* sharper beam */
		led_ctrl_set(i, led_color_add(led_hsv(hue + p->height / 3U, 255, lvl),
					      LED_RGB(0, 6, 0)));
	}
}

LED_FX_DEFINE(fx_30_spin, "spin", NULL, render, NULL, 0, false);
