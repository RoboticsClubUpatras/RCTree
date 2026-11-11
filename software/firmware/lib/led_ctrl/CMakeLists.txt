# SPDX-License-Identifier: Apache-2.0
zephyr_library()
zephyr_library_sources(led_ctrl.c led_color.c)

# gamma table generated at build time (avoids powf/soft-float on the target)
set(gamma_h ${CMAKE_CURRENT_BINARY_DIR}/generated/led_ctrl_gamma.h)
add_custom_command(
  OUTPUT ${gamma_h}
  COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_CURRENT_BINARY_DIR}/generated
  COMMAND ${PYTHON_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/gen_gamma.py
          ${CONFIG_LED_CTRL_GAMMA_X10} ${gamma_h}
  DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/gen_gamma.py
  COMMENT "Generating led_ctrl gamma table (gamma x10 = ${CONFIG_LED_CTRL_GAMMA_X10})"
)
add_custom_target(led_ctrl_gamma DEPENDS ${gamma_h})
zephyr_library_include_directories(${CMAKE_CURRENT_BINARY_DIR}/generated)
add_dependencies(${ZEPHYR_CURRENT_LIBRARY} led_ctrl_gamma)
