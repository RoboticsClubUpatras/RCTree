/*
 * Capacitive touch pads TS1 / TS2 via the MTCH102 (IC4).
 *
 * The MTCH102 reports each pad on an active-low output (MTO0 -> PB8,
 * MTO1 -> PB7, read through gpio-keys / the input subsystem). Its
 * sensitivity is set by the voltage on MTSA, driven by DAC1_OUT2 (PA5):
 * 3.3 V = least sensitive, 0 V = most sensitive.
 *
 * At boot the DAC is swept from least to most sensitive until a pad fires
 * on its own (confirmed twice, so a finger during boot is not mistaken for
 * noise); the final setting is that noise level plus a margin, verified
 * quiet. A pad held for longer than CONFIG_RCTREE_TOUCH_STUCK_MS is treated
 * as a false trigger and the sensitivity is backed off one step.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_TOUCH_H_
#define RCTREE_TOUCH_H_

#include <stdbool.h>
#include <stdint.h>

enum touch_pad {
	TOUCH_PAD_1 = 0, /* TS1, front, MTI0 -> MTO0 */
	TOUCH_PAD_2 = 1, /* TS2, back,  MTI1 -> MTO1 */
	TOUCH_PAD_COUNT,
};

/** Called from the touch thread on every accepted press / release */
typedef void (*touch_handler_t)(enum touch_pad pad, bool pressed);

/** Start calibration and event handling (own thread). */
int touch_start(touch_handler_t handler);

/** true once calibration finished and touches are delivered */
bool touch_ready(void);

/** Current MTSA voltage in mV */
uint32_t touch_sensitivity_mv(void);

/** Re-run the calibration (e.g. after the environment changed) */
void touch_recalibrate(void);

#endif
