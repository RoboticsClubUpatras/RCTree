/*
 * Minimal UDP service on top of net_context (no BSD sockets layer: saves
 * ~10 KB of flash on this 128 KB part).
 *
 * The receive handler runs in the network RX thread: keep it short and
 * hand heavy work (e.g. LED frame output) to a work queue.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_UDP_SVC_H_
#define RCTREE_UDP_SVC_H_

#include <stddef.h>
#include <stdint.h>
#include <zephyr/net/net_context.h>
#include <zephyr/net/net_ip.h>

struct udp_svc;

typedef void (*udp_svc_rx_t)(struct udp_svc *svc, uint8_t *data, size_t len,
			     const struct net_sockaddr_in *from);

struct udp_svc {
	uint16_t port;
	udp_svc_rx_t rx;
	uint8_t *buf;     /* receive buffer (NUL terminated), longer datagrams are truncated */
	size_t buf_size;
	/* private */
	struct net_context *ctx;
	uint32_t rx_count;
	uint32_t rx_truncated;
};

#define UDP_SVC_DEFINE(_name, _port, _rx, _bufsize)                                                \
	static uint8_t _name##_buf[_bufsize];                                                      \
	static struct udp_svc _name = {                                                            \
		.port = (_port),                                                                   \
		.rx = (_rx),                                                                       \
		.buf = _name##_buf,                                                                \
		.buf_size = (_bufsize),                                                            \
	}

int udp_svc_start(struct udp_svc *svc);

int udp_svc_send(struct udp_svc *svc, const struct net_sockaddr_in *to, const void *data,
		 size_t len);

/** Send to the IPv4 limited broadcast address on @p port */
int udp_svc_broadcast(struct udp_svc *svc, uint16_t port, const void *data, size_t len);

#endif
