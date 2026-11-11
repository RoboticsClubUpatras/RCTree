/*
 * PCM audio for the buzzer on UDP 5578.
 *
 * Datagram:  'P'(0x50)  fmt(1 = u8 mono 8 kHz)  seq(u16 BE)  samples...
 * Reply:     'p'(0x70)  0  buffered(u16 BE)  free(u16 BE)
 *
 * The reply lets a sender pace itself: keep "buffered" around 1000-2000
 * samples (125-250 ms). Playback starts once 50 ms are queued and stops
 * by itself 100 ms after the data runs out.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/sys/byteorder.h>

#include "../buzzer.h"
#include "net_apps.h"
#include "udp_svc.h"

#define AUDIO_MAGIC    0x50
#define AUDIO_REPLY    0x70
#define AUDIO_FMT_U8_8K 1
#define AUDIO_HDR_LEN  4

static void audio_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		     const struct net_sockaddr_in *from);

UDP_SVC_DEFINE(audio_svc, RCTREE_PORT_AUDIO, audio_rx, 1460);

static uint32_t packets;

static void audio_rx(struct udp_svc *svc, uint8_t *data, size_t len,
		     const struct net_sockaddr_in *from)
{
	struct buzzer_stats st;
	uint8_t reply[6];

	if (len < AUDIO_HDR_LEN || data[0] != AUDIO_MAGIC || data[1] != AUDIO_FMT_U8_8K) {
		return;
	}
	packets++;
	(void)buzzer_pcm_write(&data[AUDIO_HDR_LEN], len - AUDIO_HDR_LEN);

	buzzer_get_stats(&st);
	reply[0] = AUDIO_REPLY;
	reply[1] = 0;
	sys_put_be16(st.pcm_buffered, &reply[2]);
	sys_put_be16(st.pcm_capacity - st.pcm_buffered, &reply[4]);
	(void)udp_svc_send(svc, from, reply, sizeof(reply));
}

int audio_rx_start(void)
{
	return udp_svc_start(&audio_svc);
}

uint32_t audio_rx_packets(void)
{
	return packets;
}
