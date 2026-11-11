/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>

#include <zephyr/device.h>
#include <zephyr/logging/log.h>

#include <drivers/led/is31fl3246.h>
#include <led_ctrl/led_ctrl.h>

#include "leds.h"

LOG_MODULE_REGISTER(leds, LOG_LEVEL_INF);

#define IS31_OUTPUT(_label, _name)                                                                 \
	{                                                                                          \
		.dev = DEVICE_DT_GET(DT_NODELABEL(_label)),                                        \
		.name = (_name),                                                                   \
		.num_channels = IS31FL3246_CHANNELS,                                               \
		.max_value = IS31FL3246_PWM_MAX,                                                   \
		.write = is31fl3246_write_pwm,                                                     \
		.channel_max_ua = is31fl3246_channel_max_ua,                                       \
		.is_present = is31fl3246_is_present,                                               \
	}

/* order = enum rctree_led_ctrl (generated from the PCB) */
static const struct led_ctrl_output outputs[RCTREE_LED_CTRL_COUNT] = {
	[RCTREE_CTRL_MAIN] = IS31_OUTPUT(led_drv_main, "main"),
	[RCTREE_CTRL_RIGHT] = IS31_OUTPUT(led_drv_right, "right half"),
	[RCTREE_CTRL_LEFT] = IS31_OUTPUT(led_drv_left, "left half"),
};

static const struct led_ctrl_config config = {
	.pixels = rctree_led_map,
	.num_pixels = RCTREE_LED_COUNT,
	.outputs = outputs,
	.num_outputs = RCTREE_LED_CTRL_COUNT,
};

int rctree_leds_init(void)
{
	int ret = led_ctrl_init(&config);

	if (ret < 0) {
		LOG_ERR("led_ctrl init failed (%d)", ret);
		return ret;
	}
	return rctree_leds_all_online() ? 0 : -ENODEV;
}

bool rctree_leds_all_online(void)
{
	return led_ctrl_outputs_online() == BIT_MASK(RCTREE_LED_CTRL_COUNT);
}

uint32_t rctree_leds_hw_max_ma(void)
{
	uint64_t ua = 0;

	for (size_t i = 0; i < RCTREE_LED_COUNT; i++) {
		const struct led_pixel_info *p = &rctree_led_map[i];
		const struct led_ctrl_output *o = &outputs[p->ctrl];

		ua += o->channel_max_ua(o->dev, p->ch_r) + o->channel_max_ua(o->dev, p->ch_g) +
		      o->channel_max_ua(o->dev, p->ch_b);
	}
	return (uint32_t)(ua / 1000U);
}
