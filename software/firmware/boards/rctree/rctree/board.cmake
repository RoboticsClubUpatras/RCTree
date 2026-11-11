# SPDX-License-Identifier: Apache-2.0
#
# Flash / debug through the SWD connectors J1 (JST-SH 5p) or J2 (Cortex 10p)
# with an ST-LINK. Default runner: OpenOCD (brew install open-ocd).

board_runner_args(stm32cubeprogrammer "--port=swd" "--reset-mode=sw")
board_runner_args(pyocd "--target=stm32g0b1kbtx")
board_runner_args(jlink "--device=STM32G0B1KB" "--speed=4000")

# STM32G0 latches "main flash empty" (FLASH_ACR.EMPTY) at power-on and then
# boots the ROM bootloader until the next POR, even after programming. Clear
# it after flashing so the debugger reset starts the new firmware.
board_runner_args(openocd "--cmd-post-verify=mmw 0x40022000 0 0x10000")

# first include = default runner
include(${ZEPHYR_BASE}/boards/common/openocd-stm32.board.cmake)
include(${ZEPHYR_BASE}/boards/common/stm32cubeprogrammer.board.cmake)
include(${ZEPHYR_BASE}/boards/common/pyocd.board.cmake)
include(${ZEPHYR_BASE}/boards/common/jlink.board.cmake)
