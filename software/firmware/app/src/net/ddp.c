/*
 * DDP (Distributed Display Protocol) receiver on UDP 4048.
 * http://www.3waylabs.com/ddp/
 *
 * Pixel data (RGB, 8 bit) is written into the led_ctrl framebuffer at the
 * byte offset given in the header; the frame is shown on the PUSH flag.
 * Pixel order is rctree_led_map[] (see geometry/rctree_leds.json).
 * Receiving data takes over the LEDs; after CONFIG_RCTREE_DDP_TIMEOUT_MS
 * without frames the effects resume.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdio.h>
#include <string.h>

#include <zephyr/logging/log.h>
#include <zephyr/sys/byteorder.h>

#include <led_ctrl/led_ctrl.h>

#include "../live.h"
#include "../version.h"
#include "net_apps.h"
#include "udp_svc.h"

LOG_MODULE_REGISTER(ddp, LOG_LEVEL_INF);

#define DDP_HDR_LEN     10
#define DDP_TC_LEN      4
#define DDP_VER_MASK    0xC0
#define DDP_VER1        0x40
#define DDP_FLAG_TIME   0x10
#define DDP_FLAG_REPLY  0x04
#define DDP_FLAG_QUERY  0x02
#define DDP_FLAG_PUSH   0x01
#define DDP_ID_DISPLAY  1
#define DDP_ID_STATUS   250
#define DDP_ID_ALL      255

static void ddp_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		   const struct net_sockaddr_in *from);

UDP_SVC_DEFINE(ddp_svc, RCTREE_PORT_DDP, ddp_rx, 1460);

static uint32_t packets, pushes;

static void reply_status(const struct net_sockaddr_in *to)
{
	static uint8_t buf[DDP_HDR_LEN + 128];
	int n = snprintf((char *)&buf[DDP_HDR_LEN], sizeof(buf) - DDP_HDR_LEN,
			 "{\"status\":{\"man\":\"RCTree\",\"mod\":\"RCTree\",\"ver\":\"%s\","
			 "\"pixels\":%zu}}",
			 RCTREE_FW_VERSION, led_ctrl_num_pixels());

	buf[0] = DDP_VER1 | DDP_FLAG_REPLY | DDP_FLAG_PUSH;
	buf[1] = 0;
	buf[2] = 0;
	buf[3] = DDP_ID_STATUS;
	sys_put_be32(0, &buf[4]);
	sys_put_be16(n, &buf[8]);
	(void)udp_svc_send(&ddp_svc, to, buf, DDP_HDR_LEN + n);
}

static void ddp_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		   const struct net_sockaddr_in *from)
{
	uint8_t flags, id;
	uint32_t offset;
	size_t hdr = DDP_HDR_LEN, dlen;

	ARG_UNUSED(svc);
	if (len < DDP_HDR_LEN || (data[0] & DDP_VER_MASK) != DDP_VER1) {
		return;
	}
	flags = data[0];
	id = data[3];
	offset = sys_get_be32(&data[4]);
	dlen = sys_get_be16(&data[8]);
	if (flags & DDP_FLAG_TIME) {
		hdr += DDP_TC_LEN;
	}

	if (flags & DDP_FLAG_QUERY) {
		if (id == DDP_ID_STATUS) {
			reply_status(from);
		}
		return;
	}
	if (id != DDP_ID_DISPLAY && id != DDP_ID_ALL) {
		return;
	}

	dlen = MIN(dlen, len - MIN(len, hdr));
	packets++;
	live_claim(LIVE_DDP, CONFIG_RCTREE_DDP_TIMEOUT_MS);

	/* RGB triplets; offset is in bytes */
	for (size_t i = 0; i + 3 <= dlen; i += 3) {
		uint32_t px = (offset + i) / 3;

		if (px >= led_ctrl_num_pixels()) {
			break;
		}
		led_ctrl_set(px, LED_RGB(data[hdr + i], data[hdr + i + 1], data[hdr + i + 2]));
	}

	if (flags & DDP_FLAG_PUSH) {
		pushes++;
		live_show();
	}
}

int ddp_start(void)
{
	return udp_svc_start(&ddp_svc);
}

void ddp_get_stats(uint32_t *pkts, uint32_t *frames)
{
	*pkts = packets;
	*frames = pushes;
}
