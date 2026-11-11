/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>
#include <string.h>

#include <zephyr/logging/log.h>
#include <zephyr/net/net_pkt.h>
#include <zephyr/net/udp.h>

#include "udp_svc.h"

LOG_MODULE_REGISTER(udp_svc, LOG_LEVEL_INF);

static void recv_cb(struct net_context *ctx, struct net_pkt *pkt, union net_ip_header *ip_hdr,
		    union net_proto_header *proto_hdr, int status, void *user_data)
{
	struct udp_svc *svc = user_data;
	struct net_sockaddr_in from = {.sin_family = NET_AF_INET};
	size_t len;

	ARG_UNUSED(ctx);
	if (pkt == NULL || status < 0) {
		return;
	}

	/* skip IPv4 header (+options) and UDP header, like the sockets layer does */
	net_pkt_cursor_init(pkt);
	if (net_pkt_skip(pkt, net_pkt_ip_hdr_len(pkt) + net_pkt_ipv4_opts_len(pkt) +
				      sizeof(struct net_udp_hdr))) {
		goto out;
	}

	/* keep one byte for a NUL terminator (text protocols) */
	len = net_pkt_remaining_data(pkt);
	if (len > svc->buf_size - 1) {
		svc->rx_truncated++;
		len = svc->buf_size - 1;
	}
	if (net_pkt_read(pkt, svc->buf, len)) {
		goto out;
	}
	svc->buf[len] = '\0';

	net_ipv4_addr_copy_raw((uint8_t *)&from.sin_addr, ip_hdr->ipv4->src);
	from.sin_port = proto_hdr->udp->src_port;
	svc->rx_count++;
	svc->rx(svc, svc->buf, len, &from);

out:
	net_pkt_unref(pkt);
}

int udp_svc_start(struct udp_svc *svc)
{
	struct net_sockaddr_in addr = {
		.sin_family = NET_AF_INET,
		.sin_port = net_htons(svc->port),
		.sin_addr = {{{0}}}, /* any */
	};
	int ret;

	ret = net_context_get(NET_AF_INET, NET_SOCK_DGRAM, NET_IPPROTO_UDP, &svc->ctx);
	if (ret == 0) {
		ret = net_context_bind(svc->ctx, (struct net_sockaddr *)&addr, sizeof(addr));
	}
	if (ret == 0) {
		ret = net_context_recv(svc->ctx, recv_cb, K_NO_WAIT, svc);
	}
	if (ret < 0) {
		LOG_ERR("UDP port %u: %d", svc->port, ret);
	}
	return ret;
}

int udp_svc_send(struct udp_svc *svc, const struct net_sockaddr_in *to, const void *data,
		 size_t len)
{
	return net_context_sendto(svc->ctx, data, len, (const struct net_sockaddr *)to,
				  sizeof(*to), NULL, K_MSEC(50), NULL);
}

int udp_svc_broadcast(struct udp_svc *svc, uint16_t port, const void *data, size_t len)
{
	struct net_sockaddr_in to = {
		.sin_family = NET_AF_INET,
		.sin_port = net_htons(port),
	};

	to.sin_addr.s_addr = NET_INADDR_BROADCAST;
	return udp_svc_send(svc, &to, data, len);
}
