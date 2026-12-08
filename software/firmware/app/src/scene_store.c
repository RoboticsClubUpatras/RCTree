/*
 * Power-up scene in flash.
 *
 * The scene page (scene_partition, 2 KiB) is an append-only log of fixed
 * 136-byte records: a save writes the next free slot and the page is
 * erased only when it is full (every 15 saves), so the flash wears slowly.
 * The last record with a valid magic and CRC wins; "forget" appends a
 * record of kind SCENE_NONE.
 *
 * A record half written at a power cut has a bad CRC and is skipped. On
 * the STM32G0 reading such a double word can also raise an ECC double
 * error, which is an NMI: the handler below clears it and marks the page
 * for erasing instead of letting the tree fault at every boot.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <string.h>

#include <zephyr/arch/arm/nmi.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/flash.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>

#include <soc.h>

#include <led_ctrl/led_ctrl.h>
#include <led_fx/led_fx.h>

#include "live.h"
#include "scene_store.h"

LOG_MODULE_REGISTER(scene, LOG_LEVEL_INF);

#define SCENE_NODE   DT_NODELABEL(scene_partition)
#define SCENE_OFFSET DT_REG_ADDR(SCENE_NODE)
#define SCENE_SIZE   DT_REG_SIZE(SCENE_NODE)
#define FLASH_BASE_ADDR DT_REG_ADDR(DT_CHOSEN(zephyr_flash))

#define REC_MAGIC   0x53435452U /* "RTCS" */
#define REC_VERSION 1U

struct rec {
	uint32_t magic;
	uint8_t version;
	uint8_t kind;
	uint8_t autoplay;
	uint8_t brightness;
	uint16_t speed;
	uint8_t cc[3];
	uint8_t num_pixels;
	char effect[SCENE_NAME_LEN];
	uint8_t rgb[SCENE_MAX_PIXELS * 3];
	uint8_t reserved[6];
	uint32_t crc; /* over everything before it */
} __packed;

/* the G0 programs double words */
BUILD_ASSERT(sizeof(struct rec) % 8 == 0, "record must be a multiple of 8 bytes");

#define SLOTS (SCENE_SIZE / sizeof(struct rec))

static const struct device *const flash_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_flash_controller));
static K_MUTEX_DEFINE(lock);
static volatile bool ecc_error;
static bool nmi_installed;

static void scene_nmi(void)
{
	if (FLASH->ECCR & FLASH_ECCR_ECCD) {
		/* double ECC error while reading flash: clear it, the reader
		 * sees ecc_error and treats the record as unreadable
		 */
		FLASH->ECCR = FLASH_ECCR_ECCD;
		ecc_error = true;
		return;
	}
	/* any other NMI: reset, as Zephyr's default handling would end in */
	NVIC_SystemReset();
}

static uint32_t crc32(const uint8_t *p, size_t n)
{
	uint32_t crc = 0xFFFFFFFFU;

	while (n--) {
		crc ^= *p++;
		for (int k = 0; k < 8; k++) {
			crc = (crc >> 1) ^ (0xEDB88320U & (0U - (crc & 1U)));
		}
	}
	return ~crc;
}

enum slot_state {
	SLOT_ERASED,
	SLOT_VALID,
	SLOT_BAD,
};

static enum slot_state read_slot(size_t slot, struct rec *r)
{
	const uint8_t *src = (const uint8_t *)(FLASH_BASE_ADDR + SCENE_OFFSET +
					       slot * sizeof(struct rec));
	const uint8_t *b = (const uint8_t *)r;
	bool erased = true;

	ecc_error = false;
	memcpy(r, src, sizeof(*r));
	if (ecc_error) {
		LOG_WRN("ECC error in scene slot %u", (unsigned int)slot);
		return SLOT_BAD;
	}

	for (size_t i = 0; i < sizeof(*r); i++) {
		if (b[i] != 0xFF) {
			erased = false;
			break;
		}
	}
	if (erased) {
		return SLOT_ERASED;
	}

