/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include <led_ctrl/led_ctrl.h>
#include <led_fx/led_fx.h>

#include "live.h"

LOG_MODULE_REGISTER(live, LOG_LEVEL_INF);

static atomic_t src;
static uint32_t frames;

static void show_fn(struct k_work *w)
{
	ARG_UNUSED(w);
	if (atomic_get(&src) != LIVE_NONE) {
		(void)led_ctrl_show();
		frames++;
	}
}

static void timeout_fn(struct k_work *w)
{
	ARG_UNUSED(w);
	LOG_INF("live %s timed out, back to effects", live_source_name());
	live_release();
}

static K_WORK_DEFINE(show_work, show_fn);
static K_WORK_DELAYABLE_DEFINE(timeout_work, timeout_fn);

void live_claim(enum live_src s, uint32_t timeout_ms)
{
	if (atomic_set(&src, s) != s) {
		if (!led_fx_is_paused()) {
			led_fx_pause();
		}
		LOG_INF("live control: %s", live_source_name());
	}
	if (timeout_ms) {
		k_work_reschedule(&timeout_work, K_MSEC(timeout_ms));
	} else {
		(void)k_work_cancel_delayable(&timeout_work);
	}
}

void live_release(void)
{
	(void)k_work_cancel_delayable(&timeout_work);
	if (atomic_set(&src, LIVE_NONE) != LIVE_NONE) {
		led_fx_resume();
	}
}

enum live_src live_source(void)
{
	return (enum live_src)atomic_get(&src);
}

const char *live_source_name(void)
{
	static const char *const names[] = {"none", "ctrl", "ddp"};

	return names[atomic_get(&src) % ARRAY_SIZE(names)];
}

void live_show(void)
{
	k_work_submit(&show_work);
}

uint32_t live_frames(void)
{
	return frames;
}
