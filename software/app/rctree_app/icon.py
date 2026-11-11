"""The RCTree icon, drawn with Pillow (tray icon and the packaged app's icon)."""

from __future__ import annotations


def draw(size: int = 1024, background: bool = True):
    from PIL import Image, ImageDraw

    s = size
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if background:
        d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=(9, 14, 22, 255))
    green, mask = (31, 140, 72, 255), (23, 105, 54, 255)
    cx = s / 2
    # three tiers, bottom first, like the PCB outline
    tiers = [(0.86, 0.36, 0.30), (0.66, 0.29, 0.25), (0.46, 0.22, 0.24)]
    for base, half, height in tiers:
        y0 = s * base
        d.polygon([(cx - s * half, y0), (cx + s * half, y0), (cx, y0 - s * height)], fill=green)
    d.rectangle((cx - s * 0.035, s * 0.86, cx + s * 0.035, s * 0.93), fill=mask)
    # LEDs at the tier tips
    leds = [(0.86, 0.36, (255, 60, 60)), (0.66, 0.29, (255, 190, 40)),
            (0.46, 0.22, (70, 140, 255)), (0.86, -0.36, (90, 230, 255)),
            (0.66, -0.29, (255, 80, 220)), (0.46, -0.22, (120, 255, 120))]
    r = s * 0.045
    from PIL import ImageFilter
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    pts = [(cx + s * off * 0.92, s * base - s * 0.02, col) for base, off, col in leds]
    for x, y, col in pts:
        g.ellipse((x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2), fill=col + (150,))
    im = Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(s * 0.025)))
    d = ImageDraw.Draw(im)
    for x, y, col in pts:
        d.ellipse((x - r, y - r, x + r, y + r), fill=col + (255,))
    # star
    ty = s * 0.20
    d.ellipse((cx - r * 1.3, ty - r * 1.3, cx + r * 1.3, ty + r * 1.3), fill=(255, 235, 140, 255))
    return im


def tray_image():
    return draw(64, background=False)
