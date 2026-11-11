/*
 * Board glue: binds the generated RCTree LED map to the three IS31FL3246
 * devices and initialises led_ctrl.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_LEDS_H_
#define RCTREE_LEDS_H_

#include <stdbool.h>
#include "rctree_led_map.h"

/**
 * @return 0 if all controllers respond, -ENODEV if some are missing (not
 *         fatal: missing ones are picked up when they appear), other < 0 on
 *         configuration errors.
 */
int rctree_leds_init(void);

/** All LEDs full white at the driver's full-scale current (R_ISET, GCC) [mA] */
uint32_t rctree_leds_hw_max_ma(void);

/** true while all three LED controllers are online */
bool rctree_leds_all_online(void);

#endif
