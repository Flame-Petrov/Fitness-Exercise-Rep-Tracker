"""
Drawing primitives for the HUD.

Components are drawn into small RGBA bitmaps (Layer), supersampled SS× and
box-filtered down for anti-aliasing, then alpha-blended onto the video frame
with blit_rgba(). Bitmaps are returned in OpenCV channel order (B, G, R, A).
"""
import math
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

from ui import theme

SS = 3  # supersampling factor

# (role, size in screen px) — a theme FontSpec already multiplied by u
ScreenFont = Tuple[str, float]

Point = Tuple[float, float]


def _star_points(cx=12.0, cy=12.6, outer=9.5, inner=4.2) -> List[Point]:
    points = []
    for i in range(10):
        r = outer if i % 2 == 0 else inner
        a = -math.pi / 2 + i * math.pi / 5
        points.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return points


# Icons in a 24×24 box: list of (kind, data) parts.
ICONS = {
    "check": [("line", [(6, 12), (10, 16), (18, 8)])],
    "arrow_down": [("line", [(12, 6), (12, 17)]), ("line", [(7, 12), (12, 17), (17, 12)])],
    "arrow_up": [("line", [(12, 18), (12, 7)]), ("line", [(7, 12), (12, 7), (17, 12)])],
    "alert": [("line", [(12, 6), (12, 13)]), ("dot", (12, 17.5, 1.5))],
    "info": [("dot", (12, 7, 1.5)), ("line", [(12, 11), (12, 18)])],
    "chevron_down": [("line", [(6, 9), (12, 15), (18, 9)])],
    "chevron_up": [("line", [(6, 15), (12, 9), (18, 15)])],
    "play": [("fill", [(8, 6), (18, 12), (8, 18)])],
    "person": [("ring", (12, 6, 3.5)), ("rrect", (6, 11, 18, 22, 5))],
    "star": [("fill", _star_points())],
}


def _font(spec: ScreenFont):
    return theme.font(spec[0], round(spec[1] * SS))


def text_width(text: str, spec: ScreenFont, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    width = _font(spec).getlength(text) / SS
    return width + tracking * (len(text) - 1)


def cap_height(spec: ScreenFont) -> float:
    """Height of a capital letter above the baseline, for optical centring."""
    return -_font(spec).getbbox("Н", anchor="ls")[1] / SS


def font_metrics(spec: ScreenFont) -> Tuple[float, float]:
    ascent, descent = _font(spec).getmetrics()
    return ascent / SS, descent / SS


def fit_text(text: str, specs: Sequence[ScreenFont], max_width: float) -> Tuple[str, ScreenFont]:
    """Largest font from `specs` that fits; otherwise the smallest, ellipsized."""
    for spec in specs:
        if text_width(text, spec) <= max_width:
            return text, spec
    spec = specs[-1]
    trimmed = text
    while trimmed and text_width(trimmed + "…", spec) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + "…") if trimmed else "…", spec


