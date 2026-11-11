/*
 * Lumissil IS31FL3246 36-channel constant-current LED driver.
 *
 * Datasheet: https://www.lumissil.com/assets/pdf/core/IS31FL3246_DS.pdf
 *
 * Operating mode set by this driver:
 *  - 36 channel mode (RGBM = 0), each output has its own PWM register
 *  - 10-bit high frequency PWM at 32 kHz (PMS = 1), low frequency PWM
 *    disabled per channel (FMS = 01, "HFP only")  -> flicker free, no hum
 *  - global current per colour group from devicetree
 *
 * Absent / unplugged chips never block: device init succeeds as long as
 * the I2C bus is usable, the chip is configured lazily on the first write,
 * and after a bus error it is retried at most every
 * CONFIG_IS31FL3246_RETRY_MS (writes in between return -ENODEV at once).
 * So a half board can be plugged in at runtime.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#define DT_DRV_COMPAT issi_is31fl3246

#include <errno.h>
#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/i2c.h>
#include <zephyr/drivers/led.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/util.h>

#include <drivers/led/is31fl3246.h>

LOG_MODULE_REGISTER(is31fl3246, CONFIG_LED_LOG_LEVEL);

/* Registers */
#define REG_CONTROL     0x00
#define REG_HFP_BASE    0x01 /* OUTn: HFP_L = 0x01 + 2(n-1), HFP_H = 0x02 + 2(n-1) */
#define REG_LFP_BASE    0x49 /* OUTn: 0x49 + (n-1) */
#define REG_UPDATE      0x6D
#define REG_GCC_G       0x6E
#define REG_GCC_R       0x6F
#define REG_GCC_B       0x70
#define REG_PHASE       0x71
#define REG_RESET       0x7F

/* Control register bits */
#define CTRL_SSD        BIT(0) /* 1 = normal operation */
#define CTRL_PMS_10BIT  BIT(1)
#define CTRL_HFPS_32K   (0U << 4)
#define CTRL_RGBM       BIT(6)

/* HFP_H byte: D3:D2 = FMS, D1:D0 = PWM[9:8] */
#define HFPH_FMS_HFP_ONLY (1U << 2)

/* Phase register */
#define PHASE_PDE       BIT(7)
#define PHASE_HLS       BIT(6)
#define PHASE_PS_ALL    0x3F

/* I_OUT(MAX) = 78.25 * 0.97 V / R_ISET  ->  in uA: 75902500 / R */
#define IOUT_MAX_UA(r_ohm) (75902500U / (r_ohm))

struct is31fl3246_config {
	struct i2c_dt_spec i2c;
	struct gpio_dt_spec sdb;
	uint32_t riset_ohms;
	uint8_t gcc_init[3]; /* R, G, B */
	bool phase_delay;
};

struct is31fl3246_data {
	struct k_mutex lock;
	uint8_t gcc[3];         /* R, G, B */
	uint8_t ctrl;
	bool configured;        /* chip answered and is set up */
	bool ever_seen;
	int64_t next_try_ms;    /* backoff for (re)configuration */
};

static int reg_write(const struct device *dev, uint8_t reg, uint8_t val)
{
	const struct is31fl3246_config *cfg = dev->config;
	uint8_t buf[2] = {reg, val};

	return i2c_write_dt(&cfg->i2c, buf, sizeof(buf));
}

static int pwm_burst(const struct device *dev, uint8_t start, uint8_t count, const uint16_t *pwm)
{
	const struct is31fl3246_config *cfg = dev->config;
	uint8_t buf[1 + 2 * IS31FL3246_CHANNELS];
	int ret;

	buf[0] = REG_HFP_BASE + 2U * start;
	for (uint8_t i = 0; i < count; i++) {
		uint16_t v = MIN(pwm[i], IS31FL3246_PWM_MAX);

		buf[1 + 2 * i] = v & 0xFFU;
		buf[2 + 2 * i] = HFPH_FMS_HFP_ONLY | (v >> 8);
	}

	ret = i2c_write_dt(&cfg->i2c, buf, 1U + 2U * count);
	if (ret < 0) {
		return ret;
	}

	return reg_write(dev, REG_UPDATE, 0x00);
}

