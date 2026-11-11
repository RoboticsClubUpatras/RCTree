/*
 * On-board sensors, refreshed once per second by sensors_update().
 *
 *   VEML7700 ambient light   I2C1 0x10   fitted
 *   MCU die temperature      ADC         always (factory calibrated)
 *   MCU supply (VDDA)        ADC/VREFINT always (factory calibrated)
 *   BME688 env. sensor       I2C1 0x76   DNP on this build: compiled only
 *   LSM6DSV80X IMU           SPI1        if its devicetree node is "okay"
 *                                        (and CONFIG_SENSOR is enabled)
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_SENSORS_H_
#define RCTREE_SENSORS_H_

#include <stdbool.h>
#include <stdint.h>

struct sensor_data {
	/* VEML7700 */
	bool light_present;
	bool light_ok;
	uint32_t lux_milli;      /* lux * 1000 */
	uint16_t light_raw;
	uint8_t light_gain_x8;   /* gain * 8 (8 = x1, 1 = x1/8) */

	/* MCU */
	bool mcu_ok;
	int16_t mcu_temp_dc;     /* 0.1 degC */
	uint16_t vdda_mv;

	/* BME688 (DNP unless enabled in the devicetree) */
	bool env_present;
	bool env_ok;
	int16_t env_temp_dc;     /* 0.1 degC */
	uint32_t env_press_pa;
	uint16_t env_hum_pm;     /* 0.1 % rH */
	uint32_t env_gas_ohm;

	/* IMU (DNP unless enabled in the devicetree) */
	bool imu_present;
	bool imu_ok;
	int32_t accel_mg[3];
	int32_t gyro_mdps[3];

	uint32_t updates;
	uint32_t errors;
};

int sensors_init(void);

/** Read all present sensors (blocking, ~10 ms); call from a work queue */
void sensors_update(void);

/** Copy of the latest values */
void sensors_get(struct sensor_data *out);

#endif
