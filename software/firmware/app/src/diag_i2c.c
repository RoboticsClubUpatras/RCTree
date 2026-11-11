/*
 * Boot-time I2C bus scan, logged over RTT. Shows which devices answer on
 * each bus (e.g. a half board not plugged in, a DNP part, wrong address).
 * Non-blocking: a missing device is just a NACK; bus timeouts are capped
 * by CONFIG_I2C_STM32_TRANSFER_TIMEOUT_MSEC.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdio.h>

#include <zephyr/device.h>
#include <zephyr/drivers/i2c.h>
#include <zephyr/logging/log.h>

#include "diag.h"

LOG_MODULE_REGISTER(diag_i2c, LOG_LEVEL_INF);

static void scan(const struct device *bus, const char *what)
{
	char line[96];
	int pos = 0;
	int found = 0;

	if (!device_is_ready(bus)) {
		LOG_WRN("%s (%s): bus not ready", bus->name, what);
		return;
	}
	line[0] = '\0';
	for (uint16_t addr = 0x08; addr <= 0x77; addr++) {
		uint8_t b;

		if (i2c_read(bus, &b, 1, addr) == 0) {
			found++;
			if (pos < (int)sizeof(line) - 6) {
				pos += snprintf(&line[pos], sizeof(line) - pos, " 0x%02x", addr);
			}
		}
	}
	LOG_INF("%s (%s): %d device(s):%s", bus->name, what, found, found ? line : " none");
}

void diag_i2c_scan(void)
{
	scan(DEVICE_DT_GET(DT_NODELABEL(i2c1)), "main: LED 0x33, VEML7700 0x10");
	scan(DEVICE_DT_GET(DT_NODELABEL(i2c2)), "right half J4: LED 0x33");
	scan(DEVICE_DT_GET(DT_NODELABEL(i2c3)), "left half J5: LED 0x33");
}
