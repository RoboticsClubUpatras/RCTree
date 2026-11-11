#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
RCTree host tool: control, telemetry, pixel streaming, audio and firmware
update over the tree's USB network link. Python 3 standard library only.

    rctree.py info | status | watch [-p MS] | effects
    rctree.py effect NAME|INDEX | next | prev | auto on|off | speed PCT
    rctree.py brightness 0-255 | power-limit MA | color-correction R G B
    rctree.py fill RRGGBB | pixel I RRGGBB | pixels [START] HEX.. | get-pixels | resume
    rctree.py geometry [-o FILE]
    rctree.py ddp-demo [-s SECONDS] [--fps N]
    rctree.py tone HZ [MS] | notes "HZ:MS,HZ:MS,.." | volume 0-100 | play FILE.wav | stop-sound
    rctree.py identify | reboot | dfu [FIRMWARE.bin]
    rctree.py raw '{"cmd":"..."}'

The tree is found automatically from this computer's interfaces (it leases
us 10.77.N.2 and is 10.77.N.1); --host to pick one. See PROTOCOL.md.
"""

import argparse
import colorsys
import json
import math
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import wave

PORT_CTRL = 5577
PORT_DDP = 4048
PORT_AUDIO = 5578
PCM_RATE = 8000


def find_trees():
    """Tree addresses from this computer's interface list (stdlib only)."""
    cmd = ["ipconfig"] if sys.platform == "win32" else ["ifconfig"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    if not out and sys.platform.startswith("linux"):
        out = subprocess.run(["ip", "-4", "addr"], capture_output=True, text=True).stdout
    nets = sorted(set(re.findall(r"\b10\.77\.(\d{1,3})\.2\b", out)), key=int)
    found = [f"10.77.{n}.1" for n in nets]
    if re.search(r"\b192\.168\.7\.2\b", out):      # firmware before per-tree subnets
        found.append("192.168.7.1")
    return found


class Tree:
    def __init__(self, host="10.77.1.1", timeout=1.0):
        self.host = host
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(timeout)
        self._id = 0

    # ---- control ------------------------------------------------------------
    def cmd(self, cmd, retries=2, **args):
        self._id += 1
        req = dict(cmd=cmd, id=self._id, **args)
        data = json.dumps(req, separators=(",", ":")).encode()
        for _ in range(retries + 1):
            self.sock.sendto(data, (self.host, PORT_CTRL))
            try:
                while True:
                    rep = json.loads(self.sock.recv(2048))
                    if rep.get("id") == self._id:
                        return rep
            except socket.timeout:
                continue
        raise TimeoutError(f"no reply from {self.host}:{PORT_CTRL} to {cmd}")

    def check(self, cmd, **args):
        rep = self.cmd(cmd, **args)
        if not rep.get("ok"):
            raise RuntimeError(f"{cmd}: {rep.get('err')}")
        return rep

    def geometry(self):
        pixels, off = [], 0
        while True:
            rep = self.check("geometry", offset=off, count=6)
            pixels += rep["pixels"]
            off += len(rep["pixels"])
            if off >= rep["total"] or not rep["pixels"]:
                return pixels

    def watch(self, period_ms=1000):
        """Yield telemetry dicts; renews the subscription lease."""
        self.check("subscribe", period_ms=period_ms)
        renew = time.time() + 20
        self.sock.settimeout(max(2.0, 3 * period_ms / 1000))
        try:
            while True:
                if time.time() > renew:
                    self.cmd("subscribe", period_ms=period_ms)
                    renew = time.time() + 20
                try:
                    msg = json.loads(self.sock.recv(2048))
                except socket.timeout:
                    continue
                if msg.get("t") == "telemetry":
                    yield msg
        finally:
            self.cmd("unsubscribe", retries=0)

    # ---- DDP pixels ---------------------------------------------------------
    def ddp_send(self, rgb_bytes, offset=0, push=True, seq=0):
        hdr = struct.pack(">BBBBIH", 0x40 | (0x01 if push else 0), seq & 0x0F, 0x0B, 1,
                          offset, len(rgb_bytes))
        self.sock.sendto(hdr + bytes(rgb_bytes), (self.host, PORT_DDP))

    # ---- audio --------------------------------------------------------------
    def play_pcm(self, samples, chunk=400, target=1600):
        """Stream u8 8 kHz samples, paced by the tree's buffer reports."""
        seq, pos, buffered = 0, 0, 0
        t0 = time.time()
        self.sock.settimeout(0.2)
        while pos < len(samples):
            ahead = (pos - (time.time() - t0) * PCM_RATE)
            if buffered > target or ahead > 2 * target:
                time.sleep(chunk / PCM_RATE / 2)
                buffered -= chunk // 2
                continue
            pkt = struct.pack(">BBH", 0x50, 1, seq & 0xFFFF) + bytes(samples[pos:pos + chunk])
            self.sock.sendto(pkt, (self.host, PORT_AUDIO))
            seq, pos = seq + 1, pos + chunk
            try:
                rep = self.sock.recv(16)
                if len(rep) == 6 and rep[0] == 0x70:
                    buffered = struct.unpack(">H", rep[2:4])[0]
            except socket.timeout:
                pass
        time.sleep(buffered / PCM_RATE + 0.2)


def wav_to_pcm8(path):
    """Read a PCM WAV (8/16/24/32 bit, any rate/channels) -> u8 mono 8 kHz."""
    with wave.open(path, "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    frames = []
    step = width * ch
    for i in range(0, len(raw) - step + 1, step):
        acc = 0
        for c in range(ch):
            b = raw[i + c * width:i + (c + 1) * width]
            if width == 1:
                v = (b[0] - 128) / 128
            else:
                v = int.from_bytes(b, "little", signed=True) / (1 << (8 * width - 1))
            acc += v
        frames.append(acc / ch)
    # resample (linear) to 8 kHz and normalise
    out_n = int(len(frames) * PCM_RATE / rate)
    peak = max(1e-6, max((abs(f) for f in frames), default=0))
    out = bytearray()
    for k in range(out_n):
        x = k * rate / PCM_RATE
        i = int(x)
        f = frames[min(i, len(frames) - 1)]
        if i + 1 < len(frames):
            f += (frames[i + 1] - f) * (x - i)
        out.append(max(0, min(255, int(128 + 127 * f / peak))))
    return out


def ddp_demo(tree, seconds, fps):
    """Rainbow swirl computed on the host from the geometry, sent with DDP."""
    geo = tree.geometry()
    t0 = time.time()
    seq = 0
    while time.time() - t0 < seconds:
        t = time.time() - t0
        frame = bytearray()
        for p in geo:
            hue = (p["az"] / 360 + p["h"] / 512 - t * 0.3) % 1.0
            r, g, b = colorsys.hsv_to_rgb(hue, 1.0, 0.5 + 0.5 * math.sin(t * 3 + p["tier"]))
            frame += bytes((int(r * 255), int(g * 255), int(b * 255)))
        tree.ddp_send(frame, seq=seq)
        seq += 1
        time.sleep(1 / fps)


def dfu(tree, firmware):
    rep = tree.cmd("dfu", retries=0)
    print("tree:", json.dumps(rep))
    exe = shutil.which("dfu-util")
    if not firmware:
        print("tree is now in the ROM USB DFU bootloader (0483:df11)")
        return 0
    if exe is None:
        print("dfu-util not found (brew install dfu-util / apt install dfu-util)")
        return 1
    for _ in range(50):
        r = subprocess.run([exe, "-l"], capture_output=True, text=True)
        if "0483:df11" in r.stdout:
            break
        time.sleep(0.2)
    return subprocess.call([exe, "-a", "0", "-d", "0483:df11", "-s", "0x08000000:leave",
                            "-D", firmware])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=None, help="tree address (default: found automatically)")
    ap.add_argument("command")
    ap.add_argument("args", nargs="*")
    ap.add_argument("-p", "--period", type=int, default=1000)
    ap.add_argument("-s", "--seconds", type=float, default=10)
    ap.add_argument("--fps", type=float, default=40)
    ap.add_argument("-o", "--output")
    a = ap.parse_args()
    host = a.host
    if host is None:
        found = find_trees()
        if not found:
            sys.exit("no tree found: is it plugged in with a data cable? (or use --host)")
        if len(found) > 1:
            print(f"trees: {', '.join(found)}; using {found[0]} (--host to pick)", file=sys.stderr)
        host = found[0]
    t = Tree(host)
    c, args = a.command.replace("-", "_"), a.args

    def show(rep):
        print(json.dumps(rep, indent=2))

    if c in ("info", "status", "effects", "next", "prev", "resume", "get_pixels", "stop_sound",
             "reboot"):
        show(t.check(c))
    elif c == "watch":
        for msg in t.watch(a.period):
            l, m, li = msg["leds"], msg["mcu"], msg["light"]
            print(f"{msg['uptime_ms'] / 1000:8.1f}s  {l['effect']:<9} live={l['live']:<4} "
                  f"{l['fps']:5.1f}fps {l['current_ma']:4}mA  mcu {m['temp_c']}C "
                  f"{m['vdda_mv']}mV  light {li['lux']} lx  audio buf {msg['audio']['buffered']}",
                  flush=True)
    elif c == "effect":
        show(t.check("effect", i=int(args[0])) if args[0].isdigit() else t.check("effect", name=args[0]))
    elif c == "auto":
        show(t.check("auto", on=args[0] in ("on", "1", "true")))
    elif c == "speed":
        show(t.check("speed", percent=int(args[0])))
    elif c == "brightness":
        show(t.check("brightness", value=int(args[0])))
    elif c == "power_limit":
        show(t.check("power_limit", ma=int(args[0])))
    elif c == "color_correction":
        r, g, b = (int(x) for x in args)
        show(t.check("color_correction", r=r, g=g, b=b))
    elif c == "fill":
        show(t.check("fill", rgb=args[0]))
    elif c == "pixel":
        show(t.check("pixel", i=int(args[0]), rgb=args[1]))
    elif c == "pixels":
        start = int(args[0]) if len(args) > 1 else 0
        show(t.check("pixels", start=start, rgb="".join(args[1:] if len(args) > 1 else args)))
    elif c == "geometry":
        geo = t.geometry()
        text = json.dumps(geo, indent=1)
        if a.output:
            open(a.output, "w").write(text + "\n")
            print(f"{len(geo)} pixels -> {a.output}")
        else:
            print(text)
    elif c == "ddp_demo":
        ddp_demo(t, a.seconds, a.fps)
    elif c == "identify":
        show(t.check("identify"))
    elif c == "tone":
        show(t.check("tone", freq=int(args[0]), ms=int(args[1]) if len(args) > 1 else 300))
    elif c == "notes":
        show(t.check("notes", seq=args[0]))
    elif c == "volume":
        show(t.check("volume", value=int(args[0])))
    elif c == "play":
        pcm = wav_to_pcm8(args[0])
        print(f"{len(pcm) / PCM_RATE:.1f} s of audio")
        t.play_pcm(pcm)
    elif c == "dfu":
        return dfu(t, args[0] if args else None)
    elif c == "raw":
        req = json.loads(args[0])
        show(t.cmd(req.pop("cmd"), **req))
    else:
        ap.error(f"unknown command {a.command}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (TimeoutError, RuntimeError) as e:
        sys.exit(f"error: {e}")
