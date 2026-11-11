/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <string.h>

#include <zephyr/drivers/i2c.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>

#include <stm32_ll_adc.h>
#include <stm32_ll_bus.h>

#if IS_ENABLED(CONFIG_SENSOR)
#include <zephyr/drivers/sensor.h>
#endif

#include "sensors.h"

LOG_MODULE_REGISTER(sensors, LOG_LEVEL_INF);

static K_MUTEX_DEFINE(lock);
static struct sensor_data data;

/* ---- VEML7700 (own minimal driver: ~4 KB less than the sensor subsystem) -- */

#define VEML_NODE        DT_NODELABEL(veml7700)
#define VEML_REG_CONF    0x00
#define VEML_REG_ALS     0x04
#define VEML_GAIN_X1     (0x0 << 11)
#define VEML_GAIN_X1_8   (0x2 << 11)
#define VEML_IT_100MS    (0x0 << 6)
/* lx per count at gain x1, IT 100 ms (Vishay app note, rev. 2021) */
#define VEML_RES_X1_ULX  67200

#if DT_NODE_HAS_STATUS_OKAY(VEML_NODE)
static const struct i2c_dt_spec veml = I2C_DT_SPEC_GET(VEML_NODE);
#endif
static bool veml_low_gain;

static int veml_write(uint8_t reg, uint16_t val)
{
#if DT_NODE_HAS_STATUS_OKAY(VEML_NODE)
	uint8_t buf[3] = {reg, val & 0xFF, val >> 8};

	return i2c_write_dt(&veml, buf, sizeof(buf));
#else
	return -ENODEV;
#endif
}

static int veml_read(uint8_t reg, uint16_t *val)
{
#if DT_NODE_HAS_STATUS_OKAY(VEML_NODE)
	uint8_t buf[2];
	int ret = i2c_write_read_dt(&veml, &reg, 1, buf, 2);

	*val = sys_get_le16(buf);
	return ret;
#else
	return -ENODEV;
#endif
}

static int veml_configure(bool low_gain)
{
	veml_low_gain = low_gain;
	return veml_write(VEML_REG_CONF,
			  (low_gain ? VEML_GAIN_X1_8 : VEML_GAIN_X1) | VEML_IT_100MS);
}

static void veml_update(struct sensor_data *d)
{
	uint16_t raw;

	if (!d->light_present) {
		return;
	}
	if (veml_read(VEML_REG_ALS, &raw) < 0) {
		d->light_ok = false;
		d->errors++;
		(void)veml_configure(veml_low_gain); /* re-init after a glitch */
		return;
	}
	d->light_ok = true;
	d->light_raw = raw;
	d->light_gain_x8 = veml_low_gain ? 1 : 8;
	/* lux = raw * res; res is 8x larger at gain 1/8 */
	d->lux_milli = (uint32_t)(((uint64_t)raw * VEML_RES_X1_ULX * (veml_low_gain ? 8 : 1)) /
				  1000U);

	/* simple auto range; takes effect on the next 100 ms integration */
	if (!veml_low_gain && raw > 60000) {
		(void)veml_configure(true);
	} else if (veml_low_gain && raw < 5000) {
		(void)veml_configure(false);
	}
}

/* ---- MCU die temperature and VDDA (ADC, register level via LL) ------------- */

static int adc_init(void)
{
	LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_ADC);
	if (LL_ADC_IsEnabled(ADC1)) {
		return 0;
	}
	LL_ADC_SetClock(ADC1, LL_ADC_CLOCK_SYNC_PCLK_DIV4); /* 16 MHz */
	LL_ADC_EnableInternalRegulator(ADC1);
	k_busy_wait(LL_ADC_DELAY_INTERNAL_REGUL_STAB_US);

	LL_ADC_StartCalibration(ADC1);
	while (LL_ADC_IsCalibrationOnGoing(ADC1)) {
	}
	k_busy_wait(10);

	LL_ADC_SetCommonPathInternalCh(__LL_ADC_COMMON_INSTANCE(ADC1),
				       LL_ADC_PATH_INTERNAL_VREFINT |
				       LL_ADC_PATH_INTERNAL_TEMPSENSOR);
	k_busy_wait(LL_ADC_DELAY_TEMPSENSOR_STAB_US);

	/* temp sensor needs >= 5 us sampling: 160.5 cycles at 16 MHz = 10 us */
	LL_ADC_SetSamplingTimeCommonChannels(ADC1, LL_ADC_SAMPLINGTIME_COMMON_1,
					     LL_ADC_SAMPLINGTIME_160CYCLES_5);
	LL_ADC_SetChannelSamplingTime(ADC1, LL_ADC_CHANNEL_VREFINT, LL_ADC_SAMPLINGTIME_COMMON_1);
	LL_ADC_SetChannelSamplingTime(ADC1, LL_ADC_CHANNEL_TEMPSENSOR,
				      LL_ADC_SAMPLINGTIME_COMMON_1);

	LL_ADC_ClearFlag_ADRDY(ADC1);
	LL_ADC_Enable(ADC1);
	for (int i = 0; i < 1000 && !LL_ADC_IsActiveFlag_ADRDY(ADC1); i++) {
		k_busy_wait(1);
	}
	return LL_ADC_IsActiveFlag_ADRDY(ADC1) ? 0 : -EIO;
}

