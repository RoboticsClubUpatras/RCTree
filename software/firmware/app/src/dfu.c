/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/init.h>
#include <zephyr/kernel.h>
#include <zephyr/linker/section_tags.h>
#include <zephyr/sys/reboot.h>

#include <cmsis_core.h>
#include <stm32_ll_bus.h>
#include <stm32_ll_system.h>

#include "dfu.h"

#define DFU_MAGIC      0xDF00B007U
#define SYSMEM_BASE    0x1FFF0000U /* STM32G0B1 system memory (ROM bootloader) */

/* survives a software reset (not zeroed by the C runtime) */
static __noinit uint32_t dfu_magic;

void dfu_enter(void)
{
	dfu_magic = DFU_MAGIC;
	k_msleep(50); /* let a network reply get out */
	sys_reboot(SYS_REBOOT_COLD);
}

void dfu_reboot(void)
{
	dfu_magic = 0;
	k_msleep(50);
	sys_reboot(SYS_REBOOT_COLD);
}

/*
 * Runs before the clock driver (PRE_KERNEL_1 prio 0): the core still runs
 * from HSI16 with no peripherals set up, which is the state the ROM
 * bootloader expects.
 */
static int dfu_check(void)
{
	if (dfu_magic != DFU_MAGIC) {
		return 0;
	}
	dfu_magic = 0;

	__disable_irq();
#if defined(CONFIG_ARM_MPU)
	MPU->CTRL = 0;
#endif
	SysTick->CTRL = 0;
	NVIC->ICER[0] = 0xFFFFFFFFU; /* Cortex-M0+: 32 IRQs, one register */
	NVIC->ICPR[0] = 0xFFFFFFFFU;

	/* map system memory at 0x0 and jump to the ROM bootloader */
	LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_SYSCFG);
	LL_SYSCFG_SetRemapMemory(LL_SYSCFG_REMAP_SYSTEMFLASH);
	SCB->VTOR = SYSMEM_BASE;
	__set_MSP(*(volatile uint32_t *)SYSMEM_BASE);
	__enable_irq();
	((void (*)(void))(*(volatile uint32_t *)(SYSMEM_BASE + 4U)))();

	CODE_UNREACHABLE;
}

SYS_INIT(dfu_check, PRE_KERNEL_1, 0);
