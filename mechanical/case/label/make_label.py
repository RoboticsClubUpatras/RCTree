#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Square stickers for the front (lid) and back (tray) of the printed case:
the front is the tree's label with Christmas greetings, the back has short
instructions. Both carry QR codes and links to the repository and the club.

    pip install reportlab segno pymupdf opencv-python-headless
    (fonts: Inter, bundled in fonts/, SIL Open Font License)
    python mechanical/case/label/make_label.py [--size 100]

Writes next to this script:
    rctree_label_front.pdf / _back.pdf   exact sticker size, vector (cut on the edge)
    rctree_label_front.png / _back.png   the same at 600 dpi
    rctree_labels_A4.pdf                 both on A4 at 100 % with corner cut marks
The QR codes are decoded from the rendered PNGs before anything is kept.
"""

import argparse
import sys
from pathlib import Path

import segno
from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
LOGOS = HERE / "logos"
REPO = "https://github.com/RoboticsClubUpatras/RCTree"
CLUB = "https://robotics-club.upatras.gr/"

NAVY = HexColor("#13123E")      # from the club logo
RED = HexColor("#A01B1F")
GREY = HexColor("#555555")
LIGHT = HexColor("#7A7A7A")
GREEN = HexColor("#1E8C4E")
GOLD = HexColor("#E0A100")

# Inter (SIL Open Font License, fonts/OFL.txt), bundled so the labels build the
# same on any computer; it covers the Greek greeting too
FONT_DIR = HERE / "fonts"
FONTS = {"Regular": "Inter-Regular", "Medium": "Inter-Medium", "DemiBold": "Inter-SemiBold",
         "Bold": "Inter-Bold", "Heavy": "Inter-ExtraBold"}
for name, file in FONTS.items():
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / f"{file}.ttf")))


# ---------------------------------------------------------------------------- helpers

def text(c, x, y, s, font, size, color=NAVY, align="left", spacing=0.0):
    c.setFillColor(color)
    t = c.beginText()
    t.setFont(font, size)
    t.setCharSpace(spacing)
    w = pdfmetrics.stringWidth(s, font, size) + spacing * (len(s) - 1)
    t.setTextOrigin(x - (w if align == "right" else w / 2 if align == "center" else 0), y)
    t.textOut(s)
    c.drawText(t)
    return w


def fit(s, font, size, width):
    """Largest size <= size at which s fits in width."""
    while size > 4 and pdfmetrics.stringWidth(s, font, size) > width:
        size -= 0.1
    return size


def image(c, name, x, y, w=None, h=None):
    img = ImageReader(str(LOGOS / name))
    iw, ih = img.getSize()
    if w is None:
        w = h * iw / ih
    if h is None:
        h = w * ih / iw
    c.drawImage(img, x, y, w, h, mask="auto")
    return w, h


def qr(c, url, x, y, size, logo=None):
    """Vector QR code (navy modules), bottom-left at (x, y), quiet zone included.
    With `logo`, high error correction and the logo on a white pad in the middle."""
    q = segno.make(url, error="h" if logo else "m", boost_error=False)
    border = 2
    n = q.symbol_size(border=border)[0]
    m = size / n
    c.setFillColor(white)
    c.rect(x, y, size, size, stroke=0, fill=1)
    c.setFillColor(NAVY)
    for r, row in enumerate(q.matrix_iter(border=border)):
        for col, dark in enumerate(row):
            if dark:
                c.rect(x + col * m, y + size - (r + 1) * m, m + 0.01, m + 0.01, stroke=0, fill=1)
    if logo:
        pad = size * 0.24
        px, py = x + (size - pad) / 2, y + (size - pad) / 2
        c.setFillColor(white)
        c.roundRect(px, py, pad, pad, pad * 0.18, stroke=0, fill=1)
        lw = pad * 0.84
        img = ImageReader(str(LOGOS / logo))
        iw, ih = img.getSize()
        lh = lw * ih / iw
        c.drawImage(img, px + (pad - lw) / 2, py + (pad - lh) / 2, lw, lh, mask="auto")


def led(c, x, y, r, color):
    """A glowing LED dot."""
    for k in range(6, 0, -1):
        c.setFillColor(Color(color.red, color.green, color.blue, alpha=0.06 * (7 - k)))
        c.circle(x, y, r * (1 + 0.45 * k), stroke=0, fill=1)
    c.setFillColor(color)
    c.circle(x, y, r, stroke=0, fill=1)
    c.setFillColor(Color(1, 1, 1, alpha=0.7))
    c.circle(x - r * 0.3, y + r * 0.3, r * 0.3, stroke=0, fill=1)


def led_string(c, x0, x1, y, r):
    """A gently sagging string of coloured LEDs, like the tree's."""
    cols = [RED, GREEN, GOLD, HexColor("#2F6FD6"), RED, GREEN, GOLD, HexColor("#2F6FD6"), RED]
    n = len(cols)
    c.setStrokeColor(HexColor("#2C6E49"))
    c.setLineWidth(0.35 * mm)
    p = c.beginPath()
    p.moveTo(x0, y)
    p.curveTo(x0 + (x1 - x0) / 3, y - 2.2 * mm, x0 + 2 * (x1 - x0) / 3, y - 2.2 * mm, x1, y)
    c.drawPath(p, stroke=1, fill=0)
    for i, col in enumerate(cols):
        t = (i + 0.5) / n
        # cubic Bezier y at t (sag)
        sag = 3 * (1 - t) * t * (1 - t) * 2.2 * mm + 3 * (1 - t) * t * t * 2.2 * mm
        led(c, x0 + t * (x1 - x0), y - sag - 0.9 * mm, r, col)


