/*
 * MTCH102 touch pads with DAC sensitivity calibration. See touch.h.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>

#include <zephyr/device.h>
#include <zephyr/drivers/dac.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/input/input.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>

#include "touch.h"

LOG_MODULE_REGISTER(touch, LOG_LEVEL_INF);

#define DAC_CHANNEL 2    /* DAC1_OUT2 = PA5 -> R15 -> MTSA */
#define DAC_MAX     4095 /* 12 bit, full scale = VDDA */
#define VDDA_MV     3300

#define STEP         CONFIG_RCTREE_TOUCH_CAL_STEP
#define COARSE       (4 * STEP)
#define SETTLE_MS    CONFIG_RCTREE_TOUCH_CAL_SETTLE_MS
#define WINDOW_MS    CONFIG_RCTREE_TOUCH_CAL_WINDOW_MS
#define MARGIN_STEPS CONFIG_RCTREE_TOUCH_CAL_MARGIN_STEPS
#define VERIFY_MS    CONFIG_RCTREE_TOUCH_CAL_VERIFY_MS
#define STUCK_MS     CONFIG_RCTREE_TOUCH_STUCK_MS

static const struct device *const dac = DEVICE_DT_GET(DT_NODELABEL(dac1));
static const struct gpio_dt_spec pads[TOUCH_PAD_COUNT] = {
	[TOUCH_PAD_1] = GPIO_DT_SPEC_GET(DT_NODELABEL(touch1), gpios),
	[TOUCH_PAD_2] = GPIO_DT_SPEC_GET(DT_NODELABEL(touch2), gpios),
};

struct touch_evt {
	uint8_t pad;
	uint8_t pressed;
};

K_MSGQ_DEFINE(evt_q, sizeof(struct touch_evt), 8, 1);
static K_SEM_DEFINE(recal_sem, 0, 1);
static K_THREAD_STACK_DEFINE(touch_stack, 1024);
static struct k_thread touch_thread;

static touch_handler_t handler;
static atomic_t ready;
static int level = DAC_MAX;

/* ---- low level ----------------------------------------------------------- */

static void set_level(int code)
{
	level = CLAMP(code, 0, DAC_MAX);
	(void)dac_write_value(dac, DAC_CHANNEL, level);
}

static uint32_t code_to_mv(int code)
{
	return (uint32_t)code * VDDA_MV / DAC_MAX;
}

uint32_t touch_sensitivity_mv(void)
{
	return code_to_mv(level);
}

bool touch_ready(void)
{
	return atomic_get(&ready) != 0;
}

static bool any_active(void)
{
	for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
		if (gpio_pin_get_dt(&pads[i]) > 0) {
			return true;
		}
	}
	return false;
}

/* true if any pad reads active at any time within window_ms */
static bool active_within(uint32_t window_ms)
{
	int64_t end = k_uptime_get() + window_ms;

	while (k_uptime_get() < end) {
		if (any_active()) {
			return true;
		}
		k_msleep(2);
	}
	return false;
}

static bool wait_released(uint32_t timeout_ms)
{
	int64_t end = k_uptime_get() + timeout_ms;

	while (any_active()) {
		if (k_uptime_get() >= end) {
			return false;
		}
		k_msleep(5);
	}
	return true;
}

/* ---- calibration --------------------------------------------------------- */

/*
 * Does a pad fire on its own at this sensitivity? A hit is re-tested after
 * stepping back out, so a passing hand during boot is not taken as noise.
 */
static bool is_noisy(int code)
{
	set_level(code);
	k_msleep(SETTLE_MS);
	if (!active_within(WINDOW_MS)) {
		return false;
	}

	set_level(code + 2 * STEP);
	(void)wait_released(2000);
	k_msleep(SETTLE_MS);

	set_level(code);
	k_msleep(SETTLE_MS);
	return active_within(3 * WINDOW_MS);
}

/* Scan from `from` down to `to` (inclusive, clamped to 0); first noisy code or -1 */
static int first_noisy(int from, int to, int step)
{
	to = MAX(to, 0);
	for (int c = from; c >= to; c -= step) {
		if (is_noisy(c)) {
			return c;
		}
		if (c > to && c - step < to) {
			c = to + step; /* make sure `to` itself is tested */
		}
	}
	return -1;
}

