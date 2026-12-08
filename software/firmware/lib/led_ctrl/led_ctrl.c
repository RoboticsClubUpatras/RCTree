/*
 * led_ctrl - generic RGB pixel control. See include/led_ctrl/led_ctrl.h.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>
#include <string.h>

#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>

#include <led_ctrl/led_ctrl.h>

LOG_MODULE_REGISTER(led_ctrl, CONFIG_LED_CTRL_LOG_LEVEL);

#define MAX_PIXELS   CONFIG_LED_CTRL_MAX_PIXELS
#define MAX_OUTPUTS  CONFIG_LED_CTRL_MAX_OUTPUTS
#define MAX_CHANNELS CONFIG_LED_CTRL_MAX_CHANNELS

BUILD_ASSERT(MAX_OUTPUTS <= 8, "ready mask is 8 bit");

static const struct led_ctrl_config *cfg;

/* framebuffer + settings, protected by fb_lock */
static K_MUTEX_DEFINE(fb_lock);
static struct led_color fb[MAX_PIXELS];
static uint8_t brightness = CONFIG_LED_CTRL_DEFAULT_BRIGHTNESS;
static uint8_t cc[3] = {255, 255, 255};
static uint32_t limit_ma = CONFIG_LED_CTRL_POWER_LIMIT_MA;

/* output frames, protected by io_lock (bus writes happen outside fb_lock) */
static K_MUTEX_DEFINE(io_lock);
static uint16_t frame[MAX_OUTPUTS][MAX_CHANNELS];
static uint16_t sent[MAX_OUTPUTS][MAX_CHANNELS];
static bool sent_valid[MAX_OUTPUTS];
static uint8_t usable_mask;   /* device exists and its bus works */
static uint8_t online_mask;   /* last write succeeded */
static struct led_ctrl_stats stats;

/* gamma: 8-bit sRGB-ish input -> 16-bit linear (generated at build time) */
#include "led_ctrl_gamma.h"

int led_ctrl_init(const struct led_ctrl_config *config)
{
	if (config->num_pixels > MAX_PIXELS || config->num_outputs > MAX_OUTPUTS) {
		LOG_ERR("config too large (%zu pixels, %zu outputs)", config->num_pixels,
			config->num_outputs);
		return -EINVAL;
	}

	for (size_t o = 0; o < config->num_outputs; o++) {
		if (config->outputs[o].num_channels > MAX_CHANNELS) {
			return -EINVAL;
		}
	}
	for (size_t i = 0; i < config->num_pixels; i++) {
		const struct led_pixel_info *p = &config->pixels[i];
		uint8_t nch;

		if (p->ctrl >= config->num_outputs) {
			return -EINVAL;
		}
		nch = config->outputs[p->ctrl].num_channels;
		if (p->ch_r >= nch || p->ch_g >= nch || p->ch_b >= nch) {
			LOG_ERR("pixel %zu (%s): channel out of range", i, p->name);
			return -EINVAL;
		}
	}

	k_mutex_lock(&io_lock, K_FOREVER);
	cfg = config;
	usable_mask = 0;
	online_mask = 0;
	for (size_t o = 0; o < cfg->num_outputs; o++) {
		const struct led_ctrl_output *out = &cfg->outputs[o];

		sent_valid[o] = false;
		if (out->dev != NULL && device_is_ready(out->dev)) {
			usable_mask |= BIT(o);
		} else {
			LOG_ERR("output %zu %s: device/bus not ready, disabled", o, out->name);
		}
	}
	k_mutex_unlock(&io_lock);

	led_ctrl_clear();
	(void)led_ctrl_show();

	for (size_t o = 0; o < cfg->num_outputs; o++) {
		if (usable_mask & BIT(o)) {
			LOG_INF("output %zu %s: %s", o, cfg->outputs[o].name,
				(online_mask & BIT(o)) ? "online" : "absent, will be picked up when it appears");
		}
	}
	return 0;
}

size_t led_ctrl_num_pixels(void)
{
	return cfg ? cfg->num_pixels : 0;
}

