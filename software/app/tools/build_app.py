#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Build the installable RCTree app with PyInstaller (no Python needed to run it).

    pip install -e ".[build]"
    python tools/build_app.py

Output in dist/:
  macOS    RCTree.app  (+ RCTree-macos.zip)   ad-hoc signed, with the audio
           capture / microphone usage texts macOS needs for its permission prompts
  Windows  RCTree/RCTree.exe  (+ RCTree-windows.zip)
  Linux    RCTree/RCTree      (+ RCTree-linux.tar.gz)

One-folder builds (not one-file): the app starts its window and tray as
child processes of itself, which then start instantly.
"""

import importlib.util
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PKG = HERE / "rctree_app"
BUILD = HERE / "build"
DIST = HERE / "dist"
NAME = "RCTree"
VERSION = "1.2.0"
SYSTEM = platform.system()

sys.path.insert(0, str(HERE))
from rctree_app.icon import draw  # noqa: E402


def icons() -> Path:
    """App icon: .icns (macOS), .ico (Windows), .png (Linux)."""
    BUILD.mkdir(exist_ok=True)
    if SYSTEM == "Darwin":
        iconset = BUILD / "RCTree.iconset"
        iconset.mkdir(exist_ok=True)
        for size in (16, 32, 64, 128, 256, 512):
            draw(size).save(iconset / f"icon_{size}x{size}.png")
            draw(size * 2).save(iconset / f"icon_{size}x{size}@2x.png")
        out = BUILD / "RCTree.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
        return out
    if SYSTEM == "Windows":
        out = BUILD / "RCTree.ico"
        draw(256).save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        return out
    out = BUILD / "RCTree.png"
    draw(256).save(out)
    return out


def have(mod: str) -> bool:
    return importlib.util.find_spec(mod) is not None


def pyinstaller(icon: Path) -> None:
    sep = os.pathsep
    data = [(PKG / "assets", "rctree_app/assets"), (PKG / "vendor", "rctree_app/vendor"),
            (PKG / "scene3d", "rctree_app/scene3d")]
    data += [(js, "rctree_app") for js in PKG.glob("*.js")]
    entry = BUILD / "rctree_entry.py"
    entry.write_text("from rctree_app.cli import main\n\nmain()\n")
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", NAME,
            "--windowed", "--onedir", "--icon", str(icon),
            "--distpath", str(DIST), "--workpath", str(BUILD / "pyi"), "--specpath", str(BUILD),
            "--paths", str(HERE)]
    for src, dst in data:
        args += ["--add-data", f"{src}{sep}{dst}"]
    for mod in ("nicegui", "webview", "sounddevice", "_sounddevice_data", "libusb_package",
                "imageio_ffmpeg", "pystray", "soundcard", "zeroconf"):
        if have(mod):
            args += ["--collect-all", mod]
    for mod in ("rctree_app", "uvicorn", "yt_dlp", "engineio", "socketio"):
        if have(mod):
            args += ["--collect-submodules", mod]
    if SYSTEM == "Darwin":
        args += ["--osx-bundle-identifier", "com.rctree.dashboard"]
        for mod in ("CoreAudio", "AppKit", "WebKit", "Quartz"):
            if have(mod):
                args += ["--hidden-import", mod]
    args.append(str(entry))
    print(" ".join(args))
    subprocess.run(args, check=True, cwd=HERE)


def macos_finish() -> None:
    app = DIST / f"{NAME}.app"
    plist_path = app / "Contents" / "Info.plist"
    info = plistlib.loads(plist_path.read_bytes())
    info.update({
        "CFBundleDisplayName": NAME,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHighResolutionCapable": True,
        # the permission prompts (system audio for music sync, mic for buzzer live input)
        "NSAudioCaptureUsageDescription":
            "RCTree listens to what this Mac plays to sync the tree's lights to the music.",
        "NSMicrophoneUsageDescription":
            "RCTree can play the microphone on the tree's buzzer.",
        # phones on the same network control the tree through this app (remote.py)
        "NSLocalNetworkUsageDescription":
            "RCTree lets paired phones on your network control the tree.",
        "NSBonjourServices": ["_rctree._tcp"],
    })
    plist_path.write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    out = DIST / f"{NAME}-macos.zip"
    out.unlink(missing_ok=True)
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(out)], check=True)
    print("built", app, "and", out)


def archive() -> None:
    folder = DIST / NAME
    if SYSTEM == "Windows":
        out = shutil.make_archive(str(DIST / f"{NAME}-windows"), "zip", DIST, NAME)
    else:
        out = DIST / f"{NAME}-linux.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(folder, arcname=NAME)
    print("built", folder, "and", out)


def main() -> None:
    pyinstaller(icons())
    if SYSTEM == "Darwin":
        macos_finish()
    else:
        archive()


if __name__ == "__main__":
    main()
