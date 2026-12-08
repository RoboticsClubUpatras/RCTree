/*
 * JSON control + telemetry service on UDP 5577.
 *
 * One JSON object per datagram, each way. Every request has "cmd" and may
 * carry "id", which is echoed in the reply. Replies have "ok" (+ "err").
 * Full command list: software/firmware/PROTOCOL.md.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <zephyr/drivers/hwinfo.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include <led_ctrl/led_ctrl.h>
#include <led_fx/led_fx.h>

#include "../tree_id.h"
#include "../buzzer.h"
#include "../dfu.h"
#include "../json_lite.h"
#include "../leds.h"
#include "../live.h"
#include "../scene_store.h"
#include "../sensors.h"
#include "../usb_net.h"
#include "../version.h"
#include "net_apps.h"
#include "udp_svc.h"

#if IS_ENABLED(CONFIG_RCTREE_TOUCH)
#include "../touch.h"
#endif

LOG_MODULE_REGISTER(ctrl, LOG_LEVEL_INF);

#define MAX_SUBS        2
#define SUB_LEASE_MS    60000
#define TICK_MS         100
#define SENSOR_EVERY    10 /* ticks */
#define GEO_PER_REPLY   6

static void ctrl_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		    const struct net_sockaddr_in *from);

UDP_SVC_DEFINE(ctrl_svc, RCTREE_PORT_CTRL, ctrl_rx, 1024);

static char out_buf[1400];
static char tel_buf[1200];
static struct jl_out out;
static K_MUTEX_DEFINE(out_lock);

struct sub {
	bool used;
	struct net_sockaddr_in addr;
	uint32_t period_ms;
	int64_t next_ms;
	int64_t expires_ms;
};
static struct sub subs[MAX_SUBS];
static K_MUTEX_DEFINE(sub_lock);

static uint32_t reset_cause;
static uint32_t fps_x10;

/* ---- helpers ------------------------------------------------------------- */