const struct led_pixel_info *led_ctrl_pixel(size_t idx)
{
	return (cfg && idx < cfg->num_pixels) ? &cfg->pixels[idx] : NULL;
}

bool led_ctrl_output_ready(size_t output)
{
	return output < MAX_OUTPUTS && (online_mask & BIT(output));
}

uint8_t led_ctrl_outputs_online(void)
{
	return online_mask;
}

static bool output_present(size_t o)
{
	const struct led_ctrl_output *out = &cfg->outputs[o];

	if (!(usable_mask & BIT(o))) {
		return false;
	}
	return out->is_present == NULL || out->is_present(out->dev);
}

/* ---- framebuffer -------------------------------------------------------- */

void led_ctrl_set(size_t idx, struct led_color c)
{
	if (idx < led_ctrl_num_pixels()) {
		k_mutex_lock(&fb_lock, K_FOREVER);
		fb[idx] = c;
		k_mutex_unlock(&fb_lock);
	}
}

struct led_color led_ctrl_get(size_t idx)
{
	struct led_color c = LED_BLACK;

	if (idx < led_ctrl_num_pixels()) {
		k_mutex_lock(&fb_lock, K_FOREVER);
		c = fb[idx];
		k_mutex_unlock(&fb_lock);
	}
	return c;
}

void led_ctrl_set_range(size_t start, size_t count, const struct led_color *c)
{
	size_t n = led_ctrl_num_pixels();

	if (start >= n) {
		return;
	}
	count = MIN(count, n - start);
	k_mutex_lock(&fb_lock, K_FOREVER);
	memcpy(&fb[start], c, count * sizeof(*c));
	k_mutex_unlock(&fb_lock);
}

void led_ctrl_fill(struct led_color c)
{
	k_mutex_lock(&fb_lock, K_FOREVER);
	for (size_t i = 0; i < led_ctrl_num_pixels(); i++) {
		fb[i] = c;
	}
	k_mutex_unlock(&fb_lock);
}

void led_ctrl_clear(void)
{
	led_ctrl_fill(LED_BLACK);
}

void led_ctrl_fade_all(uint8_t scale)
{
	k_mutex_lock(&fb_lock, K_FOREVER);
	for (size_t i = 0; i < led_ctrl_num_pixels(); i++) {
		fb[i] = led_color_scale(fb[i], scale);
	}
	k_mutex_unlock(&fb_lock);
}

/* ---- settings ----------------------------------------------------------- */

void led_ctrl_set_brightness(uint8_t b)
{
	brightness = b;
}

uint8_t led_ctrl_get_brightness(void)
{
	return brightness;
}

void led_ctrl_set_color_correction(uint8_t r, uint8_t g, uint8_t b)
{
	k_mutex_lock(&fb_lock, K_FOREVER);
	cc[0] = r;
	cc[1] = g;
	cc[2] = b;
	k_mutex_unlock(&fb_lock);
}

void led_ctrl_get_color_correction(uint8_t rgb[3])
{
	k_mutex_lock(&fb_lock, K_FOREVER);
	rgb[0] = cc[0];
	rgb[1] = cc[1];
	rgb[2] = cc[2];
	k_mutex_unlock(&fb_lock);
}

void led_ctrl_set_power_limit(uint32_t ma)
{
	limit_ma = ma;
}

uint32_t led_ctrl_get_power_limit(void)
{
	return limit_ma;
}

void led_ctrl_get_stats(struct led_ctrl_stats *s)
{
	k_mutex_lock(&io_lock, K_FOREVER);
	*s = stats;
	k_mutex_unlock(&io_lock);
}

/* ---- output ------------------------------------------------------------- */

static inline uint16_t to_output(uint8_t v, uint8_t corr, uint8_t bright, uint16_t max)
{
	uint32_t lin = gamma_lut[v];
	uint32_t out;

	lin = (lin * (corr + 1U)) >> 8;
	lin = (lin * (bright + 1U)) >> 8;
	out = (lin * max + 32767U) / 65535U;
	/* keep very dim but non-zero colours visible */
	if (out == 0U && lin != 0U) {
		out = 1U;
	}
	return (uint16_t)out;
}

