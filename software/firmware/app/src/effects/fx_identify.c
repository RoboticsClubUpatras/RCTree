/*
 * Identify / geometry check (hidden, played at boot).
 *
 *  phase 0  boards:      MAIN red, RIGHT half green, LEFT half blue
 *  phase 1  directions:  facing +Y (towards a viewer at the main front) cyan,
 *                        facing +X (to the viewer's right) yellow, rest off
 *  phase 2  tiers:       top white, then red, green, blue downwards
 *  phase 3+ walk:        one pixel at a time in index order (top first)
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define PHASE_MS 2500U
#define WALK_MS  120U

static void render(struct led_fx_ctx *ctx)
{
	static const struct led_color board_col[RCTREE_LED_CTRL_COUNT] = {
		[RCTREE_CTRL_MAIN] = LED_RED,
		[RCTREE_CTRL_RIGHT] = LED_GREEN,
		[RCTREE_CTRL_LEFT] = LED_BLUE,
	};
	static const struct led_color tier_col[] = {LED_WHITE, LED_RED, LED_GREEN, LED_BLUE};
	uint32_t phase = ctx->t_ms / PHASE_MS;
	size_t walk = ((ctx->t_ms - 3U * PHASE_MS) / WALK_MS) % ctx->num_pixels;

	FX_FOREACH_PIXEL(i, p, ctx) {
		struct led_color c = LED_BLACK;

		switch (phase) {
		case 0:
			c = board_col[p->ctrl];
			break;
		case 1:
			if (p->ny > 0) {
				c = LED_CYAN;
			} else if (p->nx > 0) {
				c = LED_YELLOW;
			}
			break;
		case 2:
			c = tier_col[p->tier % ARRAY_SIZE(tier_col)];
			break;
		default:
			c = (i == walk) ? LED_WHITE : LED_BLACK;
			break;
		}
		led_ctrl_set(i, c);
	}
}

LED_FX_DEFINE(fx_00_identify, "identify", NULL, render, NULL, 0, true);
