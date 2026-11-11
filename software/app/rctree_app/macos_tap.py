"""
macOS system audio capture without extra drivers (macOS 14.2+).

A Core Audio *process tap* of the whole system output is wrapped in a private
aggregate device (visible to this process only) and read like any input with
sounddevice. Audio keeps playing on the speakers (the tap is not muted).

macOS asks once for "System Audio Recording" permission. The packaged
RCTree.app declares NSAudioCaptureUsageDescription so the prompt appears;
when running from source, allow the terminal app under Privacy & Security ->
Screen & System Audio Recording, otherwise the tap delivers silence.
"""

from __future__ import annotations

import ctypes
import logging
import platform
import uuid
from typing import Optional

log = logging.getLogger("rctree.tap")

TAP_DEVICE_NAME = "RCTree System Audio"


def supported() -> bool:
    if platform.system() != "Darwin":
        return False
    try:
        major, minor = (int(x) for x in platform.mac_ver()[0].split(".")[:2])
        if (major, minor) < (14, 2):
            return False
        import CoreAudio  # noqa: F401
        return hasattr(CoreAudio, "AudioHardwareCreateProcessTap")
    except Exception:
        return False


def permission() -> str:
    """'granted' | 'denied' | 'unknown' (TCC preflight, best effort)."""
    try:
        tcc = ctypes.CDLL("/System/Library/PrivateFrameworks/TCC.framework/TCC")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        svc = cf.CFStringCreateWithCString(None, b"kTCCServiceAudioCapture", 0x08000100)
        tcc.TCCAccessPreflight.restype = ctypes.c_int
        tcc.TCCAccessPreflight.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        return {0: "granted", 1: "denied"}.get(tcc.TCCAccessPreflight(svc, None), "unknown")
    except Exception:
        return "unknown"


class SystemTap:
    """Create/destroy the tap + private aggregate device; exposes the device index."""

    def __init__(self) -> None:
        self.tap_id: Optional[int] = None
        self.agg_id: Optional[int] = None

    def open(self) -> int:
        import CoreAudio as ca
        import sounddevice as sd

        def key(k):
            return k.decode() if isinstance(k, bytes) else k   # PyObjC gives bytes

        desc = ca.CATapDescription.alloc().initStereoGlobalTapButExcludeProcesses_([])
        desc.setName_("RCTree music sync")
        desc.setPrivate_(True)
        desc.setMuteBehavior_(ca.CATapUnmuted)        # keep playing on the speakers
        err, self.tap_id = ca.AudioHardwareCreateProcessTap(desc, None)
        if err:
            raise RuntimeError(f"AudioHardwareCreateProcessTap failed ({err})")
        agg = {
            key(ca.kAudioAggregateDeviceNameKey): TAP_DEVICE_NAME,
            key(ca.kAudioAggregateDeviceUIDKey): str(uuid.uuid4()),
            key(ca.kAudioAggregateDeviceIsPrivateKey): True,
            key(ca.kAudioAggregateDeviceIsStackedKey): False,
            key(ca.kAudioAggregateDeviceTapAutoStartKey): True,
            key(ca.kAudioAggregateDeviceTapListKey): [{
                key(ca.kAudioSubTapUIDKey): desc.UUID().UUIDString(),
                key(ca.kAudioSubTapDriftCompensationKey): True}],
        }
        err, self.agg_id = ca.AudioHardwareCreateAggregateDevice(agg, None)
        if err:
            self.close()
            raise RuntimeError(f"AudioHardwareCreateAggregateDevice failed ({err})")
        # PortAudio only sees devices that existed when it was initialised
        sd._terminate()
        sd._initialize()
        for i, d in enumerate(sd.query_devices()):
            if d["name"] == TAP_DEVICE_NAME and d["max_input_channels"] > 0:
                return i
        self.close()
        raise RuntimeError("tap device not visible to PortAudio")

    def close(self) -> None:
        try:
            import CoreAudio as ca
            if self.agg_id is not None:
                ca.AudioHardwareDestroyAggregateDevice(self.agg_id)
            if self.tap_id is not None:
                ca.AudioHardwareDestroyProcessTap(self.tap_id)
        except Exception:
            log.exception("tap cleanup failed")
        self.agg_id = self.tap_id = None
