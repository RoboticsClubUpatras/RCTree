/*
 * Helpers shared by the RCTree effects.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_FX_COMMON_H_
#define RCTREE_FX_COMMON_H_

#include <led_ctrl/led_ctrl.h>
#include <led_fx/led_fx.h>

#include "rctree_led_map.h"

/** azimuth in degrees -> 0..255 angle */
static inline uint8_t fx_az8(const struct led_pixel_info *p)
{
	return (uint8_t)((p->azimuth * 256U) / 360U);
}

/** shortest distance between two 0..255 angles (0..128) */
static inline uint8_t fx_angle_dist8(uint8_t a, uint8_t b)
{
	uint8_t d = a - b;

	return d > 128U ? (uint8_t)(256U - d) : d;
}

#define FX_FOREACH_PIXEL(_i, _p, _ctx)                                                             \
	for (size_t _i = 0; _i < (_ctx)->num_pixels; _i++)                                         \
		for (const struct led_pixel_info *_p = led_ctrl_pixel(_i); _p != NULL; _p = NULL)

#endif
