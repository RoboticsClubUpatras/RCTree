"""
Host-side network setup for the tree's USB Ethernet link.

The tree runs a DHCP server, so normally nothing needs doing. This module
finds connected trees, explains what is wrong when one is not reachable and
fixes the common cases with one click (macOS: enable DHCP on the "RCTree"
network service; Linux: bring the interface up with NetworkManager).

Discovery: every tree gives the host side of its link a MAC
02:52:48:xx:xx:xx (xx = tree id from the chip UID) and leases it
10.77.N.2 with the tree at 10.77.N.1, so the host's own interface list
says which trees are connected and where, without scanning any network.
"""

from __future__ import annotations

import platform
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

TREE_MAC_PREFIX = "02:52:48"              # host side of a tree link (firmware tree_id.c)
LEGACY_MACS = {"02:52:43:54:00:02"}       # firmware before per-tree identity (192.168.7.x)
SERVICE_HINT = "RCTree"


@dataclass
class Link:
    iface: str
    mac: str
    host_ip: str            # our address on the link ("" until DHCP)
    tree_ip: str            # the tree's address ("" until DHCP)

    @property
    def tree_id(self) -> str:
        return self.mac.replace(":", "")[6:] if self.mac.startswith(TREE_MAC_PREFIX) else "legacy"


def is_tree_mac(mac: str) -> bool:
    mac = mac.replace("-", ":").lower()
    return mac.startswith(TREE_MAC_PREFIX) or mac in LEGACY_MACS


def find_links() -> list[Link]:
    """All tree USB links currently present on this computer."""
    import psutil
    out = []
    for name, addrs in psutil.net_if_addrs().items():
        mac = next((a.address for a in addrs if a.family == psutil.AF_LINK), "")
        mac = mac.replace("-", ":").lower()
        if not is_tree_mac(mac):
            continue
        ip = next((a.address for a in addrs if a.family == socket.AF_INET), "")
        tree = ".".join(ip.split(".")[:3] + ["1"]) if ip else ""
        out.append(Link(name, mac, ip, tree))
    return sorted(out, key=lambda link: link.mac)


@dataclass
class LinkStatus:
    found: bool             # USB network adapter present
    iface: str = ""
    service: str = ""       # macOS network service name
    ipv4: str = ""          # host address on the link
    active: bool = False
    message: str = ""
    can_fix: bool = False


def _run(cmd: list[str], timeout: float = 4.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def diagnose(iface: Optional[str] = None) -> LinkStatus:
    """Status of the link on `iface`, or of the first tree link found."""
    system = platform.system()
    if system == "Darwin":
        return _diag_macos(iface)
    if system == "Linux":
        return _diag_linux(iface)
    if system == "Windows":
        return _diag_windows(iface)
    return LinkStatus(False, message=f"unsupported OS {system}")


def _diag_macos(want: Optional[str]) -> LinkStatus:
    ports = _run(["networksetup", "-listallhardwareports"])
    found = re.findall(r"Hardware Port: ([^\n]*RCTree[^\n]*)\nDevice: (\S+)", ports)
    if not found:
        return LinkStatus(False, message="No RCTree USB network adapter. Check the USB-C cable "
                          "(it must carry data) and that the tree is powered.")
    service, iface = next(((s, d) for s, d in found if d == want), found[0])
    service = service.strip()
    ifc = _run(["ifconfig", iface])
    ip = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", ifc)
    active = "status: active" in ifc
    st = LinkStatus(True, iface, service, ip.group(1) if ip else "", active)
    if not active:
        st.message = f"{iface} is inactive: the tree's USB link is not up (try re-plugging)."
    elif not st.ipv4:
        st.message = f"{iface} has no address: DHCP is off for '{service}'."
        st.can_fix = True
    else:
        st.message = f"{iface} ({service}) has {st.ipv4}."
    return st


def _diag_linux(want: Optional[str]) -> LinkStatus:
    for dev in sorted(Path("/sys/class/net").glob("*"), key=lambda d: d.name != want):
        try:
            mac = (dev / "address").read_text().strip().lower()
        except OSError:
            continue
        if is_tree_mac(mac):
            iface = dev.name
            out = _run(["ip", "-4", "-o", "addr", "show", iface])
            ip = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            up = "UP" in _run(["ip", "link", "show", iface])
            st = LinkStatus(True, iface, "", ip.group(1) if ip else "", up)
            if not st.ipv4:
                st.message = f"{iface} has no IPv4 address (DHCP not run)."
                st.can_fix = bool(shutil.which("nmcli"))
            else:
                st.message = f"{iface} has {st.ipv4}."
            return st
    return LinkStatus(False, message="No RCTree USB network adapter found (cable/power?).")


def _diag_windows(want: Optional[str]) -> LinkStatus:
    out = _run(["powershell", "-NoProfile", "-Command",
                "Get-NetAdapter | Where-Object {$_.MacAddress -like '02-52-48-*'} | "
                "ForEach-Object { $_.Name + '|' + $_.Status }"])
    rows = [r.split("|", 1) for r in out.splitlines() if "|" in r]
    if not rows:
        return LinkStatus(False, message="No RCTree adapter. Check the USB-C cable (it must "
                          "carry data). Firmware older than the NCM link needs an update.")
    name, status = next((r for r in rows if r[0] == want), rows[0])
    up = status.strip().lower() == "up"
    link = next((x for x in find_links() if x.iface == name), None)
    ip = link.host_ip if link else ""
    st = LinkStatus(True, name, "", ip, up)
    st.message = (f"'{name}' has {ip}." if ip else
                  f"'{name}' is {status.strip()} without an address (re-plug the tree).")
    return st


def fix(st: LinkStatus) -> str:
    """Try to bring the link up. May show an OS admin prompt. Returns a message."""
    system = platform.system()
    if system == "Darwin" and st.service:
        script = f'do shell script "networksetup -setdhcp \\"{st.service}\\"" with administrator privileges'
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        return "DHCP enabled" if r.returncode == 0 else (r.stderr.strip() or "cancelled")
    if system == "Linux" and st.iface and shutil.which("nmcli"):
        r = subprocess.run(["nmcli", "device", "connect", st.iface], capture_output=True, text=True)
        return r.stdout.strip() or r.stderr.strip()
    return "No automatic fix for this case."
