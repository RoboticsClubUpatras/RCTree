# Source this file:  source scripts/env.sh
# Points west/CMake at the existing Zephyr workspace and SDK on this machine.
# Override any of these before sourcing if your paths differ.
: "${ZEPHYR_WORKSPACE:=$HOME/zephyr}"
: "${ZEPHYR_BASE:=$ZEPHYR_WORKSPACE/external/zephyr}"
: "${ZEPHYR_SDK_INSTALL_DIR:=$HOME/.zephyr_ide/toolchains/zephyr-sdk-1.0.1}"
export ZEPHYR_BASE ZEPHYR_SDK_INSTALL_DIR
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
if [ -f "$ZEPHYR_WORKSPACE/.venv/bin/activate" ]; then
	. "$ZEPHYR_WORKSPACE/.venv/bin/activate"
fi
echo "ZEPHYR_BASE=$ZEPHYR_BASE"
