/*
 * USB Ethernet link + IPv4 address + DHCP server for the host.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_USB_NET_H_
#define RCTREE_USB_NET_H_

#include <stdbool.h>
#include <zephyr/net/net_if.h>

int usb_net_start(void);

/** true while a host has configured the USB device */
bool usb_net_host_connected(void);

struct net_if *usb_net_iface(void);

#endif