static int adc_read(uint32_t channel, uint16_t *out)
{
	LL_ADC_ClearFlag_CCRDY(ADC1);
	LL_ADC_REG_SetSequencerChannels(ADC1, channel);
	for (int i = 0; i < 1000 && !LL_ADC_IsActiveFlag_CCRDY(ADC1); i++) {
		k_busy_wait(1);
	}
	LL_ADC_ClearFlag_EOC(ADC1);
	LL_ADC_REG_StartConversion(ADC1);
	for (int i = 0; i < 1000 && !LL_ADC_IsActiveFlag_EOC(ADC1); i++) {
		k_busy_wait(1);
	}
	if (!LL_ADC_IsActiveFlag_EOC(ADC1)) {
		return -ETIMEDOUT;
	}
	*out = LL_ADC_REG_ReadConversionData12(ADC1);
	return 0;
}

static void mcu_update(struct sensor_data *d)
{
	uint16_t vref_raw, ts_raw;

	if (adc_read(LL_ADC_CHANNEL_VREFINT, &vref_raw) < 0 ||
	    adc_read(LL_ADC_CHANNEL_TEMPSENSOR, &ts_raw) < 0 || vref_raw == 0) {
		d->mcu_ok = false;
		d->errors++;
		return;
	}
	d->vdda_mv = __LL_ADC_CALC_VREFANALOG_VOLTAGE(vref_raw, LL_ADC_RESOLUTION_12B);
	/* in 0.1 degC: scale raw by 10 and interpolate the two factory points */
	{
		int32_t ts = (int32_t)ts_raw * d->vdda_mv / TEMPSENSOR_CAL_VREFANALOG;
		int32_t c1 = *TEMPSENSOR_CAL1_ADDR, c2 = *TEMPSENSOR_CAL2_ADDR;

		d->mcu_temp_dc = (int16_t)(((ts - c1) * (TEMPSENSOR_CAL2_TEMP - TEMPSENSOR_CAL1_TEMP) *
					    10) / (c2 - c1) + TEMPSENSOR_CAL1_TEMP * 10);
	}
	d->mcu_ok = true;
}

/* ---- DNP-aware optional sensors (Zephyr sensor drivers) -------------------- */

#if IS_ENABLED(CONFIG_SENSOR) && DT_NODE_HAS_STATUS_OKAY(DT_NODELABEL(bme688))
#define HAVE_ENV 1
static const struct device *const env_dev = DEVICE_DT_GET(DT_NODELABEL(bme688));

static void env_update(struct sensor_data *d)
{
	struct sensor_value v;

	d->env_ok = sensor_sample_fetch(env_dev) == 0;
	if (!d->env_ok) {
		d->errors++;
		return;
	}
	sensor_channel_get(env_dev, SENSOR_CHAN_AMBIENT_TEMP, &v);
	d->env_temp_dc = v.val1 * 10 + v.val2 / 100000;
	sensor_channel_get(env_dev, SENSOR_CHAN_PRESS, &v); /* kPa */
	d->env_press_pa = v.val1 * 1000 + v.val2 / 1000;
	sensor_channel_get(env_dev, SENSOR_CHAN_HUMIDITY, &v);
	d->env_hum_pm = v.val1 * 10 + v.val2 / 100000;
	sensor_channel_get(env_dev, SENSOR_CHAN_GAS_RES, &v);
	d->env_gas_ohm = v.val1;
}
#endif

#if IS_ENABLED(CONFIG_SENSOR) && DT_NODE_HAS_STATUS_OKAY(DT_NODELABEL(imu))
#define HAVE_IMU 1
static const struct device *const imu_dev = DEVICE_DT_GET(DT_NODELABEL(imu));

static void imu_update(struct sensor_data *d)
{
	struct sensor_value v[3];

	d->imu_ok = sensor_sample_fetch(imu_dev) == 0;
	if (!d->imu_ok) {
		d->errors++;
		return;
	}
	sensor_channel_get(imu_dev, SENSOR_CHAN_ACCEL_XYZ, v); /* m/s^2 */
	for (int i = 0; i < 3; i++) {
		d->accel_mg[i] = (int32_t)(sensor_value_to_milli(&v[i]) * 1000 / 9807);
	}
	sensor_channel_get(imu_dev, SENSOR_CHAN_GYRO_XYZ, v); /* rad/s */
	for (int i = 0; i < 3; i++) {
		d->gyro_mdps[i] = (int32_t)(sensor_value_to_milli(&v[i]) * 57296 / 1000);
	}
}
#endif

/* ---- API ------------------------------------------------------------------ */

void sensors_update(void)
{
	struct sensor_data d;

	k_mutex_lock(&lock, K_FOREVER);
	d = data;
	k_mutex_unlock(&lock);

	veml_update(&d);
	mcu_update(&d);
#ifdef HAVE_ENV
	env_update(&d);
#endif
#ifdef HAVE_IMU
	imu_update(&d);
#endif
	d.updates++;

	k_mutex_lock(&lock, K_FOREVER);
	data = d;
	k_mutex_unlock(&lock);
}

void sensors_get(struct sensor_data *out)
{
	k_mutex_lock(&lock, K_FOREVER);
	*out = data;
	k_mutex_unlock(&lock);
}

int sensors_init(void)
{
	data.light_present = veml_configure(false) == 0;
	if (!data.light_present) {
		LOG_WRN("VEML7700 not answering");
	}
#ifdef HAVE_ENV
	data.env_present = device_is_ready(env_dev);
#endif
#ifdef HAVE_IMU
	data.imu_present = device_is_ready(imu_dev);
#endif
	if (adc_init() < 0) {
		LOG_ERR("ADC init failed");
	}
	return 0;
}
