"""
Firmware update over USB through the STM32's ROM bootloader (DfuSe).

The tree is asked to reboot into its ROM bootloader (command "dfu"), which
enumerates as 0483:df11. The image is then erased/written/verified page by
page with ST's DfuSe extensions, and the device is told to leave DFU mode
and start the new firmware. Pure Python (pyusb + bundled libusb); on
Windows the bootloader needs the WinUSB driver (Zadig) for libusb access.
"""

from __future__ import annotations

import struct
import time
from typing import Callable, Optional

VID, PID = 0x0483, 0xDF11
FLASH_BASE = 0x08000000
PAGE = 2048                       # STM32G0B1 flash page

DFU_DNLOAD, DFU_UPLOAD, DFU_GETSTATUS, DFU_CLRSTATUS, DFU_ABORT = 1, 2, 3, 4, 6
ST_DNBUSY, ST_DNLOAD_IDLE, ST_ERROR, ST_IDLE, ST_MANIFEST = 4, 5, 10, 2, 7


class DfuError(Exception):
    pass


def _backend():
    import libusb_package
    return libusb_package.get_libusb1_backend()


def find_device():
    import usb.core
    return usb.core.find(idVendor=VID, idProduct=PID, backend=_backend())


def wait_for_device(timeout: float = 15.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        dev = find_device()
        if dev is not None:
            return dev
        time.sleep(0.3)
    raise DfuError("ROM bootloader (0483:df11) did not appear on USB")


class DfuSe:
    def __init__(self, dev):
        self.dev = dev
        dev.set_configuration()
        import usb.util
        usb.util.claim_interface(dev, 0)
        dev.set_interface_altsetting(0, 0)       # alt 0 = internal flash
        self.xfer = self._transfer_size()

    def _transfer_size(self) -> int:
        cfg = self.dev.get_active_configuration()
        extra = bytes(cfg[(0, 0)].extra_descriptors or b"")
        i = 0
        while i + 1 < len(extra):
            ln, typ = extra[i], extra[i + 1]
            if typ == 0x21 and ln >= 7:          # DFU functional descriptor
                return struct.unpack("<H", extra[i + 5:i + 7])[0]
            i += max(ln, 1)
        return 1024

    def _status(self) -> tuple[int, int, int]:
        r = self.dev.ctrl_transfer(0xA1, DFU_GETSTATUS, 0, 0, 6, timeout=5000)
        status, poll = r[0], r[1] | r[2] << 8 | r[3] << 16
        return status, poll, r[4]

    def _wait_idle(self) -> None:
        while True:
            status, poll, state = self._status()
            if state == ST_ERROR or status != 0:
                self.dev.ctrl_transfer(0x21, DFU_CLRSTATUS, 0, 0, None)
                raise DfuError(f"DFU error status {status} state {state}")
            if state in (ST_DNLOAD_IDLE, ST_IDLE):
                return
            time.sleep(max(poll, 1) / 1000)

    def _dnload(self, block: int, data: bytes) -> None:
        self.dev.ctrl_transfer(0x21, DFU_DNLOAD, block, 0, data, timeout=5000)
        self._wait_idle()

    def _cmd(self, cmd: int, addr: int) -> None:
        self._dnload(0, struct.pack("<BI", cmd, addr))

    def clear(self) -> None:
        try:
            _, _, state = self._status()
            if state == ST_ERROR:
                self.dev.ctrl_transfer(0x21, DFU_CLRSTATUS, 0, 0, None)
            elif state != ST_IDLE:
                self.dev.ctrl_transfer(0x21, DFU_ABORT, 0, 0, None)
        except Exception:
            pass

    def flash(self, image: bytes, progress: Callable[[str, float], None]) -> None:
        self.clear()
        pages = (len(image) + PAGE - 1) // PAGE
        for p in range(pages):
            self._cmd(0x41, FLASH_BASE + p * PAGE)                 # erase page
            progress("erasing", (p + 1) / pages)
        n = (len(image) + self.xfer - 1) // self.xfer
        self._cmd(0x21, FLASH_BASE)                                # address pointer
        for i in range(n):
            self._dnload(2 + i, image[i * self.xfer:(i + 1) * self.xfer])
            progress("writing", (i + 1) / n)
        # verify
        self.dev.ctrl_transfer(0x21, DFU_ABORT, 0, 0, None)
        self._cmd(0x21, FLASH_BASE)
        self.dev.ctrl_transfer(0x21, DFU_ABORT, 0, 0, None)
        got = bytearray()
        for i in range(n):
            got += bytes(self.dev.ctrl_transfer(0xA1, DFU_UPLOAD, 2 + i, 0, self.xfer, timeout=5000))
            progress("verifying", (i + 1) / n)
        if bytes(got[:len(image)]) != image:
            raise DfuError("verify failed: flash content differs from the image")

    def leave(self) -> None:
        """Start the application (DfuSe 'leave': address + zero-length download)."""
        self.dev.ctrl_transfer(0x21, DFU_ABORT, 0, 0, None)
        self._cmd(0x21, FLASH_BASE)
        self.dev.ctrl_transfer(0x21, DFU_DNLOAD, 0, 0, None)
        try:
            self._status()          # triggers manifestation / reset
        except Exception:
            pass                    # the device resets and disappears: expected
        finally:
            # let go of the (vanished) bootloader device completely: a handle
            # kept open here stopped the host from bringing the tree's
            # network link up when it came back (macOS)
            import usb.util
            try:
                usb.util.release_interface(self.dev, 0)
            except Exception:
                pass
            usb.util.dispose_resources(self.dev)


def update(image_path: str, progress: Optional[Callable[[str, float], None]] = None) -> None:
    """Flash an image to a tree that is already in ROM DFU mode (blocking)."""
    progress = progress or (lambda s, f: None)
    image = open(image_path, "rb").read()
    if not image or len(image) > 128 * 1024:
        raise DfuError(f"image size {len(image)} bytes is not a 128 KB firmware")
    progress("waiting for bootloader", 0.0)
    dfu = DfuSe(wait_for_device())
    dfu.flash(image, progress)
    progress("starting firmware", 1.0)
    dfu.leave()
    kick_link()


TREE_VID, TREE_PID = 0x2FE3, 0x0100      # the tree's own USB id (firmware Kconfig)


def _tree_answers() -> bool:
    """Does any connected tree answer on its control port?"""
    import json
    import socket
    from .network import find_links
    for link in find_links():
        if not link.tree_ip:
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        try:
            s.sendto(json.dumps({"cmd": "ping", "id": 1}).encode(), (link.tree_ip, 5577))
            s.recv(512)
            return True
        except OSError:
            pass
        finally:
            s.close()
    return False


def kick_link(wait: float = 6.0, retries: int = 4) -> bool:
    """After an update the first USB connection of the new firmware sometimes
    never gets its network link up on the host (seen on macOS); re-enumerating
    the tree's USB fixes it. Wait for the tree, re-enumerate if it stays silent."""
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        while time.monotonic() - t0 < wait:
            if _tree_answers():
                return True
            time.sleep(0.5)
        if attempt == retries:
            break
        # host-side re-enumeration (no root needed), from a fresh process:
        # this process held the bootloader device and resets from it did not help
        import subprocess
        from .desktop import self_cmd
        subprocess.run(self_cmd("--usb-reset"), timeout=15, capture_output=True)
    return False


def reset_tree_usb() -> bool:
    import usb.core
    dev = usb.core.find(idVendor=TREE_VID, idProduct=TREE_PID, backend=_backend())
    if dev is None:
        return False
    try:
        dev.reset()
        return True
    except Exception:
        return False
