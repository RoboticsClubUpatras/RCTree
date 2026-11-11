/*
 * Twinkle: dim green tree, random warm sparkles that fade out.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <string.h>

#include "fx_common.h"

#define SPARKS_PER_S 9U
#define FADE_PER_S   500U

struct twinkle_state {
	uint16_t level[CONFIG_LED_CTRL_MAX_PIXELS]; /* 0..255 << 4 */
	struct led_color col[CONFIG_LED_CTRL_MAX_PIXELS];
	uint32_t spawn_acc;
};

static struct twinkle_state st;

static void start(struct led_fx_ctx *ctx)
{
	struct twinkle_state *s = ctx->state;

	memset(s, 0, sizeof(*s));
}

static void render(struct led_fx_ctx *ctx)
{
	static const struct led_color pal[] = {LED_WARM_WHITE, LED_GOLD, LED_RED,
					       LED_RGB(255, 255, 255), LED_RGB(80, 120, 255)};
	struct twinkle_state *s = ctx->state;
	uint32_t fade = (ctx->dt_ms * FADE_PER_S * 16U) / 1000U;

	s->spawn_acc += ctx->dt_ms * SPARKS_PER_S;
	while (s->spawn_acc >= 1000U) {
		size_t i = led_random_range(0, ctx->num_pixels);

		s->spawn_acc -= 1000U;
		s->level[i] = 255U << 4;
		s->col[i] = pal[led_random_range(0, ARRAY_SIZE(pal))];
	}

	for (size_t i = 0; i < ctx->num_pixels; i++) {
		struct led_color c = led_color_scale(s->col[i], s->level[i] >> 4);

		led_ctrl_set(i, led_color_add(LED_RGB(0, 28, 2), c));
		s->level[i] = s->level[i] > fade ? s->level[i] - fade : 0U;
	}
}

LED_FX_DEFINE(fx_40_twinkle, "twinkle", start, render, &st, 0, false);
