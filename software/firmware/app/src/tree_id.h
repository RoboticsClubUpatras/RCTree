/*
 * Per-tree identity derived from the STM32's 96-bit unique ID, so several
 * trees can be plugged into one computer: own MAC addresses, own subnet.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#ifndef RCTREE_TREE_ID_H_
#define RCTREE_TREE_ID_H_

#include <stdbool.h>
#include <stdint.h>

#include <zephyr/net/net_ip.h>

/** 6 hex digits, e.g. "a1b2c3" (24-bit hash of the chip UID) */
const char *tree_id_str(void);

/** Full chip UID as 24 hex digits */
const char *tree_id_uid_hex(void);

/**
 * Locally administered MACs: tree side 02:52:54:xx:xx:xx ("RT"),
 * host side 02:52:48:xx:xx:xx ("RH"), xx = the tree id.
 */
void tree_id_mac(uint8_t mac[6], bool host_side);

/** Host-side MAC as 12 hex digits (CDC iMACAddress string) */
const char *tree_id_host_mac_str(void);

/** Tree address, netmask, address leased to the host */
void tree_id_net(struct net_in_addr *tree, struct net_in_addr *mask, struct net_in_addr *host);

#endif