static int calibrate(void)
{
	int noise = -1;
	int final;
	int64_t t0 = k_uptime_get();

	atomic_set(&ready, 0);

	set_level(DAC_MAX);
	k_msleep(SETTLE_MS);
	if (!wait_released(3000)) {
		LOG_ERR("pad active even at lowest sensitivity (%u mV), touch disabled",
			code_to_mv(DAC_MAX));
		return -EIO;
	}

	/* least -> most sensitive until the first self-trigger: coarse, then fine */
	noise = first_noisy(DAC_MAX - COARSE, 0, COARSE);
	if (noise >= 0) {
		int fine = first_noisy(MIN(noise + COARSE - STEP, DAC_MAX), noise + STEP, STEP);

		if (fine >= 0) {
			noise = fine;
		}
	}

	final = (noise >= 0 ? noise : 0) + MARGIN_STEPS * STEP;
	final = MIN(final, DAC_MAX);

	/* the chosen level must stay quiet for VERIFY_MS, else back off */
	for (int tries = 0; tries < 8; tries++) {
		set_level(final);
		(void)wait_released(3000);
		k_msleep(SETTLE_MS);
		if (!active_within(VERIFY_MS)) {
			break;
		}
		LOG_WRN("not quiet at %u mV, backing off", code_to_mv(final));
		final = MIN(final + STEP, DAC_MAX);
	}

	if (noise >= 0) {
		LOG_INF("calibrated: noise at %u mV, set %u mV (%u ms)", code_to_mv(noise),
			code_to_mv(level), (uint32_t)(k_uptime_get() - t0));
	} else {
		LOG_INF("calibrated: quiet down to 0 mV, set %u mV (%u ms)", code_to_mv(level),
			(uint32_t)(k_uptime_get() - t0));
	}
	return 0;
}

void touch_recalibrate(void)
{
	k_sem_give(&recal_sem);
}

/* ---- events -------------------------------------------------------------- */

static void input_cb(struct input_event *evt, void *user_data)
{
	struct touch_evt e;

	ARG_UNUSED(user_data);
	if (evt->type != INPUT_EV_KEY || !touch_ready()) {
		return;
	}
	if (evt->code == INPUT_KEY_1) {
		e.pad = TOUCH_PAD_1;
	} else if (evt->code == INPUT_KEY_2) {
		e.pad = TOUCH_PAD_2;
	} else {
		return;
	}
	e.pressed = evt->value ? 1 : 0;
	(void)k_msgq_put(&evt_q, &e, K_NO_WAIT);
}

INPUT_CALLBACK_DEFINE(DEVICE_DT_GET(DT_NODELABEL(touch_keys)), input_cb, NULL);

/* Deliver events until a recalibration is requested */
static void run_events(void)
{
	int64_t pressed_since[TOUCH_PAD_COUNT] = {0};

	while (k_sem_take(&recal_sem, K_NO_WAIT) != 0) {
		struct touch_evt e;

		if (k_msgq_get(&evt_q, &e, K_MSEC(200)) == 0) {
			pressed_since[e.pad] = e.pressed ? k_uptime_get() : 0;
			if (handler != NULL) {
				handler((enum touch_pad)e.pad, e.pressed);
			}
		}

		/* a "press" this long is a false trigger: lower the sensitivity */
		for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
			if (pressed_since[i] && k_uptime_get() - pressed_since[i] >= STUCK_MS) {
				set_level(level + STEP);
				LOG_WRN("pad %d held %d ms, assuming false trigger: sensitivity -> %u mV",
					i + 1, STUCK_MS, code_to_mv(level));
				pressed_since[i] = k_uptime_get();
			}
		}
	}
}

static void touch_thread_fn(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	while (true) {
		if (calibrate() < 0) {
			k_sem_take(&recal_sem, K_FOREVER);
			continue;
		}
		k_msgq_purge(&evt_q);
		atomic_set(&ready, 1);
		run_events();
		LOG_INF("recalibrating");
	}
}

int touch_start(touch_handler_t h)
{
	const struct dac_channel_cfg cfg = {
		.channel_id = DAC_CHANNEL,
		.resolution = 12,
		/* unbuffered: full 0..VDDA range; MTSA is a high-impedance input */
		.buffered = false,
	};
	int ret;

	if (!device_is_ready(dac)) {
		LOG_ERR("DAC not ready");
		return -ENODEV;
	}
	for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
		if (!gpio_is_ready_dt(&pads[i])) {
			return -ENODEV;
		}
	}
	ret = dac_channel_setup(dac, &cfg);
	if (ret < 0) {
		LOG_ERR("DAC setup failed (%d)", ret);
		return ret;
	}
	set_level(DAC_MAX);

	handler = h;
	k_thread_create(&touch_thread, touch_stack, K_THREAD_STACK_SIZEOF(touch_stack),
			touch_thread_fn, NULL, NULL, NULL, CONFIG_RCTREE_TOUCH_THREAD_PRIORITY, 0,
			K_NO_WAIT);
	k_thread_name_set(&touch_thread, "touch");
	return 0;
}