static int hexval(char c)
{
	if (c >= '0' && c <= '9') {
		return c - '0';
	}
	c |= 0x20;
	return (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;
}

/* parse "rrggbb" at s; false on bad hex */
static bool parse_rgb(const char *s, struct led_color *c)
{
	uint8_t v[3];

	for (int i = 0; i < 3; i++) {
		int hi = hexval(s[2 * i]), lo = hexval(s[2 * i + 1]);

		if (hi < 0 || lo < 0) {
			return false;
		}
		v[i] = (uint8_t)(hi << 4 | lo);
	}
	*c = LED_RGB(v[0], v[1], v[2]);
	return true;
}

static const char *reset_cause_str(void)
{
	if (reset_cause & RESET_POR) {
		return "power-on";
	}
	if (reset_cause & RESET_BROWNOUT) {
		return "brownout";
	}
	if (reset_cause & (RESET_WATCHDOG)) {
		return "watchdog";
	}
	if (reset_cause & RESET_SOFTWARE) {
		return "software";
	}
	if (reset_cause & RESET_PIN) {
		return "pin";
	}
	return reset_cause ? "other" : "unknown";
}

/* ---- telemetry ------------------------------------------------------------ */

static void telemetry_fields(struct jl_out *o)
{
	struct led_ctrl_stats ls;
	struct sensor_data sd;
	struct buzzer_stats bs;
	uint32_t ddp_pkts, ddp_frames;
	int cur = led_fx_current();

	led_ctrl_get_stats(&ls);
	sensors_get(&sd);
	buzzer_get_stats(&bs);
	ddp_get_stats(&ddp_pkts, &ddp_frames);

	jl_raw(o, "\"uptime_ms\":%lld,\"reset\":\"%s\"", k_uptime_get(), reset_cause_str());

	/* LEDs */
	jl_raw(o, ",\"leds\":{\"effect\":\"%s\",\"effect_i\":%d,\"auto\":%s,\"paused\":%s,"
		  "\"live\":\"%s\",\"brightness\":%u,\"fps\":",
	       cur >= 0 ? led_fx_get(cur)->name : "", cur, led_fx_get_autoplay() ? "true" : "false",
	       led_fx_is_paused() ? "true" : "false", live_source_name(),
	       led_ctrl_get_brightness());
	jl_fixed(o, fps_x10, 1);
	jl_raw(o, ",\"current_ma\":%u,\"current_raw_ma\":%u,\"power_limit_ma\":%u,"
		  "\"power_scale\":%u,\"frames\":%u,\"writes\":%u,\"i2c_errors\":%u,"
		  "\"controllers\":[%s,%s,%s]}",
	       ls.est_current_ma, ls.raw_current_ma, led_ctrl_get_power_limit(), ls.power_scale,
	       ls.frames, ls.writes, ls.write_errors,
	       (ls.outputs_ready & BIT(RCTREE_CTRL_MAIN)) ? "true" : "false",
	       (ls.outputs_ready & BIT(RCTREE_CTRL_RIGHT)) ? "true" : "false",
	       (ls.outputs_ready & BIT(RCTREE_CTRL_LEFT)) ? "true" : "false");


	/* MCU */
	jl_raw(o, ",\"mcu\":{\"ok\":%s,\"temp_c\":", sd.mcu_ok ? "true" : "false");
	jl_fixed(o, sd.mcu_temp_dc, 1);
	jl_raw(o, ",\"vdda_mv\":%u}", sd.vdda_mv);

	/* sensors: DNP parts report present:false */
	jl_raw(o, ",\"light\":{\"present\":%s,\"ok\":%s,\"lux\":",
	       sd.light_present ? "true" : "false", sd.light_ok ? "true" : "false");
	jl_fixed(o, (int32_t)(sd.lux_milli / 10), 2);
	jl_raw(o, ",\"raw\":%u,\"gain\":\"%s\"}", sd.light_raw, sd.light_gain_x8 == 1 ? "1/8" : "1");

	jl_raw(o, ",\"env\":{\"present\":%s", sd.env_present ? "true" : "false");
	if (sd.env_present) {
		jl_raw(o, ",\"ok\":%s,\"temp_c\":", sd.env_ok ? "true" : "false");
		jl_fixed(o, sd.env_temp_dc, 1);
		jl_raw(o, ",\"press_pa\":%u,\"hum_pct\":", sd.env_press_pa);
		jl_fixed(o, sd.env_hum_pm, 1);
		jl_raw(o, ",\"gas_ohm\":%u", sd.env_gas_ohm);
	}
	jl_raw(o, "}");

	jl_raw(o, ",\"imu\":{\"present\":%s", sd.imu_present ? "true" : "false");
	if (sd.imu_present) {
		jl_raw(o, ",\"ok\":%s,\"accel_mg\":[%d,%d,%d],\"gyro_mdps\":[%d,%d,%d]",
		       sd.imu_ok ? "true" : "false", sd.accel_mg[0], sd.accel_mg[1],
		       sd.accel_mg[2], sd.gyro_mdps[0], sd.gyro_mdps[1], sd.gyro_mdps[2]);
	}
	jl_raw(o, "}");

#if IS_ENABLED(CONFIG_RCTREE_TOUCH)
	jl_raw(o, ",\"touch\":{\"enabled\":true,\"ready\":%s,\"mtsa_mv\":%u}",
	       touch_ready() ? "true" : "false", touch_sensitivity_mv());
#else
	jl_raw(o, ",\"touch\":{\"enabled\":false}");
#endif

	jl_raw(o, ",\"audio\":{\"playing\":%s,\"pcm\":%s,\"volume\":%u,\"buffered\":%u,"
		  "\"capacity\":%u,\"underruns\":%u,\"overruns\":%u}",
	       bs.playing ? "true" : "false", bs.pcm ? "true" : "false", bs.volume,
	       bs.pcm_buffered, bs.pcm_capacity, bs.pcm_underruns, bs.pcm_overruns);

	jl_raw(o, ",\"net\":{\"usb\":%s,\"dhcp_leases\":%u,\"ctrl_rx\":%u,\"ddp_packets\":%u,"
		  "\"ddp_frames\":%u,\"audio_packets\":%u}",
	       usb_net_host_connected() ? "true" : "false", dhcp_srv_lease_count(),
	       ctrl_svc.rx_count, ddp_pkts, ddp_frames, audio_rx_packets());
}

/* ---- commands ------------------------------------------------------------- */

typedef const char *(*cmd_fn)(const char *req, struct jl_out *o, const struct net_sockaddr_in *from);

#define OK NULL

static const char *cmd_ping(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	jl_raw(o, ",\"uptime_ms\":%lld", k_uptime_get());
	return OK;
}

static const char *cmd_info(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	struct net_in_addr tree, mask, host;
	char ta[NET_INET_ADDRSTRLEN], ha[NET_INET_ADDRSTRLEN];

	tree_id_net(&tree, &mask, &host);
	jl_raw(o, ",\"tree_id\":\"%s\",\"name\":\"RCTree %s\",\"ip\":\"%s\",\"host_ip\":\"%s\"",
	       tree_id_str(), tree_id_str(), net_addr_ntop(NET_AF_INET, &tree, ta, sizeof(ta)),
	       net_addr_ntop(NET_AF_INET, &host, ha, sizeof(ha)));
	jl_raw(o, ",\"fw\":\"%s\",\"proto\":%d,\"board\":\"%s\",\"uid\":\"%s\",\"leds\":%u,"
		  "\"controllers\":%u,\"tiers\":%u,\"blades\":%u,"
		  "\"ports\":{\"ctrl\":%u,\"ddp\":%u,\"audio\":%u},\"pcm_rate\":%u,"
		  "\"led_hw_max_ma\":%u",
	       RCTREE_FW_VERSION, RCTREE_PROTOCOL_VERSION, CONFIG_BOARD, tree_id_uid_hex(),
	       RCTREE_LED_COUNT, RCTREE_LED_CTRL_COUNT, RCTREE_LED_TIER_COUNT,
	       RCTREE_LED_BLADE_COUNT, RCTREE_PORT_CTRL, RCTREE_PORT_DDP, RCTREE_PORT_AUDIO,
	       BUZZER_PCM_RATE, rctree_leds_hw_max_ma());
	return OK;
}

static const char *cmd_status(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	jl_raw(o, ",");
	telemetry_fields(o);
	return OK;
}

static const char *cmd_subscribe(const char *req, struct jl_out *o,
				 const struct net_sockaddr_in *from)
{
	int32_t period = 1000;
	struct sub *slot = NULL;

	(void)jl_get_int(req, "period_ms", &period);
	period = CLAMP(period, 100, 60000);

	k_mutex_lock(&sub_lock, K_FOREVER);
	for (int i = 0; i < MAX_SUBS; i++) {
		if (subs[i].used && subs[i].addr.sin_addr.s_addr == from->sin_addr.s_addr &&
		    subs[i].addr.sin_port == from->sin_port) {
			slot = &subs[i];
			break;
		}
	}
	for (int i = 0; slot == NULL && i < MAX_SUBS; i++) {
		if (!subs[i].used || k_uptime_get() > subs[i].expires_ms) {
			slot = &subs[i];
		}
	}
	if (slot) {
		slot->used = true;
		slot->addr = *from;
		slot->period_ms = period;
		slot->next_ms = k_uptime_get();
		slot->expires_ms = k_uptime_get() + SUB_LEASE_MS;
	}
	k_mutex_unlock(&sub_lock);

	if (slot == NULL) {
		return "too many subscribers";
	}
	jl_raw(o, ",\"period_ms\":%d,\"lease_ms\":%d", period, SUB_LEASE_MS);
	return OK;
}

static const char *cmd_unsubscribe(const char *req, struct jl_out *o,
				   const struct net_sockaddr_in *from)
{
	k_mutex_lock(&sub_lock, K_FOREVER);
	for (int i = 0; i < MAX_SUBS; i++) {
		if (subs[i].addr.sin_addr.s_addr == from->sin_addr.s_addr &&
		    subs[i].addr.sin_port == from->sin_port) {
			subs[i].used = false;
		}
	}
	k_mutex_unlock(&sub_lock);
	return OK;
}

static const char *cmd_effects(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	jl_raw(o, ",\"current\":%d,\"auto\":%s,\"effects\":[", led_fx_current(),
	       led_fx_get_autoplay() ? "true" : "false");
	for (int i = 0; i < led_fx_count(); i++) {
		const struct led_fx_effect *e = led_fx_get(i);

		jl_raw(o, "%s{\"i\":%d,\"name\":\"%s\"%s}", i ? "," : "", i, e->name,
		       e->hidden ? ",\"hidden\":true" : "");
	}
	jl_raw(o, "]");
	return OK;
}

static const char *cmd_effect(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	char name[24];
	int32_t i;
	int ret;

	if (jl_get_str(req, "name", name, sizeof(name))) {
		ret = led_fx_select_name(name);
	} else if (jl_get_int(req, "i", &i)) {
		ret = led_fx_select(i);
	} else {
		return "need name or i";
	}
	if (ret < 0) {
		return "no such effect";
	}
	live_release();
	jl_raw(o, ",\"effect\":\"%s\"", led_fx_get(led_fx_current())->name);
	return OK;
}

static const char *cmd_next(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	live_release();
	led_fx_next();
	jl_raw(o, ",\"effect\":\"%s\"", led_fx_get(led_fx_current())->name);
	return OK;
}

static const char *cmd_prev(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	live_release();
	led_fx_prev();
	jl_raw(o, ",\"effect\":\"%s\"", led_fx_get(led_fx_current())->name);
	return OK;
}

static const char *cmd_auto(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	bool on;

	if (!jl_get_bool(req, "on", &on)) {
		return "need on";
	}
	led_fx_set_autoplay(on);
	jl_raw(o, ",\"auto\":%s", on ? "true" : "false");
	return OK;
}

static const char *cmd_speed(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	int32_t p;

	if (!jl_get_int(req, "percent", &p) || p < 1 || p > 1000) {
		return "need percent 1..1000";
	}
	led_fx_set_speed(p);
	return OK;
}

static const char *cmd_brightness(const char *req, struct jl_out *o,
				  const struct net_sockaddr_in *f)
{
	int32_t v;

	if (!jl_get_int(req, "value", &v) || v < 0 || v > 255) {
		return "need value 0..255";
	}
	led_ctrl_set_brightness(v);
	if (live_source() != LIVE_NONE) {
		live_show();
	}
	return OK;
}

static const char *cmd_power_limit(const char *req, struct jl_out *o,
				   const struct net_sockaddr_in *f)
{
	int32_t ma;

	if (!jl_get_int(req, "ma", &ma) || ma < 50 || ma > (int32_t)rctree_leds_hw_max_ma()) {
		return "need ma 50..led_hw_max_ma";
	}
	led_ctrl_set_power_limit(ma);
	return OK;
}

static const char *cmd_color_correction(const char *req, struct jl_out *o,
					const struct net_sockaddr_in *f)
{
	int32_t r = 255, g = 255, b = 255;

	(void)jl_get_int(req, "r", &r);
	(void)jl_get_int(req, "g", &g);
	(void)jl_get_int(req, "b", &b);
	led_ctrl_set_color_correction(CLAMP(r, 0, 255), CLAMP(g, 0, 255), CLAMP(b, 0, 255));
	return OK;
}

static const char *cmd_fill(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	char hex[8];
	struct led_color c;

	if (!jl_get_str(req, "rgb", hex, sizeof(hex)) || !parse_rgb(hex, &c)) {
		return "need rgb \"rrggbb\"";
	}
	live_claim(LIVE_CTRL, 0);
	led_ctrl_fill(c);
	live_show();
	return OK;
}

static const char *cmd_pixel(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	char hex[8];
	int32_t i;
	struct led_color c;

	if (!jl_get_int(req, "i", &i) || i < 0 || i >= (int32_t)led_ctrl_num_pixels()) {
		return "bad i";
	}
	if (!jl_get_str(req, "rgb", hex, sizeof(hex)) || !parse_rgb(hex, &c)) {
		return "need rgb \"rrggbb\"";
	}
	live_claim(LIVE_CTRL, 0);
	led_ctrl_set(i, c);
	live_show();
	return OK;
}

static const char *cmd_pixels(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	static char hex[6 * CONFIG_LED_CTRL_MAX_PIXELS + 1];
	int32_t start = 0;
	size_t n;
	struct led_color c;

	(void)jl_get_int(req, "start", &start);
	if (start < 0 || !jl_get_str(req, "rgb", hex, sizeof(hex)) || strlen(hex) % 6) {
		return "need rgb \"rrggbbrrggbb...\"";
	}
	n = strlen(hex) / 6;
	if (start + n > led_ctrl_num_pixels()) {
		return "too many pixels";
	}
	for (size_t k = 0; k < n; k++) {
		if (!parse_rgb(&hex[6 * k], &c)) {
			return "bad hex";
		}
	}
	live_claim(LIVE_CTRL, 0);
	for (size_t k = 0; k < n; k++) {
		parse_rgb(&hex[6 * k], &c);
		led_ctrl_set(start + k, c);
	}
	live_show();
	jl_raw(o, ",\"count\":%zu", n);
	return OK;
}

static const char *cmd_get_pixels(const char *req, struct jl_out *o,
				  const struct net_sockaddr_in *f)
{
	jl_raw(o, ",\"rgb\":\"");
	for (size_t i = 0; i < led_ctrl_num_pixels(); i++) {
		struct led_color c = led_ctrl_get(i);

		jl_raw(o, "%02x%02x%02x", c.r, c.g, c.b);
	}
	jl_raw(o, "\"");
	return OK;
}

static const char *cmd_resume(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	live_release();
	return OK;
}

/* power-up scene (scene_store.c) */
static void scene_fields(struct jl_out *o, const struct scene *sc)
{
	uint32_t used, cap;

	jl_raw(o, ",\"kind\":\"%s\",\"brightness\":%u,\"cc\":[%u,%u,%u]",
	       sc->kind == SCENE_EFFECT ? "effect" : "colours", sc->brightness, sc->cc[0],
	       sc->cc[1], sc->cc[2]);
	if (sc->kind == SCENE_EFFECT) {
		jl_raw(o, ",\"effect\":\"%s\",\"speed\":%u,\"auto\":%s", sc->effect, sc->speed,
		       sc->autoplay ? "true" : "false");
	} else {
		jl_raw(o, ",\"rgb\":\"");
		for (size_t i = 0; i < sc->num_pixels; i++) {
			jl_raw(o, "%02x%02x%02x", sc->px[i].r, sc->px[i].g, sc->px[i].b);
		}
		jl_raw(o, "\"");
	}
	scene_store_stats(&used, &cap);
	jl_raw(o, ",\"slots_used\":%u,\"slots\":%u", used, cap);
}

static const char *cmd_save(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	static struct scene sc;
	const char *why = scene_store_capture(&sc);

	if (why != NULL) {
		return why;
	}
	if (scene_store_save(&sc) < 0) {
		return "flash write failed";
	}
	jl_raw(o, ",\"saved\":true");
	scene_fields(o, &sc);
	return OK;
}

static const char *cmd_saved(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	static struct scene sc;
	uint32_t used, cap;

	if (scene_store_load(&sc)) {
		jl_raw(o, ",\"saved\":true");
		scene_fields(o, &sc);
	} else {
		scene_store_stats(&used, &cap);
		jl_raw(o, ",\"saved\":false,\"slots_used\":%u,\"slots\":%u", used, cap);
	}
	return OK;
}

static const char *cmd_forget(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	static const struct scene none = {.kind = SCENE_NONE};
	static struct scene sc;

	if (!scene_store_load(&sc)) {
		jl_raw(o, ",\"saved\":false");
		return OK; /* nothing saved: no flash write */
	}
	if (scene_store_save(&none) < 0) {
		return "flash write failed";
	}
	jl_raw(o, ",\"saved\":false");
	return OK;
}

static const char *cmd_geometry(const char *req, struct jl_out *o,
				const struct net_sockaddr_in *f)
{
	int32_t off = 0, cnt = GEO_PER_REPLY;
	size_t total = led_ctrl_num_pixels();

	(void)jl_get_int(req, "offset", &off);
	(void)jl_get_int(req, "count", &cnt);
	off = CLAMP(off, 0, (int32_t)total);
	cnt = CLAMP(cnt, 0, MIN(GEO_PER_REPLY, (int32_t)total - off));

	jl_raw(o, ",\"total\":%zu,\"offset\":%d,\"units\":\"mm\",\"pixels\":[", total, off);
	for (int32_t k = 0; k < cnt; k++) {
		const struct led_pixel_info *p = led_ctrl_pixel(off + k);

		jl_raw(o, "%s{\"i\":%d,\"name\":\"%s\",\"ctrl\":%u,\"ch\":[%u,%u,%u],\"pos\":[",
		       k ? "," : "", off + k, p->name, p->ctrl, p->ch_r, p->ch_g, p->ch_b);
		jl_fixed(o, p->x, 1);
		jl_raw(o, ",");
		jl_fixed(o, p->y, 1);
		jl_raw(o, ",");
		jl_fixed(o, p->z, 1);
		jl_raw(o, "],\"n\":[%d,%d,%d],\"az\":%u,\"h\":%u,\"tier\":%u,\"blade\":%u}",
		       p->nx / 127, p->ny / 127, p->nz / 127, p->azimuth, p->height, p->tier,
		       p->group);
	}
	jl_raw(o, "]");
	return OK;
}

static const char *cmd_identify(const char *req, struct jl_out *o,
				const struct net_sockaddr_in *f)
{
	int32_t ms = 12000;

	(void)jl_get_int(req, "ms", &ms);
	live_release();
	return led_fx_play_once("identify", CLAMP(ms, 1000, 60000)) < 0 ? "failed" : OK;
}

static const char *cmd_tone(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	int32_t freq, ms = 200;

	if (!jl_get_int(req, "freq", &freq)) {
		return "need freq";
	}
	(void)jl_get_int(req, "ms", &ms);
	return buzzer_tone(freq, CLAMP(ms, 0, 60000)) < 0 ? "bad freq" : OK;
}

static const char *cmd_notes(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	static char seq[600];
	int n;

	if (!jl_get_str(req, "seq", seq, sizeof(seq))) {
		return "need seq \"freq:ms,...\"";
	}
	n = buzzer_notes(seq);
	if (n < 0) {
		return "bad seq";
	}
	jl_raw(o, ",\"notes\":%d", n);
	return OK;
}

static const char *cmd_volume(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	int32_t v;

	if (!jl_get_int(req, "value", &v) || v < 0 || v > 100) {
		return "need value 0..100";
	}
	buzzer_set_volume(v);
	return OK;
}

static const char *cmd_stop_sound(const char *req, struct jl_out *o,
				  const struct net_sockaddr_in *f)
{
	buzzer_stop();
	return OK;
}

static bool reboot_pending, dfu_pending;

static const char *cmd_reboot(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	reboot_pending = true;
	return OK;
}

static const char *cmd_dfu(const char *req, struct jl_out *o, const struct net_sockaddr_in *f)
{
	dfu_pending = true;
	jl_raw(o, ",\"usb\":\"0483:df11\",\"hint\":\"dfu-util -a 0 -s 0x08000000:leave -D "
		  "zephyr.bin\"");
	return OK;
}

static const struct {
	const char *name;
	cmd_fn fn;
} cmds[] = {
	{"ping", cmd_ping},
	{"info", cmd_info},
	{"status", cmd_status},
	{"subscribe", cmd_subscribe},
	{"unsubscribe", cmd_unsubscribe},
	{"effects", cmd_effects},
	{"effect", cmd_effect},
	{"next", cmd_next},
	{"prev", cmd_prev},
	{"auto", cmd_auto},
	{"speed", cmd_speed},
	{"brightness", cmd_brightness},
	{"power_limit", cmd_power_limit},
	{"color_correction", cmd_color_correction},
	{"fill", cmd_fill},
	{"pixel", cmd_pixel},
	{"pixels", cmd_pixels},
	{"get_pixels", cmd_get_pixels},
	{"resume", cmd_resume},
	{"geometry", cmd_geometry},
	{"identify", cmd_identify},
	{"tone", cmd_tone},
	{"notes", cmd_notes},
	{"volume", cmd_volume},
	{"stop_sound", cmd_stop_sound},
	{"reboot", cmd_reboot},
	{"dfu", cmd_dfu},
	{"save", cmd_save},
	{"saved", cmd_saved},
	{"forget", cmd_forget},
};

static void ctrl_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		    const struct net_sockaddr_in *from)
{
	const char *req = (const char *)data;
	char cmd[24];
	int32_t id;
	const char *err = "unknown cmd";

	ARG_UNUSED(len);
	k_mutex_lock(&out_lock, K_FOREVER);
	jl_init(&out, out_buf, sizeof(out_buf));

	if (!jl_get_str(req, "cmd", cmd, sizeof(cmd))) {
		strcpy(cmd, "?");
		err = "need cmd";
	} else {
		/* reply prefix is written after the handler: build fields in a sub-buffer */
		static char fields[1300];
		struct jl_out f;

		jl_init(&f, fields, sizeof(fields));
		for (size_t i = 0; i < ARRAY_SIZE(cmds); i++) {
			if (strcmp(cmd, cmds[i].name) == 0) {
				err = cmds[i].fn(req, &f, from);
				break;
			}
		}
		if (err == OK && f.overflow) {
			err = "reply too long";
		}
		jl_raw(&out, "{\"ok\":%s,\"cmd\":\"%s\"", err == OK ? "true" : "false", cmd);
		if (jl_get_int(req, "id", &id)) {
			jl_raw(&out, ",\"id\":%d", id);
		}
		if (err == OK) {
			jl_raw(&out, "%s}", fields);
		}
	}
	if (err != OK) {
		if (out.len == 0) {
			jl_raw(&out, "{\"ok\":false,\"cmd\":\"%s\"", cmd);
		}
		jl_raw(&out, ",\"err\":\"%s\"}", err);
	}
	(void)udp_svc_send(&ctrl_svc, from, out.buf, out.len);
	k_mutex_unlock(&out_lock);

	if (reboot_pending) {
		dfu_reboot();
	}
	if (dfu_pending) {
		LOG_INF("entering ROM USB DFU bootloader");
		dfu_enter();
	}
}

