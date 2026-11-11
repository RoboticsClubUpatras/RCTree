/*
 * Buzzer driver on TIM15 (LL, own interrupt). See buzzer.h.
 *
 * TIM15 is used directly instead of the Zephyr PWM driver because PCM
 * playback needs a per-sample update interrupt: with a 64 kHz carrier
 * (ARR = 999 at 64 MHz) and the repetition counter set to 7, the update
 * interrupt fires at exactly 8 kHz and loads the next sample into CCR1.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>
#include <stdlib.h>

#include <zephyr/drivers/pinctrl.h>
#include <zephyr/irq.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/ring_buffer.h>

#include <stm32_ll_bus.h>
#include <stm32_ll_tim.h>

#include "buzzer.h"

LOG_MODULE_REGISTER(buzzer, LOG_LEVEL_INF);

#define TIM_NODE   DT_NODELABEL(timers15)
#define PWM_NODE   DT_NODELABEL(pwm15)
#define TIM        ((TIM_TypeDef *)DT_REG_ADDR(TIM_NODE))
#define TIM_CLK_HZ 64000000U

#define PCM_ARR       999U /* 64 kHz carrier */
#define PCM_RCR       7U   /* update every 8 periods -> 8 kHz */
#define PCM_BUF       4096 /* 512 ms */
#define PCM_PREFILL   400  /* 50 ms before starting */
#define MAX_NOTES     64

BUILD_ASSERT(TIM_CLK_HZ / (PCM_ARR + 1) / (PCM_RCR + 1) == BUZZER_PCM_RATE);

PINCTRL_DT_DEFINE(PWM_NODE);

enum mode {
	MODE_OFF,
	MODE_TONE,
	MODE_PCM,
};

static volatile enum mode mode;
static uint8_t volume = 50;
static volatile uint32_t pcm_scale; /* CCR = sample * pcm_scale >> 16 */

RING_BUF_DECLARE(pcm_rb, PCM_BUF);
static struct k_spinlock pcm_lock;
static volatile uint32_t underruns, overruns;
static volatile uint16_t dry_count;
static uint16_t quiet_count;
static uint16_t env; /* output envelope, 0..ENV_MAX */

#define SILENCE_LEVEL   2   /* |sample - 128| at or below this is silence */
#define SILENCE_SAMPLES 400 /* 50 ms */
/* PCM sits at 50 % duty around silence: fade that DC in/out instead of
 * stepping it, so starting/stopping and the silence gate do not click */
#define ENV_MAX  256
#define ENV_UP   8   /* 32 samples = 4 ms */
#define ENV_DOWN 4   /* 64 samples = 8 ms */

struct note {
	uint16_t freq;
	uint16_t ms;
};
static struct note notes[MAX_NOTES];
static int note_count, note_pos;

static void tone_end_fn(struct k_work *w);
static void notes_step_fn(struct k_work *w);
static K_WORK_DELAYABLE_DEFINE(tone_end_work, tone_end_fn);
static K_WORK_DELAYABLE_DEFINE(notes_work, notes_step_fn);

/* ---- timer ---------------------------------------------------------------- */

/*
 * Silence the buzzer for real: force the output low *now* (a stopped timer
 * freezes its output at the current level, and CCR writes are preloaded,
 * so just writing 0 and stopping could leave Q1 switched on), then stop.
 */
static void tim_off(void)
{
	LL_TIM_DisableIT_UPDATE(TIM);
	LL_TIM_OC_SetMode(TIM, LL_TIM_CHANNEL_CH1, LL_TIM_OCMODE_FORCED_INACTIVE);
	LL_TIM_DisableCounter(TIM);
	LL_TIM_OC_SetCompareCH1(TIM, 0);
	mode = MODE_OFF;
}

