# SPDX-License-Identifier: Apache-2.0
cmake_minimum_required(VERSION 3.20.0)

# The parent directory is a Zephyr module: board "rctree", DT bindings,
# the IS31FL3246 driver and the led_ctrl / led_fx libraries.
list(APPEND ZEPHYR_EXTRA_MODULES ${CMAKE_CURRENT_SOURCE_DIR}/..)
set(BOARD rctree CACHE STRING "")

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(rctree_app)

target_include_directories(app PRIVATE src src/generated)

target_sources(app PRIVATE
  src/main.c
  src/heartbeat.c
  src/leds.c
  src/diag_i2c.c
  src/generated/rctree_led_map.c
)

target_sources_ifdef(CONFIG_RCTREE_USB_NET app PRIVATE
  src/usb_net.c
  src/usb/usbd_cdc_ncm_rct.c
  src/tree_id.c
  src/net/udp_svc.c
  src/net/dhcp_srv.c
  src/net/ctrl.c
  src/net/ddp.c
  src/net/audio_rx.c
  src/live.c
  src/json_lite.c
  src/scene_store.c
)

target_sources(app PRIVATE
  src/buzzer.c
  src/sensors.c
  src/dfu.c
)

# firmware version string from git (reported over the network)
execute_process(
  COMMAND git describe --always --dirty --tags
  WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
  OUTPUT_VARIABLE RCTREE_GIT_VERSION
  OUTPUT_STRIP_TRAILING_WHITESPACE
  ERROR_QUIET
)
if(NOT RCTREE_GIT_VERSION)
  set(RCTREE_GIT_VERSION "unknown")
endif()
target_compile_definitions(app PRIVATE RCTREE_FW_VERSION="${RCTREE_GIT_VERSION}")

target_sources_ifdef(CONFIG_RCTREE_TOUCH app PRIVATE
  src/touch.c
  src/ui.c
)

# Effects register themselves (LED_FX_DEFINE); just add the file here.
file(GLOB effect_sources CONFIGURE_DEPENDS src/effects/*.c)
target_sources(app PRIVATE ${effect_sources})