/* Full chip setup, all outputs off. Caller holds the lock. */
static int configure(const struct device *dev)
{
	const struct is31fl3246_config *cfg = dev->config;
	struct is31fl3246_data *data = dev->data;
	static const uint16_t zero[IS31FL3246_CHANNELS];
	uint8_t gcc[4] = {REG_GCC_G, data->gcc[1], data->gcc[0], data->gcc[2]};
	int ret;

	ret = reg_write(dev, REG_RESET, 0x00);
	if (ret == 0) {
		data->ctrl = CTRL_SSD | CTRL_PMS_10BIT | CTRL_HFPS_32K;
		ret = reg_write(dev, REG_CONTROL, data->ctrl);
	}
	if (ret == 0) {
		/* 6Eh G, 6Fh R, 70h B, auto increment */
		ret = i2c_write_dt(&cfg->i2c, gcc, sizeof(gcc));
	}
	if (ret == 0) {
		ret = reg_write(dev, REG_PHASE,
				cfg->phase_delay ? (PHASE_PDE | PHASE_HLS | PHASE_PS_ALL) : 0x00);
	}
	if (ret == 0) {
		ret = pwm_burst(dev, 0, IS31FL3246_CHANNELS, zero);
	}
	return ret;
}

/* Make sure the chip is set up; never blocks longer than one attempt. */
static int ensure_configured(const struct device *dev)
{
	const struct is31fl3246_config *cfg = dev->config;
	struct is31fl3246_data *data = dev->data;
	int64_t now = k_uptime_get();
	int ret;

	if (data->configured) {
		return 0;
	}
	if (now < data->next_try_ms) {
		return -ENODEV;
	}

	ret = configure(dev);
	if (ret < 0) {
		data->next_try_ms = now + CONFIG_IS31FL3246_RETRY_MS;
		return -ENODEV;
	}

	data->configured = true;
	LOG_INF("%s: found at 0x%02x on %s%s", dev->name, cfg->i2c.addr, cfg->i2c.bus->name,
		data->ever_seen ? " (reconnected)" : "");
	data->ever_seen = true;
	return 0;
}

static void mark_lost(const struct device *dev, int err)
{
	const struct is31fl3246_config *cfg = dev->config;
	struct is31fl3246_data *data = dev->data;

	if (data->configured) {
		LOG_WRN("%s: lost (0x%02x on %s, err %d)", dev->name, cfg->i2c.addr,
			cfg->i2c.bus->name, err);
	}
	data->configured = false;
	data->next_try_ms = k_uptime_get() + CONFIG_IS31FL3246_RETRY_MS;
}

int is31fl3246_write_pwm(const struct device *dev, uint8_t start, uint8_t count,
			 const uint16_t *pwm)
{
	struct is31fl3246_data *data = dev->data;
	int ret;

	if (count == 0U) {
		return 0;
	}
	if ((uint32_t)start + count > IS31FL3246_CHANNELS) {
		return -EINVAL;
	}

	k_mutex_lock(&data->lock, K_FOREVER);
	ret = ensure_configured(dev);
	if (ret == 0) {
		ret = pwm_burst(dev, start, count, pwm);
		if (ret < 0) {
			mark_lost(dev, ret);
		}
	}
	k_mutex_unlock(&data->lock);

	return ret;
}

bool is31fl3246_is_present(const struct device *dev)
{
	const struct is31fl3246_data *data = dev->data;

	return data->configured;
}

int is31fl3246_set_global_current(const struct device *dev, uint8_t r, uint8_t g, uint8_t b)
{
	const struct is31fl3246_config *cfg = dev->config;
	struct is31fl3246_data *data = dev->data;
	uint8_t buf[4] = {REG_GCC_G, g, r, b};
	int ret = 0;

	k_mutex_lock(&data->lock, K_FOREVER);
	/* stored values are applied on (re)configuration if the chip is absent */
	data->gcc[0] = r;
	data->gcc[1] = g;
	data->gcc[2] = b;
	if (data->configured) {
		ret = i2c_write_dt(&cfg->i2c, buf, sizeof(buf));
		if (ret < 0) {
			mark_lost(dev, ret);
		}
	}
	k_mutex_unlock(&data->lock);

	return ret;
}

uint32_t is31fl3246_channel_max_ua(const struct device *dev, uint8_t channel)
{
	const struct is31fl3246_config *cfg = dev->config;
	const struct is31fl3246_data *data = dev->data;
	/* group: 0 = G, 1 = R, 2 = B ; gcc[] is stored R, G, B */
	static const uint8_t grp_to_gcc[3] = {1, 0, 2};
	uint8_t gcc = data->gcc[grp_to_gcc[IS31FL3246_CH_GROUP(channel)]];

	return (IOUT_MAX_UA(cfg->riset_ohms) * gcc) / 256U;
}

int is31fl3246_shutdown(const struct device *dev, bool shutdown)
{
	struct is31fl3246_data *data = dev->data;
	int ret;

	k_mutex_lock(&data->lock, K_FOREVER);
	ret = ensure_configured(dev);
	if (ret == 0) {
		data->ctrl = shutdown ? (data->ctrl & ~CTRL_SSD) : (data->ctrl | CTRL_SSD);
		ret = reg_write(dev, REG_CONTROL, data->ctrl);
		if (ret < 0) {
			mark_lost(dev, ret);
		}
	}
	k_mutex_unlock(&data->lock);

	return ret;
}

