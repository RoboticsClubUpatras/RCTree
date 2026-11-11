/*
 * Network applications on the USB link.
 *
 *   UDP 67    DHCP server (one host)              dhcp_srv.c
 *   UDP 4048  DDP pixel stream (xLights, LedFx..) ddp.c
 *   UDP 5577  JSON control + telemetry            ctrl.c
 *   UDP 5578  PCM audio for the buzzer            audio_rx.c
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_NET_APPS_H_
#define RCTREE_NET_APPS_H_

#include <stdint.h>

#include <zephyr/net/net_ip.h>

#define RCTREE_PORT_DDP   4048
#define RCTREE_PORT_CTRL  5577
#define RCTREE_PORT_AUDIO 5578

int dhcp_srv_start(const struct net_in_addr *tree, const struct net_in_addr *mask,
		   const struct net_in_addr *host);
uint32_t dhcp_srv_lease_count(void);

int ddp_start(void);
void ddp_get_stats(uint32_t *packets, uint32_t *frames);

int ctrl_start(void);

int audio_rx_start(void);
uint32_t audio_rx_packets(void);

#endif
