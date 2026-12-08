/*
 * Power-up scene kept in flash (the last 2 KiB page, scene_partition).
 *
 * A scene is either an effect with its speed and auto mode, or a colour
 * for every LED; both also keep brightness and colour correction. The
 * tree shows the saved scene at power-up instead of the Kconfig defaults.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_SCENE_STORE_H_
#define RCTREE_SCENE_STORE_H_

#include <stdbool.h>
#include <stdint.h>

#include <led_ctrl/led_color.h>

#define SCENE_MAX_PIXELS 32
#define SCENE_NAME_LEN   16

enum scene_kind {
	SCENE_NONE = 0,    /* nothing saved: Kconfig defaults */
	SCENE_EFFECT = 1,  /* effect + speed + auto */
	SCENE_COLOURS = 2, /* one colour per LED */
};

struct scene {
	enum scene_kind kind;
	char effect[SCENE_NAME_LEN];
	uint16_t speed;
	bool autoplay;
	uint8_t brightness;
	uint8_t cc[3];
	uint8_t num_pixels;
	struct led_color px[SCENE_MAX_PIXELS];
};

/** Read the saved scene. Returns false if none is saved (or it is unreadable). */
bool scene_store_load(struct scene *sc);

/** Show the saved scene, if any. Call after led_fx_start(). */
void scene_store_apply_saved(void);

/**
 * Snapshot what the tree shows now into *sc (effect or hand-set colours).
 * Returns NULL or a reason it cannot be saved (DDP stream, hidden effect).
 */
const char *scene_store_capture(struct scene *sc);

/** Save a scene (SCENE_NONE forgets it). Returns 0 or a negative errno. */
int scene_store_save(const struct scene *sc);

/** Records in the scene page, and how many fit before it is erased */
void scene_store_stats(uint32_t *used, uint32_t *capacity);

#endif
