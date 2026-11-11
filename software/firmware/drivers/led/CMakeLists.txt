# SPDX-License-Identifier: Apache-2.0
if(CONFIG_IS31FL3246)
  zephyr_library()
  zephyr_library_sources(is31fl3246.c)
endif()