/* set period and duty (0..1000 permille of 50 % max) and start */
static void tim_square(uint32_t freq_hz)
{
	uint32_t ticks = TIM_CLK_HZ / freq_hz;
	uint32_t psc = ticks / 65536U;
	uint32_t arr = ticks / (psc + 1U) - 1U;
	/* volume 100 -> 50 % duty (loudest for a square wave) */
	uint32_t ccr = (arr + 1U) * volume / 200U;

	LL_TIM_DisableIT_UPDATE(TIM);
	LL_TIM_SetPrescaler(TIM, psc);
	LL_TIM_SetAutoReload(TIM, arr);
	LL_TIM_SetRepetitionCounter(TIM, 0);
	LL_TIM_OC_SetCompareCH1(TIM, ccr);
	LL_TIM_GenerateEvent_UPDATE(TIM);
	LL_TIM_OC_SetMode(TIM, LL_TIM_CHANNEL_CH1, LL_TIM_OCMODE_PWM1);
	LL_TIM_EnableCounter(TIM);
}

static void pcm_start(void)
{
	LL_TIM_DisableCounter(TIM);
	LL_TIM_SetPrescaler(TIM, 0);
	LL_TIM_SetAutoReload(TIM, PCM_ARR);
	LL_TIM_SetRepetitionCounter(TIM, PCM_RCR);
	LL_TIM_OC_SetCompareCH1(TIM, 0);
	LL_TIM_GenerateEvent_UPDATE(TIM);
	LL_TIM_ClearFlag_UPDATE(TIM);
	dry_count = 0;
	quiet_count = 0;
	env = 0;
	mode = MODE_PCM;
	LL_TIM_OC_SetMode(TIM, LL_TIM_CHANNEL_CH1, LL_TIM_OCMODE_PWM1);
	LL_TIM_EnableIT_UPDATE(TIM);
	LL_TIM_EnableCounter(TIM);
}

static void tim15_isr(const void *arg)
{
	uint8_t s;

	ARG_UNUSED(arg);
	LL_TIM_ClearFlag_UPDATE(TIM);
	if (mode != MODE_PCM) {
		return;
	}

	K_SPINLOCK(&pcm_lock) {
		if (ring_buf_get(&pcm_rb, &s, 1) == 1) {
			dry_count = 0;
			/* silence gate: 50 ms of (near) silence -> fade to no PWM at
			 * all, so pauses do not hold a DC current in the coil */
			if (s >= 128 - SILENCE_LEVEL && s <= 128 + SILENCE_LEVEL) {
				if (quiet_count < SILENCE_SAMPLES) {
					quiet_count++;
				}
			} else {
				quiet_count = 0;
			}
			if (quiet_count >= SILENCE_SAMPLES) {
				env = env > ENV_DOWN ? env - ENV_DOWN : 0;
			} else {
				env = MIN(ENV_MAX, env + ENV_UP);
			}
			LL_TIM_OC_SetCompareCH1(TIM, (((s * pcm_scale) >> 16) * env) >> 8);
		} else {
			LL_TIM_OC_SetCompareCH1(TIM, 0);
			if (dry_count == 0) {
				underruns++;
			}
			/* 100 ms without data: stream ended */
			if (++dry_count >= BUZZER_PCM_RATE / 10) {
				tim_off();
			}
		}
	}
}

/* ---- API ------------------------------------------------------------------ */

static void update_scale(void)
{
	/* full range: sample 0..255 -> 0..100 % duty at volume 100. Silence
	 * (128) is 50 % duty, the same mean coil current as the loudest tone. */
	pcm_scale = ((PCM_ARR + 1U) * 65536U / 256U) * volume / 100U;
}

void buzzer_set_volume(uint8_t percent)
{
	volume = MIN(percent, 100);
	update_scale();
}

static void stop_sequences(void)
{
	(void)k_work_cancel_delayable(&tone_end_work);
	(void)k_work_cancel_delayable(&notes_work);
	note_count = 0;
}

void buzzer_stop(void)
{
	stop_sequences();
	K_SPINLOCK(&pcm_lock) {
		ring_buf_reset(&pcm_rb);
		tim_off();
	}
}

static void tone_end_fn(struct k_work *w)
{
	ARG_UNUSED(w);
	if (mode == MODE_TONE) {
		tim_off();
	}
}

