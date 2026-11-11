#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Last-resort recovery: send {"cmd":"dfu"} to a tree whose USB network link
never comes up (the host never sees the link as connected), by speaking
CDC-NCM directly over USB instead of through the OS network stack.

Selects the data interface's alternate 1 itself and pushes one NTB16 with
an Ethernet/IPv4/UDP frame to the tree's control port. The tree then
reboots into the ROM DFU bootloader (USB 0483:df11); flash it with the app
(Settings -> Firmware) or dfu-util.

macOS needs root to detach its NCM driver:
    sudo <venv>/bin/python scripts/ncm_inject_dfu.py [tree_ip] [tree_mac]
Needs pyusb + libusb (libusb-package), as in the app's venv.
"""

import json
import struct
import sys
import time

import usb.core
import usb.util

try:
    import libusb_package
    BACKEND = libusb_package.get_libusb1_backend()
except ImportError:
    BACKEND = None

VID, PID = 0x2FE3, 0x0100
TREE_IP = sys.argv[1] if len(sys.argv) > 1 else "10.77.48.1"
TREE_MAC = bytes.fromhex((sys.argv[2] if len(sys.argv) > 2 else "025254" + "0eacbf").replace(":", ""))
HOST_MAC = bytes.fromhex("025248") + TREE_MAC[3:]
HOST_IP = ".".join(TREE_IP.split(".")[:3] + ["2"])


def csum(b: bytes) -> int:
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def frame(payload: bytes) -> bytes:
    src = bytes(int(x) for x in HOST_IP.split("."))
    dst = bytes(int(x) for x in TREE_IP.split("."))
    sport, dport = 40123, 5577
    ulen = 8 + len(payload)
    pseudo = src + dst + struct.pack("!BBH", 0, 17, ulen)
    udp = struct.pack("!HHHH", sport, dport, ulen, 0) + payload
    uc = csum(pseudo + udp) or 0xFFFF
    udp = struct.pack("!HHHH", sport, dport, ulen, uc) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + ulen, 1, 0x4000, 64, 17, 0, src, dst)
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    return TREE_MAC + HOST_MAC + b"\x08\x00" + ip + udp


def ntb16(dgram: bytes, seq: int) -> bytes:
    ndp_off, dg_off = 12, 28
    total = dg_off + len(dgram)
    if total % 64 == 0:                       # avoid needing a zero-length packet
        total += 1
    nth = struct.pack("<IHHHH", 0x484D434E, 12, seq, total, ndp_off)
    ndp = struct.pack("<IHH", 0x304D434E, 16, 0) + struct.pack("<HHHH", dg_off, len(dgram), 0, 0)
    out = nth + ndp + dgram
    return out + b"\0" * (total - len(out))


def main() -> None:
    dev = usb.core.find(idVendor=VID, idProduct=PID, backend=BACKEND)
    if dev is None:
        sys.exit("tree not found on USB")
    cfg = dev.get_active_configuration()
    comm = next(i for i in cfg if i.bInterfaceClass == 0x02 and i.bInterfaceSubClass == 0x0D)
    data_if = comm.bInterfaceNumber + 1
    for n in (comm.bInterfaceNumber, data_if):
        try:
            if dev.is_kernel_driver_active(n):
                dev.detach_kernel_driver(n)
        except (usb.core.USBError, NotImplementedError) as e:
            print(f"detach interface {n}: {e}")
        usb.util.claim_interface(dev, n)
    dev.set_interface_altsetting(interface=data_if, alternate_setting=1)
    alt = usb.util.find_descriptor(cfg, bInterfaceNumber=data_if, bAlternateSetting=1)
    ep_out = usb.util.find_descriptor(alt, custom_match=lambda e: not (e.bEndpointAddress & 0x80))
    ep_in = usb.util.find_descriptor(alt, custom_match=lambda e: e.bEndpointAddress & 0x80)
    time.sleep(0.2)
    req = json.dumps({"cmd": "dfu", "id": 7}).encode()
    for seq in range(3):
        n = ep_out.write(ntb16(frame(req), seq), timeout=1000)
        print(f"sent NTB {seq} ({n} bytes) to {TREE_IP}")
        try:
            r = bytes(ep_in.read(2048, timeout=400))
            print("tree replied:", r[:16].hex(), "...")
        except usb.core.USBError:
            pass
        time.sleep(0.3)
    for _ in range(30):
        if usb.core.find(idVendor=0x0483, idProduct=0xDF11, backend=BACKEND):
            print("ROM DFU bootloader is up: flash the firmware now")
            return
        time.sleep(0.2)
    print("no DFU device appeared")


if __name__ == "__main__":
    main()
