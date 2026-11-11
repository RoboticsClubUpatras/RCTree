/*
 * Cascade: the tiers flash one after the other from the top down, each
 * flash fading out, colour changing every round (red, green, gold, white).
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define STEP_MS  220U
#define FADE_MS  700U
#define ROUND_MS (STEP_MS * (RCTREE_LED_TIER_COUNT + 2U))

static void render(struct led_fx_ctx *ctx)
{
	static const struct led_color pal[] = {LED_RED, LED_GREEN, LED_GOLD, LED_WARM_WHITE};
	uint32_t round = ctx->t_ms / ROUND_MS;
	int32_t in_round = (int32_t)(ctx->t_ms % ROUND_MS);

	FX_FOREACH_PIXEL(i, p, ctx) {
		int32_t since = in_round - (int32_t)(p->tier * STEP_MS);
		struct led_color col = pal[round % ARRAY_SIZE(pal)];

		if (since < 0) {
			/* tail of the previous round */
			since += ROUND_MS;
			col = pal[(round + ARRAY_SIZE(pal) - 1U) % ARRAY_SIZE(pal)];
		}
		uint8_t lvl = since < (int32_t)FADE_MS ? 255U - (since * 255) / FADE_MS : 0U;

		led_ctrl_set(i, led_color_scale(col, lvl));
	}
}

LED_FX_DEFINE(fx_10_cascade, "cascade", NULL, render, NULL, 0, false);
