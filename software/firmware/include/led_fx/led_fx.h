/*
 * led_fx - effect engine on top of led_ctrl.
 *
 * Effects register themselves with LED_FX_DEFINE() from any source file;
 * the engine runs them in its own thread at a fixed frame rate and can
 * auto-cycle through all non-hidden effects (playlist).
 *
 * Other modules (USB, Wi-Fi, buttons ...) control it with led_fx_select(),
 * led_fx_next(), ... or take over the framebuffer completely with
 * led_fx_pause() and write pixels through led_ctrl directly.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef LED_FX_LED_FX_H_
#define LED_FX_LED_FX_H_

#include <stdbool.h>
#include <stdint.h>
#include <zephyr/sys/iterable_sections.h>

#include <led_ctrl/led_color.h>
#include <led_ctrl/led_ctrl.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Per-run context passed to effects */
struct led_fx_ctx {
	uint32_t t_ms;      /**< time since the effect started (speed scaled) */
	uint32_t dt_ms;     /**< time since the previous frame (speed scaled) */
	uint32_t frame;     /**< frame number since the effect started */
	size_t num_pixels;
	void *state;        /**< effect private state (LED_FX_DEFINE state) */
};

struct led_fx_effect {
	const char *name;
	/** optional: called once when the effect is selected */
	void (*start)(struct led_fx_ctx *ctx);
	/** draw one frame into the led_ctrl framebuffer */
	void (*render)(struct led_fx_ctx *ctx);
	void *state;
	/** playlist duration in ms, 0 = CONFIG_LED_FX_AUTOPLAY_MS */
	uint32_t duration_ms;
	/** not part of the playlist (e.g. test / identify effects) */
	bool hidden;
};

/**
 * @brief Register an effect.
 *
 * @param _id       C identifier, also sets the playlist order (sorted by id)
 * @param _name     display name, used by led_fx_select_name()
 * @param _start    start callback or NULL
 * @param _render   render callback
 * @param _state    pointer to private state or NULL
 * @param _dur      playlist duration [ms], 0 = default
 * @param _hidden   exclude from the playlist
 */
#define LED_FX_DEFINE(_id, _name, _start, _render, _state, _dur, _hidden)                          \
	STRUCT_SECTION_ITERABLE(led_fx_effect, _id) = {                                            \
		.name = (_name),                                                                   \
		.start = (_start),                                                                 \
		.render = (_render),                                                               \
		.state = (_state),                                                                 \
		.duration_ms = (_dur),                                                             \
		.hidden = (_hidden),                                                               \
	}

/** Start the engine thread with the first playlist effect */
int led_fx_start(void);

int led_fx_count(void);
const struct led_fx_effect *led_fx_get(int index);
/** index of the running effect, -1 if none */
int led_fx_current(void);

int led_fx_select(int index);
int led_fx_select_name(const char *name);
/** next / previous non-hidden effect */
void led_fx_next(void);
void led_fx_prev(void);

/** Auto-advance through the playlist */
void led_fx_set_autoplay(bool enable);
bool led_fx_get_autoplay(void);

/** Animation speed in percent (100 = normal) */
void led_fx_set_speed(uint16_t percent);
uint16_t led_fx_get_speed(void);

/**
 * @brief Stop rendering (the framebuffer is left alone) so another module
 *        can drive led_ctrl directly. Blocks until the current frame is done.
 */
void led_fx_pause(void);
void led_fx_resume(void);
bool led_fx_is_paused(void);

/**
 * @brief Play an effect once for @p duration_ms, then return to the
 *        previous effect / playlist position (e.g. notifications, identify).
 */
int led_fx_play_once(const char *name, uint32_t duration_ms);

#ifdef __cplusplus
}
#endif

#endif /* LED_FX_LED_FX_H_ */
