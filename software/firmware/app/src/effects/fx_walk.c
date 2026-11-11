/*
 * Walk: one LED at a time in white, in pixel index order (top first), the
 * same walk the boot identify sequence ends with. Speed follows the global
 * speed setting (100 % = 8 LEDs per second).
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"

#define STEP_MS 120U

static void render(struct led_fx_ctx *ctx)
{
	size_t on = (ctx->t_ms / STEP_MS) % ctx->num_pixels;

	FX_FOREACH_PIXEL(i, p, ctx) {
		ARG_UNUSED(p);
		led_ctrl_set(i, i == on ? LED_WHITE : LED_BLACK);
	}
}

LED_FX_DEFINE(fx_70_walk, "walk", NULL, render, NULL, 0, false);