static void play_freq(uint32_t freq)
{
	if (freq == 0 || volume == 0) {
		tim_off();
		return;
	}
	mode = MODE_TONE;
	tim_square(CLAMP(freq, 20U, 20000U));
}

int buzzer_tone(uint32_t freq_hz, uint32_t ms)
{
	if (freq_hz > 20000) {
		return -EINVAL;
	}
	stop_sequences();
	play_freq(freq_hz);
	if (ms) {
		k_work_reschedule(&tone_end_work, K_MSEC(ms));
	}
	return 0;
}

static void notes_step_fn(struct k_work *w)
{
	ARG_UNUSED(w);
	if (note_pos >= note_count) {
		tim_off();
		return;
	}
	play_freq(notes[note_pos].freq);
	k_work_reschedule(&notes_work, K_MSEC(notes[note_pos].ms));
	note_pos++;
}

int buzzer_notes(const char *seq)
{
	int n = 0;
	const char *p = seq;

	stop_sequences();
	while (*p && n < MAX_NOTES) {
		char *end;
		long f = strtol(p, &end, 10);

		if (end == p || *end != ':') {
			return -EINVAL;
		}
		p = end + 1;
		long ms = strtol(p, &end, 10);

		if (end == p || f < 0 || f > 20000 || ms <= 0 || ms > 10000) {
			return -EINVAL;
		}
		notes[n].freq = (uint16_t)f;
		notes[n].ms = (uint16_t)ms;
		n++;
		p = end;
		while (*p == ',' || *p == ' ') {
			p++;
		}
	}
	note_count = n;
	note_pos = 0;
	k_work_reschedule(&notes_work, K_NO_WAIT);
	return n;
}

size_t buzzer_pcm_write(const uint8_t *samples, size_t n)
{
	size_t put;
	bool start = false;

	if (mode != MODE_PCM) {
		stop_sequences();
	}
	K_SPINLOCK(&pcm_lock) {
		put = ring_buf_put(&pcm_rb, samples, n);
		overruns += n - put;
		start = mode != MODE_PCM && ring_buf_size_get(&pcm_rb) >= PCM_PREFILL;
	}
	if (start) {
		pcm_start();
	}
	return put;
}

void buzzer_get_stats(struct buzzer_stats *st)
{
	K_SPINLOCK(&pcm_lock) {
		st->playing = mode != MODE_OFF;
		st->pcm = mode == MODE_PCM;
		st->volume = volume;
		st->pcm_buffered = ring_buf_size_get(&pcm_rb);
		st->pcm_capacity = PCM_BUF;
		st->pcm_underruns = underruns;
		st->pcm_overruns = overruns;
	}
}

int buzzer_init(void)
{
	int ret = pinctrl_apply_state(PINCTRL_DT_DEV_CONFIG_GET(PWM_NODE), PINCTRL_STATE_DEFAULT);

	if (ret < 0) {
		return ret;
	}

	LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_TIM15);

	LL_TIM_SetCounterMode(TIM, LL_TIM_COUNTERMODE_UP);
	LL_TIM_EnableARRPreload(TIM);
	LL_TIM_OC_SetMode(TIM, LL_TIM_CHANNEL_CH1, LL_TIM_OCMODE_PWM1);
	LL_TIM_OC_EnablePreload(TIM, LL_TIM_CHANNEL_CH1);
	LL_TIM_OC_SetPolarity(TIM, LL_TIM_CHANNEL_CH1, LL_TIM_OCPOLARITY_HIGH);
	LL_TIM_CC_EnableChannel(TIM, LL_TIM_CHANNEL_CH1);
	LL_TIM_EnableAllOutputs(TIM); /* MOE: TIM15 has a break/dead-time unit */
	tim_off();

	update_scale();
	IRQ_CONNECT(DT_IRQN(TIM_NODE), 2, tim15_isr, NULL, 0);
	irq_enable(DT_IRQN(TIM_NODE));
	return 0;
}
