/*
 * Live (external) LED control arbitration.
 *
 * A network source that writes pixels claims the LEDs: the effect engine
 * is paused and frames are pushed with live_show(). A claim with a timeout
 * (DDP streaming) ends automatically when no frame arrives for that long;
 * a claim without timeout (manual pixel commands) lasts until live_release().
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_LIVE_H_
#define RCTREE_LIVE_H_

#include <stdint.h>

enum live_src {
	LIVE_NONE = 0,
	LIVE_CTRL, /* JSON pixel/fill commands */
	LIVE_DDP,  /* DDP stream */
};

/** Take over the LEDs (or refresh an existing claim). timeout_ms 0 = no timeout */
void live_claim(enum live_src src, uint32_t timeout_ms);

/** Give the LEDs back to the effect engine */
void live_release(void);

enum live_src live_source(void);
const char *live_source_name(void);

/** Push the framebuffer to the LEDs from a work queue (coalesced) */
void live_show(void);

uint32_t live_frames(void);

#endif
