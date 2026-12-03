"""Vector-style printed textures (dial faces, LCD readings) drawn with Pillow.

Drawn at 2x and downsampled with LANCZOS for anti-aliased ticks and text.
Texture square = the part's front face (planar XZ projection, see AssetPart.texture).
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")]


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    names = (["arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["arial.ttf", "DejaVuSans.ttf"])
    for d in FONT_DIRS:
        for n in names:
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    return ImageFont.load_default(size)


def polar(cx, cy, r, ang_deg):
    """Angle measured clockwise from 12 o'clock (image y grows downwards)."""
    a = math.radians(ang_deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


def dial_png(path: Path, size: int = 2048, max_value: float = 16.0, unit: str = "bar",
             major: float = 2.0, minor: float = 0.5, red_from: float = 12.0) -> Path:
    """White gauge dial, 270 deg scale from bottom-left (0) clockwise to bottom-right (max)."""
    S = size * 2
    img = Image.new("RGB", (S, S), (236, 236, 232))
    d = ImageDraw.Draw(img)
    c = S / 2
    R = S / 2 * 0.985
    d.ellipse([c - R, c - R, c + R, c + R], fill=(244, 244, 240))
    to_ang = lambda v: -135 + 270 * v / max_value
    # red zone band
    r_out, r_in = R * 0.88, R * 0.80
    d.arc([c - r_out, c - r_out, c + r_out, c + r_out], start=to_ang(red_from) - 90, end=to_ang(max_value) - 90,
          fill=(190, 30, 25), width=int(r_out - r_in))
    # outer scale arc
    d.arc([c - r_out, c - r_out, c + r_out, c + r_out], start=-225, end=45, fill=(20, 20, 20), width=int(S * 0.004))
    n_minor = int(round(max_value / minor))
    for i in range(n_minor + 1):
        v = i * minor
        is_major = abs(v / major - round(v / major)) < 1e-6
        is_mid = not is_major and abs(v - round(v)) < 1e-6
        r1 = r_out - (R * 0.13 if is_major else R * 0.085 if is_mid else R * 0.06)
        w = int(S * (0.008 if is_major else 0.0045 if is_mid else 0.003))
        d.line([polar(c, c, r1, to_ang(v)), polar(c, c, r_out, to_ang(v))], fill=(15, 15, 15), width=w)
        if is_major:
            x, y = polar(c, c, R * 0.60, to_ang(v))
            d.text((x, y), f"{v:g}", fill=(15, 15, 15), font=font(int(S * 0.075)), anchor="mm")
    d.text((c, c + R * 0.42), unit, fill=(15, 15, 15), font=font(int(S * 0.085), bold=True), anchor="mm")
    d.text((c, c + R * 0.62), "Cl. 1.0", fill=(70, 70, 70), font=font(int(S * 0.04)), anchor="mm")
    d.text((c, c - R * 0.28), "EN 837-1", fill=(110, 110, 110), font=font(int(S * 0.035)), anchor="mm")
    img = img.resize((size, size), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def tag_plate_png(path: Path, aspect: float, size: int = 1024) -> Path:
    """Blank stainless tag plate (engraved border, 4 rivets) drawn in the centre band of a
    square texture whose width = the plate width; height band = aspect * width.
    The viewer can replace this texture with one carrying the real tag text."""
    S = size * 2
    img = Image.new("RGB", (S, S), (60, 62, 64))
    d = ImageDraw.Draw(img)
    h = S * aspect
    y0, y1 = (S - h) / 2, (S + h) / 2
    d.rectangle([0, y0, S, y1], fill=(206, 208, 210))
    for i in range(0, S, 6):  # faint brushed streaks
        shade = 200 + (i * 7919 % 13)
        d.line([(0, y0 + (i % int(h))), (S, y0 + (i % int(h)))], fill=(shade, shade + 2, shade + 4), width=1)
    m = S * 0.04
    d.rounded_rectangle([m, y0 + m, S - m, y1 - m], radius=S * 0.02, outline=(40, 42, 45), width=int(S * 0.008))
    r = S * 0.018
    for cx in (m * 0.55, S - m * 0.55):
        for cy in (y0 + m * 0.55 + h * 0.0, y1 - m * 0.55):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(150, 152, 155), outline=(90, 92, 95), width=4)
    img = img.resize((size, size), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


# seven-segment digits: segments a b c d e f g
SEGMENTS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd",
            "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg", "-": "g"}


def seven_seg(d: ImageDraw.ImageDraw, x: float, y: float, w: float, h: float, ch: str, color) -> None:
    """Draw one 7-segment digit with top-left corner (x, y)."""
    t = w * 0.18                      # segment thickness
    sk = w * 0.12                     # italic skew
    def seg(x0, y0, x1, y1):
        k = lambda yy: sk * (1 - (yy - y) / h)
        d.polygon([(x0 + k(y0), y0), (x1 + k(y0), y0), (x1 + k(y1), y1), (x0 + k(y1), y1)], fill=color)
    m = y + h / 2
    geo = {"a": (x + t, y, x + w - t, y + t), "d": (x + t, y + h - t, x + w - t, y + h),
           "g": (x + t, m - t / 2, x + w - t, m + t / 2),
           "f": (x, y + t, x + t, m - t / 2), "b": (x + w - t, y + t, x + w, m - t / 2),
           "e": (x, m + t / 2, x + t, y + h - t), "c": (x + w - t, m + t / 2, x + w, y + h - t)}
    for s in SEGMENTS.get(ch, ""):
        seg(*geo[s])


def lcd_png(path: Path, reading: str = "4.20", unit: str = "bar", size: int = 1024) -> Path:
    """Reflective (non-emissive) LCD: grey-green glass with dark 7-segment digits."""
    S = size * 2
    bg, ink = (150, 162, 146), (28, 34, 30)
    img = Image.new("RGB", (S, S), (40, 44, 42))
    d = ImageDraw.Draw(img)
    R = S / 2 * 0.98
    c = S / 2
    d.ellipse([c - R, c - R, c + R, c + R], fill=bg)
    digits = [ch for ch in reading if ch != "."]
    dot_after = reading.index(".") - 1 if "." in reading else None
    w, h, gap = S * 0.15, S * 0.30, S * 0.045
    total = len(digits) * w + (len(digits) - 1) * gap
    x = c - total / 2 - S * 0.04
    y = c - h * 0.62
    for i, ch in enumerate(digits):
        seven_seg(d, x, y, w, h, ch, ink)
        if dot_after == i:
            r = w * 0.11
            d.ellipse([x + w + gap / 2 - r, y + h - 2 * r, x + w + gap / 2 + r, y + h], fill=ink)
        x += w + gap
    d.text((c + total / 2 - S * 0.02, y + h + S * 0.035), unit, fill=ink, font=font(int(S * 0.085), bold=True),
           anchor="rt")
    for i in range(10):  # bar graph at 26 % (4.20 bar of 16)
        bx = c - S * 0.30 + i * S * 0.062
        fill = ink if i < 3 else (128, 140, 125)
        d.rectangle([bx, c + R * 0.62, bx + S * 0.045, c + R * 0.72], fill=fill)
    img = img.resize((size, size), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path