/* ---- standard Zephyr LED API ------------------------------------------- */

static int is31fl3246_led_set_brightness(const struct device *dev, uint32_t led, uint8_t value)
{
	uint16_t pwm;

	if (led >= IS31FL3246_CHANNELS || value > LED_BRIGHTNESS_MAX) {
		return -EINVAL;
	}
	pwm = (uint16_t)((value * IS31FL3246_PWM_MAX) / LED_BRIGHTNESS_MAX);

	return is31fl3246_write_pwm(dev, (uint8_t)led, 1, &pwm);
}

static int is31fl3246_led_write_channels(const struct device *dev, uint32_t start_channel,
					 uint32_t num_channels, const uint8_t *buf)
{
	uint16_t pwm[IS31FL3246_CHANNELS];

	if (start_channel + num_channels > IS31FL3246_CHANNELS) {
		return -EINVAL;
	}
	/* 8-bit raw -> 10-bit */
	for (uint32_t i = 0; i < num_channels; i++) {
		pwm[i] = ((uint16_t)buf[i] << 2) | (buf[i] >> 6);
	}

	return is31fl3246_write_pwm(dev, (uint8_t)start_channel, (uint8_t)num_channels, pwm);
}

static int is31fl3246_led_on(const struct device *dev, uint32_t led)
{
	return is31fl3246_led_set_brightness(dev, led, LED_BRIGHTNESS_MAX);
}

static int is31fl3246_led_off(const struct device *dev, uint32_t led)
{
	return is31fl3246_led_set_brightness(dev, led, 0);
}

static DEVICE_API(led, is31fl3246_led_api) = {
	.on = is31fl3246_led_on,
	.off = is31fl3246_led_off,
	.set_brightness = is31fl3246_led_set_brightness,
	.write_channels = is31fl3246_led_write_channels,
};

/* ---- init ------------------------------------------------------------- */

static int is31fl3246_init(const struct device *dev)
{
	const struct is31fl3246_config *cfg = dev->config;
	struct is31fl3246_data *data = dev->data;
	int ret;

	k_mutex_init(&data->lock);
	memcpy(data->gcc, cfg->gcc_init, sizeof(data->gcc));

	if (!i2c_is_ready_dt(&cfg->i2c)) {
		LOG_ERR("%s: I2C bus not ready", dev->name);
		return -ENODEV;
	}

	if (cfg->sdb.port != NULL) {
		if (!gpio_is_ready_dt(&cfg->sdb)) {
			return -ENODEV;
		}
		/* inactive = SDB high = running; rising edge also resets the I2C block */
		ret = gpio_pin_configure_dt(&cfg->sdb, GPIO_OUTPUT_INACTIVE);
		if (ret < 0) {
			return ret;
		}
		k_msleep(1);
	}

	/* First attempt now (for the boot log); absence is not an error. */
	k_mutex_lock(&data->lock, K_FOREVER);
	if (ensure_configured(dev) < 0) {
		LOG_WRN("%s: no answer at 0x%02x on %s, will retry every %d ms", dev->name,
			cfg->i2c.addr, cfg->i2c.bus->name, CONFIG_IS31FL3246_RETRY_MS);
	}
	k_mutex_unlock(&data->lock);

	return 0;
}

#define IS31FL3246_DEFINE(inst)                                                                    \
	BUILD_ASSERT(DT_INST_PROP(inst, issi_riset_ohms) >= 3000,                                  \
		     "IS31FL3246: R_ISET must be >= 3k");                                          \
	static const struct is31fl3246_config is31fl3246_cfg_##inst = {                            \
		.i2c = I2C_DT_SPEC_INST_GET(inst),                                                 \
		.sdb = GPIO_DT_SPEC_INST_GET_OR(inst, sdb_gpios, {0}),                             \
		.riset_ohms = DT_INST_PROP(inst, issi_riset_ohms),                                 \
		.gcc_init = {DT_INST_PROP(inst, issi_global_current_r),                            \
			     DT_INST_PROP(inst, issi_global_current_g),                            \
			     DT_INST_PROP(inst, issi_global_current_b)},                           \
		.phase_delay = DT_INST_PROP(inst, issi_phase_delay),                               \
	};                                                                                         \
	static struct is31fl3246_data is31fl3246_data_##inst;                                      \
	DEVICE_DT_INST_DEFINE(inst, is31fl3246_init, NULL, &is31fl3246_data_##inst,                \
			      &is31fl3246_cfg_##inst, POST_KERNEL, CONFIG_LED_INIT_PRIORITY,       \
			      &is31fl3246_led_api);

DT_INST_FOREACH_STATUS_OKAY(IS31FL3246_DEFINE)
