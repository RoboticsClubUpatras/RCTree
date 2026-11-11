"""Circular colour picker element (vendored iro.js, MPL-2.0, see vendor/iro)."""

from __future__ import annotations

from typing import Callable, Optional

from nicegui.element import Element


class ColorWheel(Element, component="color_wheel.js", esm={"iro": "vendor/iro"}):
    def __init__(self, value: str = "#ffffff", size: int = 240, kelvin: bool = True,
                 on_change: Optional[Callable[[str], None]] = None,
                 on_end: Optional[Callable[[str], None]] = None) -> None:
        super().__init__()
        self._props["value"] = value
        self._props["size"] = size
        self._props["kelvin"] = kelvin
        if on_change:
            self.on("change", lambda e: on_change(e.args["hex"]))
        if on_end:
            self.on("end", lambda e: on_end(e.args["hex"]))

    def set_color(self, hex_color: str) -> None:
        self.run_method("setColor", hex_color)