def qr_block(c, x, w, y, size, url, title, shown, logo=None):
    """QR code centred in [x, x+w] with a title and the link under it."""
    qr(c, url, x + (w - size) / 2, y + 7.2 * mm, size, logo)
    text(c, x + w / 2, y + 4.2 * mm, title, "DemiBold", fit(title, "DemiBold", 7.4, w), NAVY, "center")
    text(c, x + w / 2, y + 1.0 * mm, shown, "Medium", fit(shown, "Medium", 6.2, w), RED, "center")


# ---------------------------------------------------------------------------- the labels

def front(c, S):
    m = 6 * mm
    # the tree (iso render of the 3D model) beside the club logo with the
    # Christmas hat and the title, the two centred on the page as one group
    th, lh, tsize = 50 * mm, 24 * mm, 15
    rw, rh = ImageReader(str(HERE / "tree_iso.png")).getSize()
    lw_, lh_ = ImageReader(str(LOGOS / "rc_logo_santa.png")).getSize()
    tw, lw = th * rw / rh, lh * lw_ / lh_
    # two columns on the same centre lines as the QR codes below
    half = (S - 2 * m) / 2
    x0 = m + half / 2 - tw / 2
    top = S - m
    image(c, "../tree_iso.png", x0, top - th, h=th)
    cx = m + half * 1.5                                 # centre line of the logo column
    col_h = lh + 14.3 * mm                              # logo + two title lines
    ct = top - th / 2 + col_h / 2                       # column top, centred on the tree
    image(c, "rc_logo_santa.png", cx - lw / 2, ct - lh, h=lh)
    text(c, cx, ct - lh - 7 * mm, "PCB Christmas", "Bold", tsize, NAVY, "center")
    text(c, cx, ct - lh - 13.3 * mm, "Tree", "Bold", tsize, NAVY, "center")

    # greeting
    g = "Merry Christmas 2026!"
    text(c, S / 2, S - 61.5 * mm, g, "Heavy", fit(g, "Heavy", 17, S - 2 * m), RED, "center")
    text(c, S / 2, S - 67 * mm, "Καλά Χριστούγεννα & Χρόνια Πολλά", "DemiBold", 8.5, NAVY, "center")

    # links
    half = (S - 2 * m) / 2
    y = m - 1.5 * mm
    qr_block(c, m, half, y, 17 * mm, REPO, "The tree, apps & docs",
             "github.com/RoboticsClubUpatras/RCTree")
    qr_block(c, m + half, half, y, 17 * mm, CLUB, "Robotics Club", "robotics-club.upatras.gr",
             logo="rc_logo.png")


STEPS = [
    ("Power it", "Plug it into a computer, phone or USB charger with a USB-C cable. "
                 "It plays a jingle and lights up in a slow candy cane."),
    ("Control it", "Get the free RCTree app for Windows, macOS, Linux, Android or iOS "
                   "(scan the GitHub code): effects, colours, music sync, buzzer."),
    ("From a phone", "Plug the tree into the phone, or pair the phone with the desktop "
                     "app: Settings › Phones › Pair a phone."),
    ("Pack it", "Unplug it, take the two half boards off the main board and lay all "
                "three in their pockets. Press the lid on until it clicks."),
]


def wrap(s, font, size, width):
    words, lines, cur = s.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if pdfmetrics.stringWidth(t, font, size) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur]


