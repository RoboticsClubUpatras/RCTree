/*
 * Lumissil IS31FL3246 36-channel LED driver - extended API.
 *
 * The device also implements the standard Zephyr LED API
 * (led_set_brightness() 0..100 %, led_write_channels() 8-bit raw,
 * led_on()/led_off()). The functions below expose the full 10-bit PWM
 * resolution and the global current registers.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef RCTREE_DRIVERS_LED_IS31FL3246_H_
#define RCTREE_DRIVERS_LED_IS31FL3246_H_

#include <stdbool.h>
#include <stdint.h>
#include <zephyr/device.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Number of output channels (OUT1..OUT36 -> 0..35) */
#define IS31FL3246_CHANNELS 36U

/** Full-scale PWM value (10-bit) */
#define IS31FL3246_PWM_MAX 1023U

/** Current group of a channel: 0 = G (OUT1,4..), 1 = R (OUT2,5..), 2 = B */
#define IS31FL3246_CH_GROUP(ch) ((ch) % 3U)

/**
 * @brief Write 10-bit PWM values to consecutive channels and latch them.
 *
 * @param dev    IS31FL3246 device
 * @param start  first channel (0..35)
 * @param count  number of channels
 * @param pwm    values, 0..IS31FL3246_PWM_MAX (larger values are clamped)
 *
 * @retval 0 on success, -EINVAL on bad range, -ENODEV if the chip is absent
 *         (re-probed at most every CONFIG_IS31FL3246_RETRY_MS), other
 *         negative errno on bus error.
 */
int is31fl3246_write_pwm(const struct device *dev, uint8_t start, uint8_t count,
			 const uint16_t *pwm);

/**
 * @brief Set the three global current control registers (0..255 each).
 *
 * I_OUT(group) = I_OUT(MAX) * gcc / 256.
 */
int is31fl3246_set_global_current(const struct device *dev, uint8_t r, uint8_t g, uint8_t b);

/**
 * @brief Full-scale (PWM = max) current of one channel in microamps,
 *        including the current global current setting of its group.
 */
uint32_t is31fl3246_channel_max_ua(const struct device *dev, uint8_t channel);

/**
 * @brief true if the chip answered and is configured. Absent chips are
 *        re-probed automatically on writes (hot-plug).
 */
bool is31fl3246_is_present(const struct device *dev);

/**
 * @brief Enter (true) or leave (false) software shutdown.
 */
int is31fl3246_shutdown(const struct device *dev, bool shutdown);

#ifdef __cplusplus
}
#endif

#endif /* RCTREE_DRIVERS_LED_IS31FL3246_H_ */
