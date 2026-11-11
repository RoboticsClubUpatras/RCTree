/*
 * Status LED (D1) heartbeat.
 *
 * Runs purely from kernel timers (ISR context), started at boot by
 * SYS_INIT, so it keeps flashing whatever the application threads are
 * doing. One short flash per period = OK, two = fault flagged.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/drivers/gpio.h>
#include <zephyr/init.h>
#include <zephyr/kernel.h>

#include "heartbeat.h"

#define GAP_MS 120

static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);

static atomic_t fault;
static uint8_t pulses_left;
static bool led_on;

static void pulse_fn(struct k_timer *t);
static void period_fn(struct k_timer *t);

static K_TIMER_DEFINE(pulse_timer, pulse_fn, NULL);
static K_TIMER_DEFINE(period_timer, period_fn, NULL);

static void set_led(bool on)
{
	led_on = on;
	(void)gpio_pin_set_dt(&led, on);
}

static void period_fn(struct k_timer *t)
{
	ARG_UNUSED(t);
	pulses_left = atomic_get(&fault) ? 2 : 1;
	set_led(true);
	k_timer_start(&pulse_timer, K_MSEC(CONFIG_RCTREE_HEARTBEAT_ON_MS), K_NO_WAIT);
}

static void pulse_fn(struct k_timer *t)
{
	ARG_UNUSED(t);
	if (led_on) {
		set_led(false);
		if (--pulses_left > 0) {
			k_timer_start(&pulse_timer, K_MSEC(GAP_MS), K_NO_WAIT);
		}
	} else if (pulses_left > 0) {
		set_led(true);
		k_timer_start(&pulse_timer, K_MSEC(CONFIG_RCTREE_HEARTBEAT_ON_MS), K_NO_WAIT);
	}
}

void heartbeat_set_fault(bool f)
{
	atomic_set(&fault, f ? 1 : 0);
}

static int heartbeat_init(void)
{
	if (!gpio_is_ready_dt(&led)) {
		return -ENODEV;
	}
	gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);
	k_timer_start(&period_timer, K_NO_WAIT, K_MSEC(CONFIG_RCTREE_HEARTBEAT_PERIOD_MS));
	return 0;
}

/* before main() and before any other application init */
SYS_INIT(heartbeat_init, APPLICATION, 0);
