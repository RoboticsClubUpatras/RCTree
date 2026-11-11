/*
 * User interface: maps touch pads to effect control.
 *
 *   mode pad (TS1, front)   next effect
 *   auto pad (TS2, back)    toggle auto mode (playlist), confirmed by a
 *                           green (on) / red (off) double flash
 *
 * CONFIG_RCTREE_TOUCH_SWAP_PADS swaps the two.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/logging/log.h>

#include <led_fx/led_fx.h>

#include "effects/fx_flash.h"
#include "touch.h"
#include "ui.h"

LOG_MODULE_REGISTER(ui, LOG_LEVEL_INF);

#define FLASH_MS 700

#define MODE_PAD (IS_ENABLED(CONFIG_RCTREE_TOUCH_SWAP_PADS) ? TOUCH_PAD_2 : TOUCH_PAD_1)

static void on_touch(enum touch_pad pad, bool pressed)
{
	if (!pressed || led_fx_is_paused()) {
		return;
	}

	if (pad == MODE_PAD) {
		led_fx_next();
		LOG_INF("touch %d: effect -> %s", pad + 1, led_fx_get(led_fx_current())->name);
	} else {
		bool on = !led_fx_get_autoplay();

		led_fx_set_autoplay(on);
		fx_flash_set_color(on ? LED_GREEN : LED_RED);
		led_fx_play_once("flash", FLASH_MS);
		LOG_INF("touch %d: auto mode %s", pad + 1, on ? "on" : "off");
	}
}

int ui_start(void)
{
	return touch_start(on_touch);
}
