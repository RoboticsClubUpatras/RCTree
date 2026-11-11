/*
 * Firmware update over USB via the STM32's ROM bootloader (USB DFU).
 *
 * dfu_enter() reboots into the ROM bootloader, which enumerates as
 * 0483:df11 "STM32 BOOTLOADER"; flash with
 *   dfu-util -a 0 -s 0x08000000:leave -D zephyr.bin
 * (scripts/rctree.py dfu does both steps). No flash is spent on an
 * in-application bootloader, which this 128 KB part has no room for.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
#ifndef RCTREE_DFU_H_
#define RCTREE_DFU_H_

/** Reboot into the ROM USB DFU bootloader (does not return) */
void dfu_enter(void);

/** Plain reboot (does not return) */
void dfu_reboot(void);

#endif
