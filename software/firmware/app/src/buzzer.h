/*
 * Buzzer LS1 (magnetic, ~2.7 kHz resonance) driven by Q1 from TIM15_CH1 / PA2.
 *
 * Three ways to make sound, newest request wins:
 *   - tone:   square wave, any frequency
 *   - notes:  a sequence "freq:ms,freq:ms,..." (freq 0 = rest)
 *   - PCM:    8 kHz unsigned 8-bit mono samples, played through a 64 kHz
 *             PWM carrier (the buzzer coil low-passes it)
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_BUZZER_H_
#define RCTREE_BUZZER_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define BUZZER_PCM_RATE 8000

struct buzzer_stats {
	bool playing;           /* any sound active */
	bool pcm;               /* PCM stream active */
	uint8_t volume;         /* 0..100 */
	uint16_t pcm_buffered;  /* samples queued */
	uint16_t pcm_capacity;
	uint32_t pcm_underruns;
	uint32_t pcm_overruns;  /* samples dropped because the buffer was full */
};

int buzzer_init(void);

/** 0..100, applies to everything */
void buzzer_set_volume(uint8_t percent);

/** Square wave; ms = 0 plays until buzzer_stop() */
int buzzer_tone(uint32_t freq_hz, uint32_t ms);

/** Parse and play "freq:ms,freq:ms,..." (up to 64 notes, freq 0 = rest) */
int buzzer_notes(const char *seq);

void buzzer_stop(void);

/**
 * Queue PCM samples (u8, 128 = silence, 8 kHz). Starts playback when enough
 * is buffered; stops by itself when the buffer runs dry.
 * @return number of samples accepted
 */
size_t buzzer_pcm_write(const uint8_t *samples, size_t n);

void buzzer_get_stats(struct buzzer_stats *st);

#endif
