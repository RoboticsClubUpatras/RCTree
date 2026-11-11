"""Custom three.js objects for the digital twin (studio light rig, glowing LEDs)."""

from nicegui.elements.scene.scene_object3d import Object3D


class Studio(Object3D, component="studio.js"):
    def __init__(self, level: float = 1.0) -> None:
        super().__init__(level)

    def set_level(self, level: float) -> None:
        self.run_method("set_level", level)


class LedObject(Object3D, component="led.js"):
    def __init__(self, radius: float = 1.4, glow: float = 13.0) -> None:
        super().__init__(radius, glow)

    def set_glow_size(self, size: float) -> None:
        self.run_method("set_glow_size", size)
