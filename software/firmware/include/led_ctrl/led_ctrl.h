/*
 * led_ctrl - generic RGB pixel control on top of multi-channel LED drivers.
 *
 * Owns an RGB framebuffer of "pixels". Each pixel is mapped to three driver
 * channels (any controller, any channel) and carries its physical position,
 * so effects and remote protocols (USB, Wi-Fi, ...) can address LEDs either
 * by index or by geometry without knowing the hardware.
 *
 *   producers (effects, USB, Wi-Fi ...)
 *        |  led_ctrl_set()/fill()/...      8-bit sRGB per pixel
 *        v
 *   framebuffer --led_ctrl_show()--> colour correction -> global brightness
 *        -> gamma -> power limit -> per-controller PWM frames -> drivers
 *
 * All functions are thread safe.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef LED_CTRL_LED_CTRL_H_
#define LED_CTRL_LED_CTRL_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <zephyr/device.h>

#include <led_ctrl/led_color.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Hardware mapping and geometry of one RGB pixel.
 *
 * Geometry conventions (board specific frame, see the board's LED map):
 * positions in 0.1 mm, normal is a unit vector scaled to +-127.
 */
struct led_pixel_info {
	uint8_t ctrl;       /**< index into led_ctrl_config.outputs */
	uint8_t ch_r;       /**< driver channel of the red die */
	uint8_t ch_g;       /**< driver channel of the green die */
	uint8_t ch_b;       /**< driver channel of the blue die */
	int16_t x, y, z;    /**< position [0.1 mm] */
	int8_t nx, ny, nz;  /**< emission direction, +-127 */
	uint8_t height;     /**< normalised height: 0 = lowest LED, 255 = highest */
	uint16_t azimuth;   /**< direction the LED lights around the vertical axis, deg */
	uint8_t tier;       /**< horizontal layer, 0 = top */
	uint8_t group;      /**< board specific grouping (e.g. blade / section) */
	const char *name;   /**< e.g. "MAIN_LED1" */
};

/**
 * @brief One LED driver device as seen by led_ctrl.
 *
 * Kept as a tiny vtable so other driver types (or a remote/virtual output)
 * can be added later without touching led_ctrl.
 */
struct led_ctrl_output {
	const struct device *dev;
	const char *name;
	uint8_t num_channels;
	uint16_t max_value; /**< full-scale value accepted by write() */
	/** write @p count values starting at @p start (values 0..max_value) */
	int (*write)(const struct device *dev, uint8_t start, uint8_t count,
		     const uint16_t *values);
	/** full-scale current of a channel [uA], for power limiting; may be NULL */
	uint32_t (*channel_max_ua)(const struct device *dev, uint8_t channel);
	/**
	 * optional: false while the hardware is absent (unplugged). led_ctrl
	 * keeps calling write() so the driver can re-probe it, and resends the
	 * complete frame once it is back. NULL = always present.
	 */
	bool (*is_present)(const struct device *dev);
};

struct led_ctrl_config {
	const struct led_pixel_info *pixels;
	size_t num_pixels;
	const struct led_ctrl_output *outputs;
	size_t num_outputs;
};

/** Runtime statistics, for diagnostics */
struct led_ctrl_stats {
	uint32_t frames;           /**< led_ctrl_show() calls */
	uint32_t writes;           /**< controller frame writes */
	uint32_t write_errors;
	uint32_t est_current_ma;   /**< estimated LED current of the last frame */
	uint32_t raw_current_ma;   /**< before power limiting */
	uint16_t power_scale;      /**< applied scale of last frame, 0..1024 */
	uint8_t outputs_ready;     /**< bitmask of outputs currently online */
};

/**
 * @brief Initialise with a pixel map.
 *
 * Never blocks on missing hardware: outputs that are absent stay dark and
 * are picked up when they appear (see led_ctrl_output.is_present).
 *
 * @retval 0 ok, -EINVAL config too large for the CONFIG_LED_CTRL_MAX_* limits
 */
int led_ctrl_init(const struct led_ctrl_config *cfg);

size_t led_ctrl_num_pixels(void);
const struct led_pixel_info *led_ctrl_pixel(size_t idx);
/** true if the output answered its last write */
bool led_ctrl_output_ready(size_t output);
/** bitmask of outputs currently online */
uint8_t led_ctrl_outputs_online(void);

/* ---- framebuffer -------------------------------------------------------- */

void led_ctrl_set(size_t idx, struct led_color c);
struct led_color led_ctrl_get(size_t idx);
void led_ctrl_set_range(size_t start, size_t count, const struct led_color *c);
void led_ctrl_fill(struct led_color c);
void led_ctrl_clear(void);
/** Multiply every pixel by @p scale/256 (fade towards black) */
void led_ctrl_fade_all(uint8_t scale);

/**
 * @brief Push the framebuffer to the hardware.
 *
 * Only controllers whose PWM data changed are written.
 * @retval 0 or the last bus error
 */
int led_ctrl_show(void);

/* ---- output processing ---------------------------------------------------- */

/** Global brightness 0..255 (applied linearly after gamma) */
void led_ctrl_set_brightness(uint8_t brightness);
uint8_t led_ctrl_get_brightness(void);

/** Per-colour scale 0..255 for white balance, applied in linear space */
void led_ctrl_set_color_correction(uint8_t r, uint8_t g, uint8_t b);
void led_ctrl_get_color_correction(uint8_t rgb[3]);

/** Total LED current budget in mA, 0 = unlimited */
void led_ctrl_set_power_limit(uint32_t ma);
uint32_t led_ctrl_get_power_limit(void);

void led_ctrl_get_stats(struct led_ctrl_stats *stats);

#ifdef __cplusplus
}
#endif

#endif /* LED_CTRL_LED_CTRL_H_ */
