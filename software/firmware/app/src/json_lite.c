/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "json_lite.h"

/* pointer to the value of a top-level "key", or NULL */
static const char *find_value(const char *js, const char *key)
{
	size_t klen = strlen(key);
	int depth = 0;
	bool in_str = false;

	for (const char *p = js; *p; p++) {
		if (in_str) {
			if (*p == '\\' && p[1]) {
				p++;
			} else if (*p == '"') {
				in_str = false;
			}
			continue;
		}
		switch (*p) {
		case '{':
		case '[':
			depth++;
			break;
		case '}':
		case ']':
			depth--;
			break;
		case '"':
			if (depth == 1 && strncmp(p + 1, key, klen) == 0 && p[1 + klen] == '"') {
				const char *q = p + 2 + klen;

				while (*q == ' ' || *q == '\t') {
					q++;
				}
				if (*q == ':') {
					q++;
					while (*q == ' ' || *q == '\t') {
						q++;
					}
					return q;
				}
			}
			in_str = true;
			break;
		default:
			break;
		}
	}
	return NULL;
}

bool jl_get_str(const char *js, const char *key, char *out, size_t out_size)
{
	const char *v = find_value(js, key);
	size_t n = 0;

	if (v == NULL || *v != '"' || out_size == 0) {
		return false;
	}
	for (v++; *v && *v != '"'; v++) {
		if (n + 1 >= out_size) {
			return false;
		}
		out[n++] = *v;
	}
	out[n] = '\0';
	return *v == '"';
}

bool jl_get_int(const char *js, const char *key, int32_t *out)
{
	const char *v = find_value(js, key);
	char *end;
	long x;

	if (v == NULL) {
		return false;
	}
	x = strtol(v, &end, 0);
	if (end == v) {
		return false;
	}
	*out = (int32_t)x;
	return true;
}

bool jl_get_bool(const char *js, const char *key, bool *out)
{
	const char *v = find_value(js, key);

	if (v == NULL) {
		return false;
	}
	if (strncmp(v, "true", 4) == 0 || *v == '1') {
		*out = true;
		return true;
	}
	if (strncmp(v, "false", 5) == 0 || *v == '0') {
		*out = false;
		return true;
	}
	return false;
}

void jl_init(struct jl_out *o, char *buf, size_t size)
{
	o->buf = buf;
	o->size = size;
	o->len = 0;
	o->overflow = false;
	buf[0] = '\0';
}

void jl_raw(struct jl_out *o, const char *fmt, ...)
{
	va_list ap;
	int n;

	if (o->overflow) {
		return;
	}
	va_start(ap, fmt);
	n = vsnprintf(o->buf + o->len, o->size - o->len, fmt, ap);
	va_end(ap);
	if (n < 0 || (size_t)n >= o->size - o->len) {
		o->overflow = true;
		o->buf[o->len] = '\0';
		return;
	}
	o->len += n;
}

void jl_fixed(struct jl_out *o, int32_t v, int digits)
{
	int32_t div = 1;

	for (int i = 0; i < digits; i++) {
		div *= 10;
	}
	if (v < 0) {
		jl_raw(o, "-");
		v = -v;
	}
	if (digits == 0) {
		jl_raw(o, "%d", (int)v);
	} else {
		jl_raw(o, "%d.%0*d", (int)(v / div), digits, (int)(v % div));
	}
}