def back(c, S):
    m = 6 * mm
    # header
    image(c, "rc_logo.png", m, S - m - 11 * mm, h=11 * mm)
    text(c, m + 23 * mm, S - m - 6.2 * mm, "RCTree", "Heavy", 17, NAVY)
    text(c, m + 23.3 * mm, S - m - 10.6 * mm, "How to use your tree", "DemiBold", 8.5, RED)
    led(c, S - m - 3 * mm, S - m - 3 * mm, 1.0 * mm, RED)
    led(c, S - m - 8 * mm, S - m - 6.5 * mm, 1.0 * mm, GREEN)
    led(c, S - m - 3 * mm, S - m - 10 * mm, 1.0 * mm, GOLD)

    # steps
    y = S - m - 17.5 * mm
    x_num, x_txt = m + 2.6 * mm, m + 7.2 * mm
    width = S - m - x_txt
    for i, (head, body) in enumerate(STEPS, 1):
        c.setFillColor(RED)
        c.circle(x_num, y + 1.1 * mm, 2.4 * mm, stroke=0, fill=1)
        text(c, x_num, y + 0.1 * mm, str(i), "Bold", 8, white, "center")
        text(c, x_txt, y + 0.3 * mm, head, "Bold", 8, NAVY)
        y -= 3.5 * mm
        for line in wrap(body, "Medium", 6.6, width):
            text(c, x_txt, y, line, "Medium", 6.6, GREY)
            y -= 2.75 * mm
        y -= 1.6 * mm

    # care line
    care = "5 V USB only  ·  keep dry  ·  hold by the edges  ·  very bright LEDs"
    text(c, S / 2, y + 0.4 * mm, care, "DemiBold", fit(care, "DemiBold", 6.4, S - 2 * m), RED, "center")

    # links + credit
    half = (S - 2 * m) / 2
    qr_block(c, m, half, m + 1.3 * mm, 17 * mm, REPO, "Apps, docs & source",
             "github.com/RoboticsClubUpatras/RCTree")
    qr_block(c, m + half, half, m + 1.3 * mm, 17 * mm, CLUB, "Robotics Club",
             "robotics-club.upatras.gr", logo="rc_logo.png")
    credit = "Design by Ioannis Tsenempis, Redesign by Ilias Kringos"
    text(c, S / 2, m - 2.6 * mm, credit, "Regular", fit(credit, "Regular", 5.8, S - 2 * m), LIGHT, "center")


# ---------------------------------------------------------------------------- output

def sticker_pdf(path, draw, S):
    c = canvas.Canvas(str(path), pagesize=(S, S))
    c.setTitle(path.stem)
    draw(c, S)
    c.showPage()
    c.save()


def a4_sheet(path, S):
    W, H = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("RCTree case labels (print at 100 %)")
    gap = 14 * mm
    x = (W - S) / 2
    ys = [H - 18 * mm - S, H - 18 * mm - 2 * S - gap]
    for draw, y, name in zip((front, back), ys, ("front (lid)", "back (tray)")):
        c.saveState()
        c.translate(x, y)
        draw(c, S)
        c.restoreState()
        # corner cut marks, outside the sticker
        c.setStrokeColor(LIGHT)
        c.setLineWidth(0.2)
        L, o = 5 * mm, 1.5 * mm
        for cx, sx in ((x, -1), (x + S, 1)):
            for cy, sy in ((y, -1), (y + S, 1)):
                c.line(cx + sx * o, cy, cx + sx * (o + L), cy)
                c.line(cx, cy + sy * o, cx, cy + sy * (o + L))
        text(c, x + 9 * mm, y - 4.5 * mm, f"RCTree {name} · {S / mm:.0f} x {S / mm:.0f} mm · "
             "print at 100 % (actual size), cut on the marks", "Regular", 6.5, LIGHT)
    c.showPage()
    c.save()


def render_png(pdf, png, dpi=600):
    import fitz
    doc = fitz.open(str(pdf))
    doc[0].get_pixmap(dpi=dpi).save(str(png))


def check_qr(png):
    """Decode every QR code on the rendered sticker."""
    import cv2
    img = cv2.imread(str(png))
    img = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    ok, found, _, _ = cv2.QRCodeDetector().detectAndDecodeMulti(img)
    return sorted(f for f in found if f) if ok else []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=float, default=100, help="sticker side in mm (default 100)")
    S = ap.parse_args().size * mm
    out = {}
    for name, draw in (("front", front), ("back", back)):
        pdf = HERE / f"rctree_label_{name}.pdf"
        png = pdf.with_suffix(".png")
        sticker_pdf(pdf, draw, S)
        render_png(pdf, png)
        out[name] = check_qr(png)
        print(f"{pdf.name}: QR codes read back: {out[name]}")
    if any(out[k] != sorted([REPO, CLUB]) for k in out):
        sys.exit("a QR code did not decode to its link")
    a4_sheet(HERE / "rctree_labels_A4.pdf", S)
    print("rctree_labels_A4.pdf written")


if __name__ == "__main__":
    main()