	if (r->magic != REC_MAGIC || r->version != REC_VERSION ||
	    r->crc != crc32((const uint8_t *)r, offsetof(struct rec, crc))) {
		return SLOT_BAD;
	}
	return SLOT_VALID;
}

/*
 * Scan the page: the newest valid record into *last (returns false if
 * there is none), the first free slot into *free_slot (SLOTS if full) and
 * whether the page has an ECC error (then it must be erased before use).
 */
static bool scan(struct rec *last, size_t *free_slot, bool *page_bad)
{
	struct rec r;
	bool found = false;

	if (!nmi_installed) {
		z_arm_nmi_set_handler(scene_nmi);
		nmi_installed = true;
	}

	*free_slot = SLOTS;
	*page_bad = false;

	for (size_t s = 0; s < SLOTS; s++) {
		enum slot_state st = read_slot(s, &r);

		if (st == SLOT_ERASED) {
			/* append-only: the rest of the page is free */
			*free_slot = s;
			break;
		}
		if (st == SLOT_VALID) {
			*last = r;
			found = true;
		} else if (ecc_error) {
			*page_bad = true;
		}
	}
	return found;
}

static void rec_to_scene(const struct rec *r, struct scene *sc)
{
	memset(sc, 0, sizeof(*sc));
	sc->kind = (enum scene_kind)r->kind;
	memcpy(sc->effect, r->effect, sizeof(sc->effect));
	sc->effect[SCENE_NAME_LEN - 1] = '\0';
	sc->speed = r->speed;
	sc->autoplay = r->autoplay != 0U;
	sc->brightness = r->brightness;
	memcpy(sc->cc, r->cc, sizeof(sc->cc));
	sc->num_pixels = MIN(r->num_pixels, SCENE_MAX_PIXELS);
	for (size_t i = 0; i < sc->num_pixels; i++) {
		sc->px[i] = LED_RGB(r->rgb[3 * i], r->rgb[3 * i + 1], r->rgb[3 * i + 2]);
	}
}

bool scene_store_load(struct scene *sc)
{
	struct rec r;
	size_t free_slot;
	bool page_bad;
	bool found;

	k_mutex_lock(&lock, K_FOREVER);
	found = scan(&r, &free_slot, &page_bad);
	k_mutex_unlock(&lock);

	if (!found || r.kind == SCENE_NONE) {
		return false;
	}
	if (r.kind != SCENE_EFFECT && r.kind != SCENE_COLOURS) {
		return false;
	}
	rec_to_scene(&r, sc);
	return true;
}

void scene_store_apply_saved(void)
{
	static struct scene sc;

	if (!scene_store_load(&sc)) {
		LOG_INF("no saved scene, using the defaults");
		return;
	}

	led_ctrl_set_brightness(sc.brightness);
	led_ctrl_set_color_correction(sc.cc[0], sc.cc[1], sc.cc[2]);

	if (sc.kind == SCENE_EFFECT) {
		if (led_fx_select_name(sc.effect) < 0) {
			LOG_WRN("saved effect '%s' not found", sc.effect);
		}
		led_fx_set_speed(sc.speed);
		led_fx_set_autoplay(sc.autoplay);
		LOG_INF("saved scene: effect %s, speed %u, auto %d, brightness %u", sc.effect,
			sc.speed, sc.autoplay, sc.brightness);
		return;
	}

	/* hand-set colours: shown like the app's manual colours */
	live_claim(LIVE_CTRL, 0);
	for (size_t i = 0; i < MIN((size_t)sc.num_pixels, led_ctrl_num_pixels()); i++) {
		led_ctrl_set(i, sc.px[i]);
	}
	live_show();
	LOG_INF("saved scene: %u colours, brightness %u", sc.num_pixels, sc.brightness);
}

