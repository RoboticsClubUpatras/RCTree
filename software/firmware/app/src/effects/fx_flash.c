/*
 * Flash (hidden): whole tree double-pulses in one colour. Used as a short
 * confirmation via led_fx_play_once("flash", ~700 ms).
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include "fx_common.h"
#include "fx_flash.h"

#define PULSE_MS 250U
#define GAP_MS   100U

static struct led_color flash_col = LED_WHITE;

void fx_flash_set_color(struct led_color c)
{
	flash_col = c;
}

static uint8_t pulse(uint32_t t, uint32_t start)
{
	if (t < start || t >= start + PULSE_MS) {
		return 0;
	}
	return led_triwave8((uint8_t)(((t - start) * 255U) / PULSE_MS));
}

static void render(struct led_fx_ctx *ctx)
{
	uint8_t lvl = MAX(pulse(ctx->t_ms, 0), pulse(ctx->t_ms, PULSE_MS + GAP_MS));

	led_ctrl_fill(led_color_scale(flash_col, lvl));
}

LED_FX_DEFINE(fx_90_flash, "flash", NULL, render, NULL, 0, true);