def wrap_text(text: str, spec: ScreenFont, max_width: float) -> List[str]:
    lines: List[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and text_width(candidate, spec) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


class Layer:
    """An RGBA drawing surface addressed in screen pixels, rendered at SS×."""

    def __init__(self, width: float, height: float):
        self.width = max(1, int(round(width)))
        self.height = max(1, int(round(height)))
        self.img = Image.new("RGBA", (self.width * SS, self.height * SS), (0, 0, 0, 0))

    # -- compositing -------------------------------------------------------
    def _paint(self, color, draw_fn):
        mask = Image.new("L", self.img.size, 0)
        draw_fn(ImageDraw.Draw(mask))
        r, g, b, a = theme.rgba(color)
        if a <= 0:
            return
        if a < 255:
            mask = mask.point(lambda v, a=a: v * a // 255)
        paint = Image.new("RGBA", self.img.size, (r, g, b, 0))
        paint.putalpha(mask)
        self.img.alpha_composite(paint)

    @staticmethod
    def _s(v: float) -> float:
        return v * SS

    # -- shapes --------------------------------------------------------------
    def rounded_rect(self, x0, y0, x1, y1, radius, fill=None, outline=None, width=1.0):
        box = [self._s(x0), self._s(y0), self._s(x1) - 1, self._s(y1) - 1]
        r = self._s(min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
        if fill is not None:
            self._paint(fill, lambda d: d.rounded_rectangle(box, r, fill=255))
        if outline is not None and width > 0:
            w = self._s(width)
            inner = [box[0] + w, box[1] + w, box[2] - w, box[3] - w]

            def ring(d):
                d.rounded_rectangle(box, r, fill=255)
                if inner[2] > inner[0] and inner[3] > inner[1]:
                    d.rounded_rectangle(inner, max(0.0, r - w), fill=0)

            self._paint(outline, ring)

    def circle(self, cx, cy, radius, fill=None, outline=None, width=1.0):
        box = [self._s(cx - radius), self._s(cy - radius), self._s(cx + radius), self._s(cy + radius)]
        if fill is not None:
            self._paint(fill, lambda d: d.ellipse(box, fill=255))
        if outline is not None:
            self._paint(outline, lambda d: d.ellipse(box, outline=255, width=max(1, round(self._s(width)))))

    def polyline(self, points: Sequence[Point], color, width: float):
        pts = [(self._s(x), self._s(y)) for x, y in points]
        w = max(1, round(self._s(width)))
        r = w / 2.0

        def draw(d):
            d.line(pts, fill=255, width=w, joint="curve")
            for x, y in (pts[0], pts[-1]):  # round caps
                d.ellipse([x - r, y - r, x + r, y + r], fill=255)

        self._paint(color, draw)

    def polygon(self, points: Sequence[Point], color):
        pts = [(self._s(x), self._s(y)) for x, y in points]
        self._paint(color, lambda d: d.polygon(pts, fill=255))

    def icon(self, name: str, x: float, y: float, size: float, color, stroke: float = 2.0):
        k = size / 24.0
        for kind, data in ICONS[name]:
            if kind == "line":
                self.polyline([(x + px_ * k, y + py * k) for px_, py in data], color, stroke * k)
            elif kind == "dot":
                cx, cy, r = data
                self.circle(x + cx * k, y + cy * k, r * k, fill=color)
            elif kind == "fill":
                self.polygon([(x + px_ * k, y + py * k) for px_, py in data], color)
            elif kind == "ring":
                cx, cy, r = data
                self.circle(x + cx * k, y + cy * k, r * k, outline=color, width=stroke * k)
            elif kind == "rrect":
                x0, y0, x1, y1, r = data
                self.rounded_rect(x + x0 * k, y + y0 * k, x + x1 * k, y + y1 * k, r * k,
                                  outline=color, width=stroke * k)

    # -- text ------------------------------------------------------------------
    def text(self, x: float, baseline_y: float, text: str, spec: ScreenFont, color,
             tracking: float = 0.0, shadow=None, shadow_offset: Point = (0, 1)):
        if not text:
            return
        if shadow is not None:
            self.text(x + shadow_offset[0], baseline_y + shadow_offset[1], text, spec, shadow, tracking)
        f = _font(spec)

        def draw(d):
            if tracking:
                cursor = self._s(x)
                for ch in text:
                    d.text((cursor, self._s(baseline_y)), ch, font=f, fill=255, anchor="ls")
                    cursor += f.getlength(ch) + self._s(tracking)
            else:
                d.text((self._s(x), self._s(baseline_y)), text, font=f, fill=255, anchor="ls")

        self._paint(color, draw)

    # -- output ----------------------------------------------------------------
    def to_bitmap(self) -> "Bitmap":
        small = self.img.convert("RGBa").resize((self.width, self.height), Image.BOX).convert("RGBA")
        return Bitmap(cv2.cvtColor(np.asarray(small), cv2.COLOR_RGBA2BGRA))


class Bitmap:
    """
    A cached BGRA bitmap plus its blend terms, precomputed once in 8.8 fixed point:
    out = (dst * (256 - a) + src * a) >> 8. Blitting is then integer-only.
    """

    def __init__(self, bgra: np.ndarray):
        self.bgra = bgra
        alpha = (bgra[..., 3:4].astype(np.uint16) * 256 + 127) // 255
        self.alpha = alpha
        self.premul = bgra[..., :3].astype(np.uint16) * alpha
        self.inv_alpha = 256 - alpha
        for array in (self.bgra, self.alpha, self.premul, self.inv_alpha):
            array.setflags(write=False)  # bitmaps are cached and shared

    @property
    def shape(self):
        return self.bgra.shape


def blit_rgba(frame: np.ndarray, bitmap: Optional[Bitmap], x: float, y: float, opacity: float = 1.0):
    """Alpha-blends a bitmap onto a BGR frame at (x, y), clipped to the frame."""
    if bitmap is None or opacity <= 0.0:
        return
    h, w = bitmap.shape[:2]
    x, y = int(round(x)), int(round(y))
    fx0, fy0 = max(0, x), max(0, y)
    fx1, fy1 = min(frame.shape[1], x + w), min(frame.shape[0], y + h)
    if fx1 <= fx0 or fy1 <= fy0:
        return

    src = (slice(fy0 - y, fy1 - y), slice(fx0 - x, fx1 - x))
    roi = frame[fy0:fy1, fx0:fx1]
    if opacity >= 1.0:
        premul, inv_alpha = bitmap.premul[src], bitmap.inv_alpha[src]
    else:
        alpha = (bitmap.alpha[src] * np.uint16(round(opacity * 256))) >> 8
        premul = bitmap.bgra[src][..., :3].astype(np.uint16) * alpha
        inv_alpha = 256 - alpha

    blended = roi.astype(np.uint16)
    blended *= inv_alpha
    blended += premul
    blended >>= 8
    roi[:] = blended


def blend_rect(frame: np.ndarray, x0: int, y0: int, x1: int, y1: int, color, opacity: float = 1.0):
    """Fills an axis-aligned rect with a translucent colour (no bitmap needed)."""
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(frame.shape[1], x1), min(frame.shape[0], y1)
    if x1 <= x0 or y1 <= y0:
        return
    a = theme.rgba(color)[3] / 255.0 * opacity
    roi = frame[y0:y1, x0:x1]
    roi[:] = cv2.addWeighted(roi, 1.0 - a, np.full_like(roi, theme.bgr(color)), a, 0)
