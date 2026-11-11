#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Debug helper: talk to the tree's control port over raw CDC-NCM even when
the host never brings the USB network link up.

Run once as root (macOS needs root to detach its NCM driver):
    sudo <venv>/bin/python scripts/ncm_root_helper.py <spool dir> [tree_ip] [tree_mac]

Then, as a normal user, drop a JSON control request into
<spool dir>/req.json ({"cmd": "info"}); the helper sends it to the tree and
writes everything the tree sends back on its control port within 1.5 s to
<spool dir>/resp.json, then deletes req.json. It only ever sends tree
control requests; it does not run anything.
"""

import json
import os
import struct
import sys
import time

import usb.core
import usb.util

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ncm_inject_dfu import BACKEND, PID, VID, frame, ntb16  # noqa: E402

SPOOL = sys.argv[1]
REQ, RESP = os.path.join(SPOOL, "req.json"), os.path.join(SPOOL, "resp.json")


def open_tree():
    dev = usb.core.find(idVendor=VID, idProduct=PID, backend=BACKEND)
    if dev is None:
        return None
    cfg = dev.get_active_configuration()
    comm = next(i for i in cfg if i.bInterfaceClass == 0x02 and i.bInterfaceSubClass == 0x0D)
    data_if = comm.bInterfaceNumber + 1
    for n in (comm.bInterfaceNumber, data_if):
        try:
            if dev.is_kernel_driver_active(n):
                dev.detach_kernel_driver(n)
        except (usb.core.USBError, NotImplementedError):
            pass
        usb.util.claim_interface(dev, n)
    dev.set_interface_altsetting(interface=data_if, alternate_setting=1)
    alt = usb.util.find_descriptor(cfg, bInterfaceNumber=data_if, bAlternateSetting=1)
    ep_out = usb.util.find_descriptor(alt, custom_match=lambda e: not (e.bEndpointAddress & 0x80))
    ep_in = usb.util.find_descriptor(alt, custom_match=lambda e: e.bEndpointAddress & 0x80)
    return dev, ep_out, ep_in


def udp_payloads(ntb: bytes, port: int = 5577):
    """Yield UDP payloads from source port `port` in an NTB16."""
    if len(ntb) < 12 or ntb[:4] != b"NCMH":
        return
    ndp = struct.unpack_from("<H", ntb, 10)[0]
    wlen = struct.unpack_from("<H", ntb, ndp + 4)[0]
    for k in range((wlen - 8) // 4):
        idx, ln = struct.unpack_from("<HH", ntb, ndp + 8 + 4 * k)
        if idx == 0:
            break
        eth = ntb[idx:idx + ln]
        if len(eth) > 42 and eth[12:14] == b"\x08\x00" and eth[23] == 17:
            ihl = (eth[14] & 0xF) * 4
            u = 14 + ihl
            sport = struct.unpack_from("!H", eth, u)[0]
            if sport == port:
                yield eth[u + 8:]


def main() -> None:
    tree = None
    seq = 0
    print("helper ready, spool:", SPOOL, flush=True)
    while True:
        if not os.path.exists(REQ):
            time.sleep(0.1)
            continue
        try:
            req = open(REQ, "rb").read().strip()
            os.unlink(REQ)
            json.loads(req)
        except (OSError, ValueError) as e:
            print("bad request:", e, flush=True)
            continue
        replies, err = [], None
        for attempt in range(2):
            try:
                if tree is None:
                    tree = open_tree()
                if tree is None:
                    err = "tree not on USB"
                    break
                dev, ep_out, ep_in = tree
                ep_out.write(ntb16(frame(req), seq & 0xFFFF), timeout=1000)
                seq += 1
                t0 = time.time()
                while time.time() - t0 < 1.5:
                    try:
                        data = bytes(ep_in.read(2048, timeout=300))
                    except usb.core.USBTimeoutError:
                        continue
                    for p in udp_payloads(data):
                        try:
                            replies.append(json.loads(p))
                        except ValueError:
                            replies.append({"raw": p.decode(errors="replace")})
                err = None
                break
            except usb.core.USBError as e:   # re-enumerated (reboot / DFU): reopen
                err, tree = str(e), None
                time.sleep(0.5)
        out = {"t": time.time(), "req": req.decode(), "replies": replies, "error": err}
        tmp = RESP + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f)
        os.chmod(tmp, 0o666)
        os.replace(tmp, RESP)
        print(time.strftime("%H:%M:%S"), req.decode()[:60], "->", len(replies), "replies", err or "",
              flush=True)


if __name__ == "__main__":
    main()
