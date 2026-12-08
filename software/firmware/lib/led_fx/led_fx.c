/*
 * led_fx - effect engine. See include/led_fx/led_fx.h.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>
#include <string.h>

#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/iterable_sections.h>

#include <led_fx/led_fx.h>

LOG_MODULE_REGISTER(led_fx, CONFIG_LED_FX_LOG_LEVEL);

#define FRAME_MS (1000U / CONFIG_LED_FX_FPS)

static K_THREAD_STACK_DEFINE(fx_stack, CONFIG_LED_FX_THREAD_STACK_SIZE);
static struct k_thread fx_thread;
static bool started;

/* engine state, protected by lock (k_mutex is recursive for the owner) */
static K_MUTEX_DEFINE(lock);
static int cur = -1;
static struct led_fx_ctx ctx;
static int64_t eff_start_ms;   /* real time the current effect started */
static int64_t last_ms;
static uint32_t t_acc_x100;    /* speed scaled time, ms * 100 */
static uint16_t speed = 100;
static bool autoplay = IS_ENABLED(CONFIG_LED_FX_AUTOPLAY);
static bool paused;
static int once_return = -1;   /* effect to return to after play_once, -1 = none */
static int64_t once_deadline;

int led_fx_count(void)
{
	int n;

	STRUCT_SECTION_COUNT(led_fx_effect, &n);
	return n;
}

const struct led_fx_effect *led_fx_get(int index)
{
	struct led_fx_effect *e;

	if (index < 0 || index >= led_fx_count()) {
		return NULL;
	}
	STRUCT_SECTION_GET(led_fx_effect, index, &e);
	return e;
}

int led_fx_current(void)
{
	return cur;
}

static void select_locked(int index)
{
	const struct led_fx_effect *e = led_fx_get(index);

	if (e == NULL) {
		return;
	}
	cur = index;
	memset(&ctx, 0, sizeof(ctx));
	ctx.num_pixels = led_ctrl_num_pixels();
	ctx.state = e->state;
	t_acc_x100 = 0;
	eff_start_ms = k_uptime_get();
	last_ms = eff_start_ms;
	if (e->start != NULL) {
		e->start(&ctx);
	}
	LOG_INF("effect %d: %s", index, e->name);
}

int led_fx_select(int index)
{
	if (led_fx_get(index) == NULL) {
		return -EINVAL;
	}
	k_mutex_lock(&lock, K_FOREVER);
	once_return = -1;
	select_locked(index);
	k_mutex_unlock(&lock);
	return 0;
}

static int find_name(const char *name)
{
	for (int i = 0; i < led_fx_count(); i++) {
		if (strcmp(led_fx_get(i)->name, name) == 0) {
			return i;
		}
	}
	return -ENOENT;
}

int led_fx_select_name(const char *name)
{
	int i = find_name(name);

	return i < 0 ? i : led_fx_select(i);
}

static int step_visible(int from, int dir)
{
	int n = led_fx_count();

	for (int k = 1; k <= n; k++) {
		int i = ((from + dir * k) % n + n) % n;

		if (!led_fx_get(i)->hidden) {
			return i;
		}
	}
	return -1;
}

void led_fx_next(void)
{
	k_mutex_lock(&lock, K_FOREVER);
	int i = step_visible(cur < 0 ? -1 : cur, +1);

	if (i >= 0) {
		once_return = -1;
		select_locked(i);
	}
	k_mutex_unlock(&lock);
}

void led_fx_prev(void)
{
	k_mutex_lock(&lock, K_FOREVER);
	int i = step_visible(cur < 0 ? 0 : cur, -1);

	if (i >= 0) {
		once_return = -1;
		select_locked(i);
	}
	k_mutex_unlock(&lock);
}

void led_fx_set_autoplay(bool enable)
{
	k_mutex_lock(&lock, K_FOREVER);
	autoplay = enable;
	eff_start_ms = k_uptime_get();
	k_mutex_unlock(&lock);
}

bool led_fx_get_autoplay(void)
{
	return autoplay;
}

void led_fx_set_speed(uint16_t percent)
{
	speed = CLAMP(percent, 1, 1000);
}

uint16_t led_fx_get_speed(void)
{
	return speed;
}

void led_fx_pause(void)
{
	k_mutex_lock(&lock, K_FOREVER); /* waits for a frame in progress */
	paused = true;
	k_mutex_unlock(&lock);
}

void led_fx_resume(void)
{
	k_mutex_lock(&lock, K_FOREVER);
	paused = false;
	last_ms = k_uptime_get();
	k_mutex_unlock(&lock);
}

bool led_fx_is_paused(void)
{
	return paused;
}

int led_fx_play_once(const char *name, uint32_t duration_ms)
{
	int i = find_name(name);
	int ret_to;

	if (i < 0) {
		return i;
	}
	k_mutex_lock(&lock, K_FOREVER);
	ret_to = once_return >= 0 ? once_return : cur;
	select_locked(i);
	once_return = ret_to >= 0 ? ret_to : step_visible(-1, +1);
	once_deadline = eff_start_ms + duration_ms;
	k_mutex_unlock(&lock);
	return 0;
}

static void fx_thread_fn(void *a, void *b, void *c)
{
	int64_t next = k_uptime_get();

	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);

	while (true) {
		k_mutex_lock(&lock, K_FOREVER);

		const struct led_fx_effect *e = led_fx_get(cur);

		if (!paused && e != NULL) {
			int64_t now = k_uptime_get();
			uint32_t real_dt = (uint32_t)(now - last_ms);
			uint32_t prev_t = ctx.t_ms;
			uint32_t dur = e->duration_ms ? e->duration_ms : CONFIG_LED_FX_AUTOPLAY_MS;

			last_ms = now;
			t_acc_x100 += real_dt * speed;
			ctx.t_ms = t_acc_x100 / 100U;
			ctx.dt_ms = ctx.t_ms - prev_t;

			e->render(&ctx);
			ctx.frame++;
			(void)led_ctrl_show();

			if (once_return >= 0) {
				if (now >= once_deadline) {
					int r = once_return;

					once_return = -1;
					select_locked(r);
				}
			} else if (autoplay && (now - eff_start_ms) >= dur) {
				int i = step_visible(cur, +1);

				if (i >= 0) {
					select_locked(i);
				}
			}
		}

		k_mutex_unlock(&lock);

		next += FRAME_MS;
		int64_t now = k_uptime_get();

		if (next < now) {
			next = now; /* overrun: don't try to catch up */
		}
		k_sleep(K_TIMEOUT_ABS_MS(next));
	}
}

int led_fx_start(void)
{
	if (started) {
		return -EALREADY;
	}
	if (led_fx_count() == 0) {
		return -ENOENT;
	}

	k_mutex_lock(&lock, K_FOREVER);
	if (cur < 0) {
		int first = step_visible(-1, +1);

		select_locked(first >= 0 ? first : 0);
	}
	k_mutex_unlock(&lock);

	k_thread_create(&fx_thread, fx_stack, K_THREAD_STACK_SIZEOF(fx_stack), fx_thread_fn, NULL,
			NULL, NULL, CONFIG_LED_FX_THREAD_PRIORITY, 0, K_NO_WAIT);
	k_thread_name_set(&fx_thread, "led_fx");
	started = true;

	LOG_INF("%d effects, %u fps", led_fx_count(), CONFIG_LED_FX_FPS);
	return 0;
}
