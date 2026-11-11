/*
 * Per-tree identity, see tree_id.h.
 *
 * Subnet: CONFIG_RCTREE_NET_PER_TREE -> 10.77.N.0/24 with N = 1..254 from
 * the tree id (tree .1, host .2); otherwise the fixed Kconfig addresses.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <stdio.h>
#include <string.h>

#include <zephyr/drivers/hwinfo.h>
#include <zephyr/kernel.h>

#include "tree_id.h"

static bool ready;
static uint8_t hash[3];
static char id_str[7];
static char uid_str[25];
static char host_mac_str[13];

static void init(void)
{
	uint8_t uid[12] = {0};
	ssize_t n;
	uint32_t h = 2166136261U; /* FNV-1a */

	if (ready) {
		return;
	}
	n = hwinfo_get_device_id(uid, sizeof(uid));
	for (ssize_t i = 0; i < n && i < (ssize_t)sizeof(uid); i++) {
		h = (h ^ uid[i]) * 16777619U;
		snprintf(&uid_str[2 * i], 3, "%02x", uid[i]);
	}
	h ^= h >> 24; /* fold the top byte in */
	hash[0] = (uint8_t)(h >> 16);
	hash[1] = (uint8_t)(h >> 8);
	hash[2] = (uint8_t)h;
	snprintf(id_str, sizeof(id_str), "%02x%02x%02x", hash[0], hash[1], hash[2]);
	snprintf(host_mac_str, sizeof(host_mac_str), "025248%s", id_str);
	ready = true;
}

const char *tree_id_str(void)
{
	init();
	return id_str;
}

const char *tree_id_uid_hex(void)
{
	init();
	return uid_str;
}

void tree_id_mac(uint8_t mac[6], bool host_side)
{
	init();
	mac[0] = 0x02;
	mac[1] = 0x52;
	mac[2] = host_side ? 0x48 : 0x54;
	memcpy(&mac[3], hash, 3);
}

const char *tree_id_host_mac_str(void)
{
	init();
	return host_mac_str;
}

void tree_id_net(struct net_in_addr *tree, struct net_in_addr *mask, struct net_in_addr *host)
{
#if defined(CONFIG_RCTREE_NET_PER_TREE)
	uint8_t n;

	init();
	n = (uint8_t)(((hash[0] << 8 | hash[1]) ^ hash[2]) % 254U + 1U);
	*tree = (struct net_in_addr){.s4_addr = {10, 77, n, 1}};
	*mask = (struct net_in_addr){.s4_addr = {255, 255, 255, 0}};
	*host = (struct net_in_addr){.s4_addr = {10, 77, n, 2}};
#else
	(void)net_addr_pton(NET_AF_INET, CONFIG_RCTREE_NET_ADDR, tree);
	(void)net_addr_pton(NET_AF_INET, CONFIG_RCTREE_NET_MASK, mask);
	(void)net_addr_pton(NET_AF_INET, CONFIG_RCTREE_NET_DHCP_BASE, host);
#endif
}
