/*
 * USB virtual Ethernet link (CDC-NCM, see the board DTS and app/src/usb) to
 * the host computer.
 *
 * The tree enumerates as a USB Ethernet adapter (driverless on Windows 10+,
 * macOS and Linux), takes its per-tree address 10.77.N.1/24 (tree_id.c)
 * and runs a DHCPv4 server that hands the host 10.77.N.2. No router/DNS
 * is advertised, so the host keeps its normal internet route.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <errno.h>

#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/net/net_if.h>
#include <zephyr/net/net_ip.h>
#include <zephyr/usb/usbd.h>

#include "net/net_apps.h"
#include "tree_id.h"
#include "usb_net.h"

LOG_MODULE_REGISTER(usb_net, LOG_LEVEL_INF);

USBD_DEVICE_DEFINE(rctree_usbd, DEVICE_DT_GET(DT_NODELABEL(zephyr_udc0)),
		   CONFIG_RCTREE_USB_VID, CONFIG_RCTREE_USB_PID);

USBD_DESC_LANG_DEFINE(rctree_lang);
USBD_DESC_MANUFACTURER_DEFINE(rctree_mfr, "RCTree");
USBD_DESC_PRODUCT_DEFINE(rctree_product, "RCTree PCB Christmas Tree");
IF_ENABLED(CONFIG_HWINFO, (USBD_DESC_SERIAL_NUMBER_DEFINE(rctree_sn)));
USBD_DESC_CONFIG_DEFINE(rctree_fs_cfg_desc, "Network");

/* bus powered, up to 500 mA (the LED power limit is set separately) */
USBD_CONFIGURATION_DEFINE(rctree_fs_config, 0, 250, &rctree_fs_cfg_desc);

static struct net_if *iface;
static atomic_t usb_configured;

static void usbd_msg_cb(struct usbd_context *const ctx, const struct usbd_msg *msg)
{
	ARG_UNUSED(ctx);

	switch (msg->type) {
	case USBD_MSG_CONFIGURATION:
		atomic_set(&usb_configured, msg->status ? 1 : 0);
		LOG_INF("USB %s", msg->status ? "configured by host" : "deconfigured");
		break;
	case USBD_MSG_SUSPEND:
		LOG_INF("USB suspended");
		break;
	case USBD_MSG_RESUME:
		LOG_INF("USB resumed");
		break;
	case USBD_MSG_RESET:
		atomic_set(&usb_configured, 0);
		break;
	default:
		break;
	}
}

static int usb_start(void)
{
	int err;

	err = usbd_add_descriptor(&rctree_usbd, &rctree_lang);
	err = err ?: usbd_add_descriptor(&rctree_usbd, &rctree_mfr);
	err = err ?: usbd_add_descriptor(&rctree_usbd, &rctree_product);
	IF_ENABLED(CONFIG_HWINFO, (err = err ?: usbd_add_descriptor(&rctree_usbd, &rctree_sn);))
	err = err ?: usbd_add_configuration(&rctree_usbd, USBD_SPEED_FS, &rctree_fs_config);
	err = err ?: usbd_register_all_classes(&rctree_usbd, USBD_SPEED_FS, 1, NULL);
	if (err) {
		LOG_ERR("USB descriptor/class setup failed (%d)", err);
		return err;
	}

	/* composite-style triple: classes describe themselves via IAD */
	usbd_device_set_code_triple(&rctree_usbd, USBD_SPEED_FS, USB_BCC_MISCELLANEOUS, 0x02, 0x01);
	usbd_self_powered(&rctree_usbd, false);

	err = usbd_msg_register_cb(&rctree_usbd, usbd_msg_cb);
	err = err ?: usbd_init(&rctree_usbd);
	err = err ?: usbd_enable(&rctree_usbd);
	if (err) {
		LOG_ERR("USB start failed (%d)", err);
	}
	return err;
}

static int net_start(void)
{
	struct net_in_addr addr, mask, host;
	char a[NET_INET_ADDRSTRLEN], h[NET_INET_ADDRSTRLEN];
	int err;

	iface = net_if_get_first_by_type(&NET_L2_GET_NAME(ETHERNET));
	if (iface == NULL) {
		LOG_ERR("no USB Ethernet interface");
		return -ENODEV;
	}

	tree_id_net(&addr, &mask, &host);

	if (net_if_ipv4_addr_add(iface, &addr, NET_ADDR_MANUAL, 0) == NULL) {
		LOG_ERR("cannot set IPv4 address");
		return -EIO;
	}
	net_if_ipv4_set_netmask_by_addr(iface, &addr, &mask);

	err = dhcp_srv_start(&addr, &mask, &host);
	err = err ?: ctrl_start();
	err = err ?: ddp_start();
	err = err ?: audio_rx_start();
	if (err) {
		LOG_ERR("network services start failed (%d)", err);
		return err;
	}

	LOG_INF("tree %s: %s/24, host %s; UDP ctrl %u, DDP %u, audio %u", tree_id_str(),
		net_addr_ntop(NET_AF_INET, &addr, a, sizeof(a)),
		net_addr_ntop(NET_AF_INET, &host, h, sizeof(h)),
		RCTREE_PORT_CTRL, RCTREE_PORT_DDP, RCTREE_PORT_AUDIO);
	return 0;
}

int usb_net_start(void)
{
	int err = net_start();

	if (err == 0) {
		err = usb_start();
	}
	return err;
}

bool usb_net_host_connected(void)
{
	return atomic_get(&usb_configured) != 0;
}

struct net_if *usb_net_iface(void)
{
	return iface;
}
