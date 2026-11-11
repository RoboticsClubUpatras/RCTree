#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Non-interactive SEGGER RTT reader (channel 0) for the RCTree board.

Unlike `pyocd rtt` it needs no terminal, so it also works from scripts/CI:

    python3 scripts/rtt_log.py                 # follow until Ctrl-C
    python3 scripts/rtt_log.py --reset -t 30   # reset target, log 30 s

Run with the Zephyr venv's python (it has pyOCD):  ~/zephyr/.venv/bin/python3
"""

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

from pyocd.core.helpers import ConnectHelper

FW = Path(__file__).resolve().parent.parent
NM = Path.home() / ".zephyr_ide/toolchains/zephyr-sdk-1.0.1/gnu/arm-zephyr-eabi/bin/arm-zephyr-eabi-nm"
ANSI = re.compile(rb"\x1b\[[0-9;]*m")


def rtt_address(elf):
    out = subprocess.run([str(NM), str(elf)], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        addr, _, name = line.split(maxsplit=2)
        if name == "_SEGGER_RTT":
            return int(addr, 16)
    raise SystemExit(f"_SEGGER_RTT not found in {elf}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--elf", default=FW / "build/zephyr/zephyr.elf")
    ap.add_argument("-t", "--time", type=float, default=0, help="seconds to log (0 = forever)")
    ap.add_argument("--reset", action="store_true", help="reset the target first")
    ap.add_argument("--raw", action="store_true", help="keep ANSI colour codes")
    args = ap.parse_args()

    cb = rtt_address(args.elf)
    with ConnectHelper.session_with_chosen_probe(target_override="cortex_m",
                                                 connect_mode="attach") as session:
        t = session.target
        if args.reset:
            # wipe the old control block so stale RAM from the previous run
            # is not read before the firmware re-initialises RTT
            t.halt()
            t.write_memory_block8(cb, [0] * 16)
            t.reset()
        # control block: id[16], max_up, max_down, then up[0] = {name, buf, size, wr, rd, flags}
        up0 = cb + 24
        deadline = time.time() + args.time if args.time else None
        # wait for the firmware to initialise the control block
        while t.read_memory_block8(cb, 10) != list(b"SEGGER RTT"):
            time.sleep(0.05)
        buf, size = t.read32(up0 + 4), t.read32(up0 + 8)
        while deadline is None or time.time() < deadline:
            wr, rd = t.read32(up0 + 12), t.read32(up0 + 16)
            if wr != rd:
                if wr > rd:
                    data = t.read_memory_block8(buf + rd, wr - rd)
                else:
                    data = (t.read_memory_block8(buf + rd, size - rd)
                            + t.read_memory_block8(buf, wr))
                t.write32(up0 + 16, wr)
                out = bytes(data)
                if not args.raw:
                    out = ANSI.sub(b"", out)
                sys.stdout.buffer.write(out.replace(b"\r", b""))
                sys.stdout.flush()
            else:
                time.sleep(0.02)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
