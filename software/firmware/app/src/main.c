/*
 * RCTree firmware entry point.
 *
 * Module overview:
 *   heartbeat.c         status LED, timer driven, starts before main()
 *   leds.c              LED map + IS31FL3246 devices -> led_ctrl
 *   effects/ *.c        LED effects, self-registering with led_fx
 *   lib/led_ctrl        generic pixel framebuffer / gamma / power limit
 *   lib/led_fx          effect engine thread + playlist
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include <led_ctrl/led_ctrl.h>
#include <led_fx/led_fx.h>

#include "buzzer.h"
#include "diag.h"
#include "sensors.h"
#include "heartbeat.h"
#include "leds.h"
#include "touch.h"
#include "ui.h"
#include "scene_store.h"
#include "usb_net.h"

LOG_MODULE_REGISTER(main, LOG_LEVEL_INF);

int main(void)
{
	struct led_ctrl_stats st;
	int ret;

	LOG_INF("RCTree firmware, %u LEDs on %u controllers", RCTREE_LED_COUNT,
		RCTREE_LED_CTRL_COUNT);

	led_random_seed(k_cycle_get_32());

	if (IS_ENABLED(CONFIG_RCTREE_I2C_SCAN)) {
		diag_i2c_scan();
	}

	/* never blocks on missing boards; they are picked up when plugged in */
	ret = rctree_leds_init();
	if (ret == -ENODEV) {
		LOG_WRN("not all LED controllers online, running with what is there");
	} else if (ret < 0) {
		LOG_ERR("LED init failed (%d)", ret);
		heartbeat_set_fault(true);
		return ret;
	}

	/* a slow candy cane; other effects come from the app (or touch pads) */
	if (led_fx_select_name(CONFIG_RCTREE_DEFAULT_EFFECT) < 0) {
		LOG_WRN("default effect '%s' not found", CONFIG_RCTREE_DEFAULT_EFFECT);
	}
	if (IS_ENABLED(CONFIG_RCTREE_BOOT_IDENTIFY)) {
		led_fx_play_once("identify", CONFIG_RCTREE_IDENTIFY_MS);
	}
	led_fx_start();

	/* a scene saved from the app replaces the defaults above */
	if (IS_ENABLED(CONFIG_RCTREE_USB_NET)) {
		scene_store_apply_saved();
	}

	if (buzzer_init() < 0) {
		LOG_ERR("buzzer init failed");
	} else if (IS_ENABLED(CONFIG_RCTREE_BOOT_JINGLE)) {
		/* "Jingle Bells" (traditional), one octave up: closer to the
		 * transducer's resonance, so it is clearly audible */
		(void)buzzer_notes("1319:180,0:40,1319:180,0:40,1319:400,0:60,"
				   "1319:180,0:40,1319:180,0:40,1319:400,0:60,"
				   "1319:180,0:40,1568:180,0:40,1047:270,0:20,1175:90,0:20,"
				   "1319:600");
	}
	(void)sensors_init();

	if (IS_ENABLED(CONFIG_RCTREE_USB_NET)) {
		ret = usb_net_start();
		if (ret < 0) {
			LOG_ERR("USB network start failed (%d)", ret);
		}
	}

	if (IS_ENABLED(CONFIG_RCTREE_TOUCH)) {
		/* calibrates in the background while identify runs */
		ret = ui_start();
		if (ret < 0) {
			LOG_ERR("touch start failed (%d)", ret);
		}
	}

	for (uint32_t n = 0;; n++) {
		/* double-flash the status LED while a controller is missing */
		heartbeat_set_fault(!rctree_leds_all_online());

		if (n % 10U == 0U) {
			led_ctrl_get_stats(&st);
			LOG_INF("fx=%s auto=%d frames=%u err=%u I=%u mA (raw %u mA) online=0x%x "
				"touch=%s %u mV",
				led_fx_get(led_fx_current())->name, led_fx_get_autoplay(),
				st.frames, st.write_errors, st.est_current_ma, st.raw_current_ma,
				st.outputs_ready,
				IS_ENABLED(CONFIG_RCTREE_TOUCH) && touch_ready() ? "ready" : "off",
				IS_ENABLED(CONFIG_RCTREE_TOUCH) ? touch_sensitivity_mv() : 0);
		}
		k_sleep(K_SECONDS(1));
	}
	return 0;
}