/* Render fb -> frame[][] (caller holds io_lock). Returns estimated uA. */
static uint32_t render(void)
{
	uint8_t c3[3], b;
	uint32_t total_ua = 0;

	memset(frame, 0, sizeof(frame));

	k_mutex_lock(&fb_lock, K_FOREVER);
	b = brightness;
	for (size_t i = 0; i < cfg->num_pixels; i++) {
		const struct led_pixel_info *p = &cfg->pixels[i];
		uint16_t max = cfg->outputs[p->ctrl].max_value;

		c3[0] = fb[i].r;
		c3[1] = fb[i].g;
		c3[2] = fb[i].b;
		frame[p->ctrl][p->ch_r] = to_output(c3[0], cc[0], b, max);
		frame[p->ctrl][p->ch_g] = to_output(c3[1], cc[1], b, max);
		frame[p->ctrl][p->ch_b] = to_output(c3[2], cc[2], b, max);
	}
	k_mutex_unlock(&fb_lock);

	for (size_t o = 0; o < cfg->num_outputs; o++) {
		const struct led_ctrl_output *out = &cfg->outputs[o];

		if (!output_present(o) || out->channel_max_ua == NULL) {
			continue;
		}
		for (uint8_t ch = 0; ch < out->num_channels; ch++) {
			if (frame[o][ch] != 0U) {
				total_ua += (frame[o][ch] * out->channel_max_ua(out->dev, ch)) /
					    out->max_value;
			}
		}
	}
	return total_ua;
}

static void apply_scale(uint32_t scale_1024)
{
	for (size_t o = 0; o < cfg->num_outputs; o++) {
		for (uint8_t ch = 0; ch < cfg->outputs[o].num_channels; ch++) {
			frame[o][ch] = (uint16_t)((frame[o][ch] * scale_1024) >> 10);
		}
	}
}

int led_ctrl_show(void)
{
	uint32_t total_ua, scale = 1024;
	uint32_t lim = limit_ma;
	int err = 0;

	if (cfg == NULL) {
		return -EAGAIN;
	}

	k_mutex_lock(&io_lock, K_FOREVER);

	total_ua = render();
	stats.raw_current_ma = total_ua / 1000U;
	if (lim != 0U && total_ua > lim * 1000U) {
		scale = (uint32_t)(((uint64_t)lim * 1000U * 1024U) / total_ua);
		apply_scale(scale);
		total_ua = (uint32_t)(((uint64_t)total_ua * scale) >> 10);
	}
	stats.est_current_ma = total_ua / 1000U;
	stats.power_scale = (uint16_t)scale;
	stats.frames++;

	for (size_t o = 0; o < cfg->num_outputs; o++) {
		const struct led_ctrl_output *out = &cfg->outputs[o];
		int first = -1, last = -1;
		int ret;

		if (!(usable_mask & BIT(o))) {
			continue;
		}
		if (!output_present(o)) {
			/* absent: keep offering full frames so the driver can re-probe */
			sent_valid[o] = false;
		}
		/* write only the changed channel range */
		for (int ch = 0; ch < out->num_channels; ch++) {
			if (!sent_valid[o] || frame[o][ch] != sent[o][ch]) {
				if (first < 0) {
					first = ch;
				}
				last = ch;
			}
		}
		if (first < 0) {
			continue;
		}

		ret = out->write(out->dev, (uint8_t)first, (uint8_t)(last - first + 1),
				 &frame[o][first]);
		if (ret != -ENODEV) {
			stats.writes++;
		}
		if (ret < 0) {
			if (ret != -ENODEV) {
				stats.write_errors++;
			}
			sent_valid[o] = false;
			online_mask &= ~BIT(o);
			err = ret;
			continue;
		}
		memcpy(&sent[o][first], &frame[o][first], (last - first + 1) * sizeof(uint16_t));
		sent_valid[o] = true;
		online_mask |= BIT(o);
	}
	stats.outputs_ready = online_mask;

	k_mutex_unlock(&io_lock);
	return err;
}
