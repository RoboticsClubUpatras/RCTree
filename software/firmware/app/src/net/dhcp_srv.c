/*
 * Minimal DHCPv4 server for the single host on the USB link.
 *
 * Always leases the same address (the host address from tree_id.c) with our
 * netmask; no router and no DNS, so the host keeps its own default route.
 * Replaces Zephyr's full DHCPv4 server (which needs the sockets layer),
 * saving ~8 KB of flash.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <string.h>

#include <zephyr/logging/log.h>
#include <zephyr/net/net_ip.h>
#include <zephyr/sys/byteorder.h>

#include "net_apps.h"
#include "udp_svc.h"

LOG_MODULE_REGISTER(dhcp_srv, LOG_LEVEL_INF);

#define BOOTP_SERVER_PORT 67
#define BOOTP_CLIENT_PORT 68
#define BOOTP_HDR_LEN     236
#define MAGIC_COOKIE      0x63825363
#define LEASE_TIME_S      86400

/* message types (option 53) */
#define DHCPDISCOVER 1
#define DHCPOFFER    2
#define DHCPREQUEST  3
#define DHCPACK      5
#define DHCPNAK      6
#define DHCPINFORM   8

#define OPT_PAD        0
#define OPT_SUBNET     1
#define OPT_REQ_IP     50
#define OPT_LEASE      51
#define OPT_MSG_TYPE   53
#define OPT_SERVER_ID  54
#define OPT_END        255

static void dhcp_rx(struct udp_svc *svc, uint8_t *msg, size_t len,
		    const struct net_sockaddr_in *from);

UDP_SVC_DEFINE(dhcp_svc, BOOTP_SERVER_PORT, dhcp_rx, 576);

static uint8_t reply[300];
static struct net_in_addr my_addr, my_mask, lease_addr;
static uint32_t leases;

static int find_option(const uint8_t *msg, size_t len, uint8_t code, const uint8_t **val)
{
	size_t i = BOOTP_HDR_LEN + 4;

	while (i < len) {
		uint8_t c = msg[i];

		if (c == OPT_PAD) {
			i++;
			continue;
		}
		if (c == OPT_END || i + 1 >= len) {
			break;
		}
		if (c == code && i + 2 + msg[i + 1] <= len) {
			*val = &msg[i + 2];
			return msg[i + 1];
		}
		i += 2 + msg[i + 1];
	}
	return -1;
}

static uint8_t *put_opt(uint8_t *p, uint8_t code, const void *val, uint8_t len)
{
	*p++ = code;
	*p++ = len;
	memcpy(p, val, len);
	return p + len;
}

static void send_reply(const uint8_t *req, uint8_t type, bool with_yiaddr)
{
	uint8_t *p;
	uint32_t lease = sys_cpu_to_be32(LEASE_TIME_S);

	memset(reply, 0, sizeof(reply));
	reply[0] = 2;                     /* op: BOOTREPLY */
	reply[1] = 1;                     /* htype: Ethernet */
	reply[2] = 6;                     /* hlen */
	memcpy(&reply[4], &req[4], 4);    /* xid */
	memcpy(&reply[10], &req[10], 2);  /* flags */
	memcpy(&reply[12], &req[12], 4);  /* ciaddr */
	if (with_yiaddr) {
		memcpy(&reply[16], &lease_addr, 4);
	}
	memcpy(&reply[20], &my_addr, 4);  /* siaddr */
	memcpy(&reply[28], &req[28], 16); /* chaddr */
	sys_put_be32(MAGIC_COOKIE, &reply[BOOTP_HDR_LEN]);

	p = &reply[BOOTP_HDR_LEN + 4];
	p = put_opt(p, OPT_MSG_TYPE, &type, 1);
	p = put_opt(p, OPT_SERVER_ID, &my_addr, 4);
	if (type != DHCPNAK) {
		p = put_opt(p, OPT_LEASE, &lease, 4);
		p = put_opt(p, OPT_SUBNET, &my_mask, 4);
	}
	*p = OPT_END;

	/* the client has no address yet: always answer by broadcast */
	(void)udp_svc_broadcast(&dhcp_svc, BOOTP_CLIENT_PORT, reply, sizeof(reply));
}

static void dhcp_rx(struct udp_svc *svc, uint8_t *msg, size_t len,
		    const struct net_sockaddr_in *from)
{
	const uint8_t *v;
	uint8_t type;
	struct net_in_addr req_ip = {0};

	ARG_UNUSED(svc);
	ARG_UNUSED(from);

	if (len < BOOTP_HDR_LEN + 4 || msg[0] != 1 /* BOOTREQUEST */ ||
	    sys_get_be32(&msg[BOOTP_HDR_LEN]) != MAGIC_COOKIE ||
	    find_option(msg, len, OPT_MSG_TYPE, &v) != 1) {
		return;
	}
	type = v[0];

	switch (type) {
	case DHCPDISCOVER:
		send_reply(msg, DHCPOFFER, true);
		break;
	case DHCPREQUEST:
		if (find_option(msg, len, OPT_REQ_IP, &v) == 4) {
			memcpy(&req_ip, v, 4);
		} else {
			memcpy(&req_ip, &msg[12], 4); /* renewing: ciaddr */
		}
		if (req_ip.s_addr == lease_addr.s_addr) {
			send_reply(msg, DHCPACK, true);
			leases++;
			LOG_INF("leased %d.%d.%d.%d to %02x:%02x:%02x:%02x:%02x:%02x",
				lease_addr.s4_addr[0], lease_addr.s4_addr[1],
				lease_addr.s4_addr[2], lease_addr.s4_addr[3], msg[28], msg[29],
				msg[30], msg[31], msg[32], msg[33]);
		} else {
			send_reply(msg, DHCPNAK, false);
		}
		break;
	case DHCPINFORM:
		send_reply(msg, DHCPACK, false);
		break;
	default:
		break;
	}
}

int dhcp_srv_start(const struct net_in_addr *tree, const struct net_in_addr *mask,
		   const struct net_in_addr *host)
{
	my_addr = *tree;
	my_mask = *mask;
	lease_addr = *host;
	return udp_svc_start(&dhcp_svc);
}

uint32_t dhcp_srv_lease_count(void)
{
	return leases;
}