/* ---- periodic: sensors, fps, telemetry pushes ------------------------------ */

static void tick_fn(struct k_work *w);
static K_WORK_DELAYABLE_DEFINE(tick_work, tick_fn);

static void tick_fn(struct k_work *w)
{
	static uint32_t n, last_frames;
	static int64_t last_ms;
	int64_t now = k_uptime_get();

	ARG_UNUSED(w);

	if (n++ % SENSOR_EVERY == 0) {
		struct led_ctrl_stats ls;

		sensors_update();
		led_ctrl_get_stats(&ls);
		if (last_ms) {
			fps_x10 = (ls.frames - last_frames) * 10000U / (uint32_t)(now - last_ms);
		}
		last_frames = ls.frames;
		last_ms = now;
	}

	k_mutex_lock(&sub_lock, K_FOREVER);
	for (int i = 0; i < MAX_SUBS; i++) {
		struct sub *s = &subs[i];
		struct jl_out o;

		if (!s->used) {
			continue;
		}
		if (now > s->expires_ms) {
			s->used = false;
			continue;
		}
		if (now < s->next_ms) {
			continue;
		}
		s->next_ms = now + s->period_ms;
		jl_init(&o, tel_buf, sizeof(tel_buf));
		jl_raw(&o, "{\"t\":\"telemetry\",");
		telemetry_fields(&o);
		jl_raw(&o, "}");
		if (!o.overflow) {
			(void)udp_svc_send(&ctrl_svc, &s->addr, o.buf, o.len);
		}
	}
	k_mutex_unlock(&sub_lock);

	k_work_reschedule(&tick_work, K_MSEC(TICK_MS));
}

int ctrl_start(void)
{
	(void)hwinfo_get_reset_cause(&reset_cause);
	(void)hwinfo_clear_reset_cause();

	k_work_reschedule(&tick_work, K_MSEC(TICK_MS));
	return udp_svc_start(&ctrl_svc);
}
