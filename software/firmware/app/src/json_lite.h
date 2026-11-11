/*
 * Tiny JSON helpers for the control protocol (flat request objects).
 *
 * Reading: look up a top-level key in a NUL-terminated object. Values are
 * numbers, true/false, or strings without escapes (the protocol never needs
 * escapes: names, hex colours, note sequences).
 * Writing: append to a fixed buffer, tracking overflow.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_JSON_LITE_H_
#define RCTREE_JSON_LITE_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool jl_get_str(const char *js, const char *key, char *out, size_t out_size);
bool jl_get_int(const char *js, const char *key, int32_t *out);
bool jl_get_bool(const char *js, const char *key, bool *out);

struct jl_out {
	char *buf;
	size_t size;
	size_t len;
	bool overflow;
};

void jl_init(struct jl_out *o, char *buf, size_t size);
/** printf-style raw append */
void jl_raw(struct jl_out *o, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
/** append "<int>.<frac>" for a value scaled by 10^digits (e.g. 315, 1 -> 31.5) */
void jl_fixed(struct jl_out *o, int32_t v, int digits);

#endif