const char *scene_store_capture(struct scene *sc)
{
	enum live_src src = live_source();

	memset(sc, 0, sizeof(*sc));
	sc->brightness = led_ctrl_get_brightness();
	led_ctrl_get_color_correction(sc->cc);
	sc->speed = led_fx_get_speed();
	sc->autoplay = led_fx_get_autoplay();

	if (src == LIVE_DDP) {
		return "a DDP stream cannot be saved";
	}

	if (src == LIVE_CTRL) {
		sc->kind = SCENE_COLOURS;
		sc->num_pixels = MIN(led_ctrl_num_pixels(), SCENE_MAX_PIXELS);
		for (size_t i = 0; i < sc->num_pixels; i++) {
			sc->px[i] = led_ctrl_get(i);
		}
		return NULL;
	}

	const struct led_fx_effect *e = led_fx_get(led_fx_current());

	if (e == NULL || e->hidden) {
		return "this effect cannot be saved";
	}
	if (strlen(e->name) >= SCENE_NAME_LEN) {
		return "effect name too long";
	}
	sc->kind = SCENE_EFFECT;
	strcpy(sc->effect, e->name);
	return NULL;
}

int scene_store_save(const struct scene *sc)
{
	/* static: off the network RX thread's stack (callers hold no lock
	 * yet, but only the ctrl handler saves)
	 */
	static struct rec r, check, last;
	size_t slot;
	bool page_bad;
	off_t off;
	int ret;

	memset(&r, 0, sizeof(r));
	r.magic = REC_MAGIC;
	r.version = REC_VERSION;
	r.kind = (uint8_t)sc->kind;
	r.autoplay = sc->autoplay ? 1U : 0U;
	r.brightness = sc->brightness;
	r.speed = sc->speed;
	memcpy(r.cc, sc->cc, sizeof(r.cc));
	memcpy(r.effect, sc->effect, sizeof(r.effect));
	r.num_pixels = MIN(sc->num_pixels, SCENE_MAX_PIXELS);
	for (size_t i = 0; i < r.num_pixels; i++) {
		r.rgb[3 * i] = sc->px[i].r;
		r.rgb[3 * i + 1] = sc->px[i].g;
		r.rgb[3 * i + 2] = sc->px[i].b;
	}
	r.crc = crc32((const uint8_t *)&r, offsetof(struct rec, crc));

	if (!device_is_ready(flash_dev)) {
		return -ENODEV;
	}

	k_mutex_lock(&lock, K_FOREVER);

	(void)scan(&last, &slot, &page_bad);
	if (slot >= SLOTS || page_bad) {
		LOG_INF("scene page %s, erasing", page_bad ? "unreadable" : "full");
		ret = flash_erase(flash_dev, SCENE_OFFSET, SCENE_SIZE);
		if (ret < 0) {
			LOG_ERR("erase failed (%d)", ret);
			goto out;
		}
		slot = 0;
	}

	off = SCENE_OFFSET + slot * sizeof(struct rec);
	ret = flash_write(flash_dev, off, &r, sizeof(r));
	if (ret < 0) {
		LOG_ERR("write failed (%d)", ret);
		goto out;
	}

	if (read_slot(slot, &check) != SLOT_VALID || memcmp(&check, &r, sizeof(r)) != 0) {
		LOG_ERR("scene verify failed");
		ret = -EIO;
		goto out;
	}
	LOG_INF("scene saved in slot %u (kind %u)", (unsigned int)slot, r.kind);

out:
	k_mutex_unlock(&lock);
	return ret;
}

void scene_store_stats(uint32_t *used, uint32_t *capacity)
{
	struct rec last;
	size_t free_slot;
	bool page_bad;

	k_mutex_lock(&lock, K_FOREVER);
	(void)scan(&last, &free_slot, &page_bad);
	k_mutex_unlock(&lock);

	*used = free_slot;
	*capacity = SLOTS;
}
