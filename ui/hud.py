"""
Live coaching HUD (spec: rep-tracker-hud-spec.md).

app.py builds an immutable HudState every frame and keeps one mutable HudAnim
for transient effects. render_hud() draws onto the display-resolution frame and
returns the clickable HitTargets for the next frame's click/hover handling.
"""
import math
import time
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

from ui import theme
from ui.primitives import (
    Layer,
    ScreenFont,
    blend_rect,
    blit_rgba,
    cap_height,
    fit_text,
    font_metrics,
    text_width,
    wrap_text,
)
from ui.strings import STRINGS, format_xp

Rect = Tuple[int, int, int, int]
HitTargets = Dict[str, Rect]

PHASES = ("top", "descending", "bottom", "ascending")
PERF_BUDGET_MS = 4.0
PERF_WARMUP_FRAMES = 60


@dataclass(frozen=True)
class HudState:
    exercise: str                       # "squat" | "pushup"
    menu_open: bool
    hovered: Optional[str]              # hit-target id under the mouse, e.g. "selector", "menu:pushup"
    source_mode: str                    # "live" | "video"
    video_pos_sec: Optional[float]
    video_len_sec: Optional[float]
    reps: int
    phase: str                          # RepCounter.state
    person_visible: bool
    feedback_text: str
    feedback_severity: str              # "success" | "info" | "warning" | "danger"
    rep_angle: Optional[float]
    rep_min_angle: Optional[float]
    top_threshold: float
    target_angle: float
    frame_errors: Tuple[str, ...]
    hints_mode: str                     # "auto" (first seconds) | "on" | "off"
    level: int = 1                      # progression for the current exercise
    rank: str = "beginner"
    level_progress: float = 0.0         # 0..1 toward the next level
    level_xp: Optional[float] = None    # XP into the current level / XP the level spans ("40 / 100 XP")
    level_span: Optional[float] = None
    # Exercise registry (empty → the built-ins from STRINGS, as in the previews)
    exercise_label: str = ""            # selector pill text
    menu_items: Tuple[Tuple[str, str, Optional[str], str], ...] = ()   # (key, label, hotkey, kind)
    # Custom exercises drive the gauge by learned progress instead of an angle
    progress_mode: bool = False
    progress: Optional[float] = None
    best_progress: Optional[float] = None
    peak_threshold: Optional[float] = None
    chip_hint: Optional[str] = None     # e.g. "Camera: side", shown in the source chip


@dataclass
class HudAnim:
    session_started_at: float
    rep_completed_at: Optional[float] = None
    last_rep_label: Optional[str] = None
    last_rep_score: Optional[int] = None
    last_rep_xp: Optional[float] = None
    record_queue: Deque[str] = field(default_factory=deque)
    record_text: Optional[str] = None
    record_started_at: float = 0.0
    feedback_shown_text: Optional[str] = None
    feedback_shown_severity: str = "info"
    feedback_prev_text: Optional[str] = None
    feedback_prev_severity: str = "info"
    feedback_changed_at: float = 0.0
    person_lost_at: Optional[float] = None
    person_ever_seen: bool = False
    menu_was_open: bool = False
    menu_opened_at: float = 0.0
    gauge_p: Optional[float] = None
    gauge_opacity: float = 1.0
    last_frame_at: Optional[float] = None
    frames_rendered: int = 0
    render_ms: Deque[float] = field(default_factory=lambda: deque(maxlen=60))
    perf_warned_at: float = -1e9
    # XP fly: "+N XP" leaves the rep toast, lands on the level bar, which pops and fills
    xp_fly_at: Optional[float] = None
    xp_from: Optional[Tuple[int, float]] = None      # (level, progress) the bar fills from
    level_shown: Optional[Tuple[int, float]] = None  # what the bar showed last frame
    toast_anchor: Optional[Tuple[float, float]] = None
    bar_target: Optional[Tuple[float, float]] = None

    def on_rep_completed(self, label: str, score: int, now: float, xp: Optional[float] = None):
        self.rep_completed_at = now
        self.last_rep_label = label
        self.last_rep_score = score
        self.last_rep_xp = xp
        if xp:
            self.xp_fly_at = now
            self.xp_from = self.level_shown

    def on_records(self, texts, now: float):
        """Queues "NEW RECORD!" toasts; several records broken at once play one after another."""
        self.record_queue.extend(texts)
        if self.record_text is None and self.record_queue:
            self.record_text = self.record_queue.popleft()
            self.record_started_at = now

    def reset_exercise(self):
        """Exercise switch: clear the toast, banner debounce and gauge smoothing."""
        self.rep_completed_at = None
        self.last_rep_label = None
        self.last_rep_score = None
        self.last_rep_xp = None
        self.xp_fly_at = None
        self.xp_from = None
        self.level_shown = None
        self.feedback_shown_text = None
        self.feedback_prev_text = None
        self.gauge_p = None


# =====================================================================  helpers
def _fs(spec: theme.FontSpec, u: float, scale: float = 1.0) -> ScreenFont:
    return spec[0], spec[1] * u * scale


def _approach(value: float, target: float, max_step: float) -> float:
    if value < target:
        return min(target, value + max_step)
    return max(target, value - max_step)


def feedback_icon(text: str, severity: str) -> str:
    words = text.lower().split()
    if "deeper" in words or "lower" in words:        # "Go deeper", "Go lower"
        return "arrow_down"
    if "up" in words or "arms" in words:             # "Stand up tall", "Lock out your arms"
        return "arrow_up"
    return {"danger": "alert", "info": "info", "success": "check"}.get(severity, "alert")


def next_hints_mode(mode: str, anim: HudAnim, now: float) -> str:
    """Key H: flip the hints between permanently shown and hidden."""
    if mode == "auto":
        still_auto_visible = now - anim.session_started_at < theme.HINTS_VISIBLE_FOR
        return "off" if still_auto_visible else "on"
    return "off" if mode == "on" else "on"


def _format_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _keycap(layer: Layer, x: float, cy: float, label: str, u: float, text_color, fill=None) -> float:
    """Draws a key cap with its left edge at x; returns its width."""
    spec = _fs(theme.T_KEY, u)
    size = 22 * u
    width = max(size, text_width(label, spec) + 10 * u)
    y0 = cy - size / 2
    layer.rounded_rect(x, y0, x + width, y0 + size, theme.R_KEY * u, fill=fill,
                       outline=theme.with_alpha(theme.TEXT_MUTED, 0.5), width=theme.BORDER_W * u)
    tx = x + (width - text_width(label, spec)) / 2
    layer.text(tx, cy + cap_height(spec) / 2, label, spec, text_color)
    return width


def _keycap_width(label: str, u: float) -> float:
    return max(22 * u, text_width(label, _fs(theme.T_KEY, u)) + 10 * u)


# =====================================================================  cached bitmaps
@lru_cache(maxsize=512)
def text_bitmap(text: str, spec: ScreenFont, color, tracking: float = 0.0, shadow=None):
    """Returns (bitmap, baseline offset from the bitmap top)."""
    ascent, descent = font_metrics(spec)
    pad = 2.0
    extra = 1.0 if shadow is not None else 0.0
    layer = Layer(text_width(text, spec, tracking) + 2 * pad + extra, ascent + descent + 2 * pad + extra)
    layer.text(pad, pad + ascent, text, spec, color, tracking, shadow=shadow)
    return layer.to_bitmap(), pad + ascent


@lru_cache(maxsize=512)
def _bar_bitmap(width: int, height: int, radius: float, color):
    layer = Layer(width, height)
    layer.rounded_rect(0, 0, width, height, radius, fill=color)
    return layer.to_bitmap()


@lru_cache(maxsize=8)
def _dot_bitmap(radius: float, color):
    layer = Layer(radius * 2 + 2, radius * 2 + 2)
    layer.circle(radius + 1, radius + 1, radius, fill=color)
    return layer.to_bitmap()


@lru_cache(maxsize=32)
def _selector_bitmap(label: str, hovered: bool, is_open: bool, u: float):
    spec = _fs(theme.T_LABEL, u)
    h = 48 * u
    pad = 16 * u
    label_w = text_width(label, spec)
    w = max(160 * u, pad + 10 * u + 10 * u + label_w + 12 * u + 12 * u + pad)
    layer = Layer(w, h)
    w, h = layer.width, layer.height
    cy = h / 2

    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE_STRONG if (hovered or is_open) else theme.SURFACE)
    if is_open:
        layer.rounded_rect(0, 0, w, h, h / 2, outline=theme.with_alpha(theme.ACCENT, 0.6), width=1.5 * u)
    else:
        layer.rounded_rect(0, 0, w, h, h / 2, outline=theme.STROKE, width=theme.BORDER_W * u)

    layer.circle(pad + 5 * u, cy, 5 * u, fill=theme.ACCENT)
    label_x = pad + 20 * u
    layer.text(label_x, cy + cap_height(spec) / 2, label, spec, theme.TEXT)

    cx0 = label_x + label_w + 12 * u
    half = 3.5 * u
    if is_open:
        points = [(cx0, cy + half), (cx0 + 6 * u, cy - half), (cx0 + 12 * u, cy + half)]
    else:
        points = [(cx0, cy - half), (cx0 + 6 * u, cy + half), (cx0 + 12 * u, cy - half)]
    chevron_color = theme.TEXT if (hovered or is_open) else theme.TEXT_MUTED
    layer.polyline(points, chevron_color, 2 * u)
    return layer.to_bitmap()


MAX_MENU_CUSTOM = 7   # custom rows shown in the menu (hotkeys 3–9)


def _default_menu_items():
    return tuple((key, label, STRINGS["exercise_keys"].get(key), "builtin")
                 for key, label in STRINGS["exercise"].items())


def _menu_layout(items, u: float):
    """Rows of the open menu: ("item", (key, label, hotkey), y) plus the separator and "MINE" caption."""
    pad, item_h = 6 * u, 48 * u
    rows, y, custom_shown = [], pad, 0
    for key, label, hotkey, kind in items:
        if kind == "custom":
            if custom_shown == MAX_MENU_CUSTOM:
                continue
            if custom_shown == 0:
                rows.append(("separator", None, y))
                y += 9 * u
                rows.append(("caption", None, y))
                y += 24 * u
            custom_shown += 1
        rows.append(("item", (key, label, hotkey), y))
        y += item_h
    return rows, y + pad


def menu_keys(items) -> List[str]:
    """Exercise keys in the order the open menu shows them (for arrow-key navigation)."""
    rows, _ = _menu_layout(items or _default_menu_items(), 1.0)
    return [data[0] for kind, data, _y in rows if kind == "item"]


@lru_cache(maxsize=32)
def _menu_bitmap(active: str, hovered_key: Optional[str], width: int, u: float, items):
    rows, height = _menu_layout(items, u)
    pad = 6 * u
    item_h = 48 * u
    layer = Layer(width, height)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, theme.R_MENU * u, fill=theme.SURFACE_RAISED,
                       outline=theme.STROKE_STRONG, width=theme.BORDER_W * u)

    spec = _fs(theme.T_MENU, u)
    caption_spec = _fs(theme.T_CAPTION_SMALL, u)
    for kind, data, y0 in rows:
        if kind == "separator":
            layer.rounded_rect(pad + 12 * u, y0 + 4 * u, w - pad - 12 * u, y0 + 4 * u + max(1.0, u), 0,
                               fill=theme.STROKE_STRONG)
            continue
        if kind == "caption":
            layer.text(pad + 12 * u, y0 + 12 * u + cap_height(caption_spec) / 2, STRINGS["menu_custom"],
                       caption_spec, theme.TEXT_MUTED, tracking=1 * u)
            continue
        key, label, digit = data
        cy = y0 + item_h / 2
        is_active = key == active
        if is_active:
            layer.rounded_rect(pad, y0, w - pad, y0 + item_h, theme.R_ITEM * u,
                               fill=theme.with_alpha(theme.ACCENT, 0.12))
        if key == hovered_key:
            layer.rounded_rect(pad, y0, w - pad, y0 + item_h, theme.R_ITEM * u, fill=theme.HOVER_TINT)

        lead_x = pad + 12 * u
        if is_active:
            # the 24-box check glyph spans x 6..18, so this puts it at the slot's left edge
            layer.icon("check", lead_x - 6 * u, cy - 12 * u, 24 * u, theme.ACCENT, stroke=2.0)
        if digit:
            cap_x = w - pad - 12 * u - _keycap_width(digit, u)
            _keycap(layer, cap_x, cy, digit, u, theme.TEXT_MUTED)
            label_max = cap_x - (lead_x + 20 * u) - 8 * u
        else:
            label_max = w - pad - 12 * u - (lead_x + 20 * u)
        label, label_spec = fit_text(label, [spec], label_max)
        layer.text(lead_x + 20 * u, cy + cap_height(label_spec) / 2, label, label_spec,
                   theme.ACCENT if is_active else theme.TEXT)
    return layer.to_bitmap()


@lru_cache(maxsize=64)
def _chip_bitmap(mode: str, time_text: str, u: float):
    """Returns (bitmap, live-dot centre x). The live dot is blitted separately so it can pulse."""
    spec = _fs(theme.T_CAPTION, u)
    h = 32 * u
    pad = 12 * u
    if mode == "hint":
        label = time_text
        tracking = 0.0
        content_w = text_width(label, spec)
    elif mode == "live":
        label = STRINGS["live"]
        tracking = 1 * u
        content_w = 8 * u + 8 * u + text_width(label, spec, tracking)
    else:
        label = STRINGS["video"]
        tracking = 0.0
        content_w = 8 * u + 8 * u + text_width(label, spec)
        if time_text:
            content_w += 10 * u + text_width(time_text, spec)

    layer = Layer(content_w + 2 * pad, h)
    w, h = layer.width, layer.height
    cy = h / 2
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE, outline=theme.STROKE, width=theme.BORDER_W * u)

    baseline = cy + cap_height(spec) / 2
    x = pad
    if mode == "hint":
        layer.text(x, baseline, label, spec, theme.TEXT)
        return layer.to_bitmap(), 0.0
    if mode == "video":
        layer.polygon([(x, cy - 5 * u), (x + 8 * u, cy), (x, cy + 5 * u)], theme.TEXT_MUTED)
    dot_cx = x + 4 * u
    x += 8 * u + 8 * u
    layer.text(x, baseline, label, spec, theme.TEXT, tracking)
    if mode == "video" and time_text:
        x += text_width(label, spec) + 10 * u
        layer.text(x, baseline, time_text, spec, theme.TEXT_MUTED)
    return layer.to_bitmap(), dot_cx


@lru_cache(maxsize=4)
def _hints_bitmap(u: float):
    spec = _fs(theme.T_CAPTION, u)
    gap_inner, gap_outer = 6 * u, 14 * u
    hints = STRINGS["hints"]
    total = 0.0
    for i, (key, label) in enumerate(hints):
        total += _keycap_width(key, u) + gap_inner + text_width(label, spec)
        if i < len(hints) - 1:
            total += gap_outer

    layer = Layer(total + 2, 24 * u + 2)
    cy = 1 + 12 * u
    label_color = theme.with_alpha(theme.TEXT, 0.85)
    x = 1.0
    for key, label in hints:
        x += _keycap(layer, x, cy, key, u, theme.TEXT, fill=theme.SURFACE) + gap_inner
        layer.text(x, cy + cap_height(spec) / 2, label, spec, label_color, shadow=theme.TEXT_SHADOW)
        x += text_width(label, spec) + gap_outer
    return layer.to_bitmap()


# Rep card layout in design px (top → bottom)
_CARD_PAD_TOP, _CARD_PAD_SIDE, _CARD_PAD_BOTTOM = 20, 20, 16
_CARD_CAPTION_H, _CARD_NUMBER_TOP_GAP, _CARD_NUMBER_H = 18, 4, 92
_CARD_STEPPER_GAP, _CARD_STEPPER_H, _CARD_PHASE_GAP, _CARD_PHASE_H = 10, 6, 8, 22
_CARD_NUMBER_TOP = _CARD_PAD_TOP + _CARD_CAPTION_H + _CARD_NUMBER_TOP_GAP
_CARD_STEPPER_TOP = _CARD_NUMBER_TOP + _CARD_NUMBER_H + _CARD_STEPPER_GAP
_CARD_PHASE_TOP = _CARD_STEPPER_TOP + _CARD_STEPPER_H + _CARD_PHASE_GAP
_CARD_HEIGHT = _CARD_PHASE_TOP + _CARD_PHASE_H + _CARD_PAD_BOTTOM


@lru_cache(maxsize=64)
def _rep_card_bitmap(phase: str, visible: bool, width: int, u: float):
    layer = Layer(width, _CARD_HEIGHT * u)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, theme.R_CARD * u, fill=theme.SURFACE,
                       outline=theme.STROKE, width=theme.BORDER_W * u)

    x = _CARD_PAD_SIDE * u
    caption = _fs(theme.T_CAPTION, u)
    layer.text(x, (_CARD_PAD_TOP + _CARD_CAPTION_H / 2) * u + cap_height(caption) / 2,
               STRINGS["reps_caption"], caption, theme.TEXT_MUTED, tracking=1 * u)

    current = PHASES.index(phase) if (visible and phase in PHASES) else -1
    seg_y = _CARD_STEPPER_TOP * u
    for i in range(len(PHASES)):
        if i == current:
            color = theme.ACCENT
        elif i < current:
            color = theme.with_alpha(theme.TEXT, 0.5)
        else:
            color = theme.TRACK_DIM
        sx = x + i * 34 * u
        layer.rounded_rect(sx, seg_y, sx + 30 * u, seg_y + 6 * u, 3 * u, fill=color)

    body = _fs(theme.T_BODY_STRONG, u)
    phase_text = STRINGS["phase"].get(phase, "—") if visible else "—"
    layer.text(x, (_CARD_PHASE_TOP + _CARD_PHASE_H / 2) * u + cap_height(body) / 2, phase_text, body, theme.TEXT)
    return layer.to_bitmap()


_GAUGE_W, _GAUGE_H, _TRACK_W, _TRACK_H, _TRACK_TOP = 72, 300, 12, 200, 40
_GAUGE_RANGE = 1.15


@lru_cache(maxsize=8)
def _gauge_card_bitmap(u: float, caption_text: str):
    layer = Layer(_GAUGE_W * u, _GAUGE_H * u)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, theme.R_CARD * u, fill=theme.SURFACE,
                       outline=theme.STROKE, width=theme.BORDER_W * u)

    # Long gauge captions (e.g. "ДЪЛБОЧИНА", ~70 px at 11 px) only fit the 72 px card untracked and slightly smaller
    caption, spec = fit_text(caption_text,
                             [_fs(theme.T_CAPTION_SMALL, u, s) for s in (1.0, 0.9, 0.8)],
                             w - 6 * u)
    layer.text((w - text_width(caption, spec)) / 2, 14 * u + cap_height(spec), caption, spec, theme.TEXT_MUTED)

    tx = (w - _TRACK_W * u) / 2
    layer.rounded_rect(tx, _TRACK_TOP * u, tx + _TRACK_W * u, (_TRACK_TOP + _TRACK_H) * u,
                       _TRACK_W * u / 2, fill=theme.TRACK)
    return layer.to_bitmap()


@lru_cache(maxsize=64)
def _banner_bitmap(text: str, severity: str, max_width: int, u: float):
    h = 64 * u
    pad_l, pad_r, disc, gap = 20 * u, 24 * u, 32 * u, 14 * u
    fitted, spec = fit_text(text, [_fs(theme.T_TITLE, u), _fs(theme.T_TITLE_SMALL, u)],
                            max(10.0, max_width - (pad_l + disc + gap + pad_r)))
    layer = Layer(min(max_width, pad_l + disc + gap + text_width(fitted, spec) + pad_r), h)
    w, h = layer.width, layer.height
    cy = h / 2
    color = theme.SEVERITY_COLORS.get(severity, theme.INFO)

    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE_STRONG)
    layer.rounded_rect(0, 0, w, h, h / 2, outline=theme.with_alpha(color, 0.55), width=1.5 * u)
    layer.circle(pad_l + disc / 2, cy, disc / 2, fill=color)
    layer.icon(feedback_icon(text, severity), pad_l + 5 * u, cy - 11 * u, 22 * u, theme.INK, stroke=2.6)
    layer.text(pad_l + disc + gap, cy + cap_height(spec) / 2, fitted, spec, theme.TEXT)
    return layer.to_bitmap()


@lru_cache(maxsize=16)
def _toast_bitmap(text: str, label_key: str, u: float):
    spec = _fs(theme.T_BODY_STRONG, u)
    h, pad = 40 * u, 14 * u
    color = theme.REP_LABEL_COLORS.get(label_key, theme.INFO)
    layer = Layer(pad + 8 * u + 8 * u + text_width(text, spec) + pad, h)
    w, h = layer.width, layer.height
    cy = h / 2
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE_STRONG)
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.with_alpha(color, 0.18),
                       outline=theme.with_alpha(color, 0.6), width=theme.BORDER_W * u)
    layer.circle(pad + 4 * u, cy, 4 * u, fill=color)
    layer.text(pad + 16 * u, cy + cap_height(spec) / 2, text, spec, theme.TEXT)
    return layer.to_bitmap()


# Level panel under the selector, same card style as the exercise menu (design px)
_PANEL_H, _PANEL_PAD, _PANEL_ROW_CY, _PANEL_BAR_Y, _PANEL_BAR_H = 66, 14, 23, 44, 8


@lru_cache(maxsize=16)
def _level_panel_bitmap(level_text: str, rank_text: str, count_text: str, width: int, u: float):
    """Card + "LEVEL 3" + rank pill + "40 / 100 XP" + empty XP track; the fill is blitted per frame."""
    layer = Layer(width, _PANEL_H * u)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, theme.R_MENU * u, fill=theme.SURFACE_RAISED,
                       outline=theme.STROKE_STRONG, width=theme.BORDER_W * u)
    pad, cy = _PANEL_PAD * u, _PANEL_ROW_CY * u
    spec = _fs(theme.T_BODY_STRONG, u)
    tracking = 0.5 * u
    layer.text(pad, cy + cap_height(spec) / 2, level_text, spec, theme.TEXT, tracking)

    pill_spec = _fs(theme.T_CAPTION_SMALL, u)
    x0 = pad + text_width(level_text, spec, tracking) + 8 * u
    x1 = x0 + text_width(rank_text, pill_spec, tracking) + 14 * u
    layer.rounded_rect(x0, cy - 10 * u, x1, cy + 10 * u, 10 * u, fill=theme.with_alpha(theme.ACCENT, 0.14))
    layer.text(x0 + 7 * u, cy + cap_height(pill_spec) / 2, rank_text, pill_spec, theme.ACCENT, tracking)

    if count_text:
        count_spec = _fs(theme.T_CAPTION, u)
        layer.text(w - pad - text_width(count_text, count_spec), cy + cap_height(count_spec) / 2, count_text,
                   count_spec, theme.TEXT_MUTED)

    bar_y, bar_h = _PANEL_BAR_Y * u, _PANEL_BAR_H * u
    layer.rounded_rect(pad, bar_y, w - pad, bar_y + bar_h, bar_h / 2, fill=theme.TRACK_DIM)
    return layer.to_bitmap()


@lru_cache(maxsize=8)
def _level_panel_glow_bitmap(width: int, u: float):
    """Accent rim + tint flashed over the panel when XP lands."""
    layer = Layer(width, _PANEL_H * u)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, theme.R_MENU * u, fill=theme.with_alpha(theme.ACCENT, 0.08),
                       outline=theme.with_alpha(theme.ACCENT, 0.9), width=2 * u)
    return layer.to_bitmap()


@lru_cache(maxsize=64)
def _label_bitmap(text: str, spec: ScreenFont, color):
    return text_bitmap(text, spec, color)


@lru_cache(maxsize=64)
def _xp_chip_bitmap(text: str, u: float):
    """The flying "+N XP" pill."""
    spec = _fs(theme.T_BODY_STRONG, u)
    h, pad = 32 * u, 12 * u
    layer = Layer(pad + text_width(text, spec) + pad, h)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE_STRONG)
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.with_alpha(theme.ACCENT, 0.22),
                       outline=theme.with_alpha(theme.ACCENT, 0.85), width=1.5 * u)
    layer.text(pad, h / 2 + cap_height(spec) / 2, text, spec, theme.ACCENT)
    return layer.to_bitmap()


@lru_cache(maxsize=32)
def _ring_bitmap(radius: int, stroke: float):
    size = 2 * radius + 4
    layer = Layer(size, size)
    layer.circle(size / 2, size / 2, radius, outline=theme.ACCENT, width=stroke)
    return layer.to_bitmap()


def _xp_since_landing(anim: HudAnim, now: float) -> Optional[float]:
    """Seconds since the flying XP reached the bar (negative while in flight); None without a fly."""
    if anim.xp_fly_at is None:
        return None
    return now - anim.xp_fly_at - (theme.XP_FLY_DELAY + theme.XP_FLY_DUR)


def _shown_level(state: HudState, anim: HudAnim, now: float) -> Tuple[int, float]:
    """The bar keeps its old value until the XP lands, then fills (through a level-up if one happened)."""
    since = _xp_since_landing(anim, now)
    if since is None or anim.xp_from is None:
        return state.level, state.level_progress
    from_level, from_p = anim.xp_from
    if since < 0:
        return from_level, from_p
    k = theme.ease_out_cubic(since / theme.XP_FILL_DUR)
    if k >= 1.0:
        return state.level, state.level_progress
    if state.level > from_level:   # fill to the end, then the new level fills from 0
        if k < 0.5:
            return from_level, from_p + (1.0 - from_p) * k * 2
        return state.level, state.level_progress * (k - 0.5) * 2
    return state.level, from_p + (state.level_progress - from_p) * k


@lru_cache(maxsize=16)
def _record_toast_bitmap(text: str, u: float):
    title_spec, body_spec = _fs(theme.T_LABEL, u), _fs(theme.T_BODY_STRONG, u)
    h, pad, icon, gap = 44 * u, 16 * u, 20 * u, 10 * u
    title = STRINGS["new_record"]
    separator = "  ·  "
    title_w, sep_w = text_width(title, title_spec), text_width(separator, body_spec)
    layer = Layer(pad + icon + gap + title_w + sep_w + text_width(text, body_spec) + pad, h)
    w, h = layer.width, layer.height
    cy = h / 2
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.SURFACE_STRONG)
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.with_alpha(theme.WARNING, 0.14),
                       outline=theme.with_alpha(theme.WARNING, 0.6), width=theme.BORDER_W * u)
    layer.icon("star", pad, cy - icon / 2, icon, theme.WARNING)
    x = pad + icon + gap
    layer.text(x, cy + cap_height(title_spec) / 2, title, title_spec, theme.WARNING)
    x += title_w
    layer.text(x, cy + cap_height(body_spec) / 2, separator + text, body_spec, theme.TEXT)
    return layer.to_bitmap()


@lru_cache(maxsize=4)
def _empty_card_bitmap(title: str, body: str, u: float):
    w, pad = 440 * u, 28 * u
    title_spec, body_spec = _fs(theme.T_TITLE, u), _fs(theme.T_BODY, u)
    title_line, body_line, icon = 34 * u, 22 * u, 48 * u
    body_lines = wrap_text(body, body_spec, w - 2 * pad)
    h = pad + icon + 14 * u + title_line + 6 * u + body_line * len(body_lines) + pad

    layer = Layer(w, h)
    w = layer.width
    layer.rounded_rect(0, 0, w, layer.height, theme.R_CARD * u, fill=theme.SURFACE_STRONG,
                       outline=theme.STROKE, width=theme.BORDER_W * u)
    layer.icon("person", (w - icon) / 2, pad, icon, theme.TEXT_MUTED, stroke=2.0)

    y = pad + icon + 14 * u
    layer.text((w - text_width(title, title_spec)) / 2, y + title_line / 2 + cap_height(title_spec) / 2,
               title, title_spec, theme.TEXT)
    y += title_line + 6 * u
    for line in body_lines:
        layer.text((w - text_width(line, body_spec)) / 2, y + body_line / 2 + cap_height(body_spec) / 2,
                   line, body_spec, theme.TEXT_MUTED)
        y += body_line
    return layer.to_bitmap()


@lru_cache(maxsize=256)
def angle_tag_bitmap(text: str, u: float):
    spec = _fs(theme.T_CAPTION, u)
    h, pad = 24 * u, 8 * u
    layer = Layer(text_width(text, spec) + 2 * pad, h)
    w, h = layer.width, layer.height
    layer.rounded_rect(0, 0, w, h, h / 2, fill=theme.with_alpha(theme.SURFACE, 0.8),
                       outline=theme.STROKE, width=theme.BORDER_W * u)
    layer.text(pad, h / 2 + cap_height(spec) / 2, text, spec, theme.TEXT)
    return layer.to_bitmap()


# =====================================================================  state updates
def _update_person(anim: HudAnim, state: HudState, now: float):
    if state.person_visible:
        anim.person_lost_at = None
        anim.person_ever_seen = True
    elif anim.person_lost_at is None:
        anim.person_lost_at = now


def _no_person_progress(anim: HudAnim, state: HudState, now: float) -> Optional[float]:
    """Seconds-normalized fade progress of state H, or None when it is not active."""
    if state.person_visible:
        return None
    if not anim.person_ever_seen:
        active_since = anim.session_started_at
    else:
        active_since = (anim.person_lost_at or now) + theme.NO_PERSON_DELAY
    if now < active_since:
        return None
    return theme.clamp01((now - active_since) / theme.DUR_BASE)


def _update_feedback(anim: HudAnim, state: HudState, now: float):
    text, severity = state.feedback_text, state.feedback_severity
    if anim.feedback_shown_text is None:
        anim.feedback_shown_text, anim.feedback_shown_severity = text, severity
        anim.feedback_prev_text = None
        anim.feedback_changed_at = now
        return
    if text == anim.feedback_shown_text:
        return
    shown_long_enough = now - anim.feedback_changed_at >= theme.FEEDBACK_MIN_SHOW
    more_severe = theme.SEVERITY_RANK.get(severity, 1) > theme.SEVERITY_RANK.get(anim.feedback_shown_severity, 1)
    if shown_long_enough or more_severe:
        anim.feedback_prev_text = anim.feedback_shown_text
        anim.feedback_prev_severity = anim.feedback_shown_severity
        anim.feedback_shown_text, anim.feedback_shown_severity = text, severity
        anim.feedback_changed_at = now


# =====================================================================  components
def _draw_gauge(display, state: HudState, anim: HudAnim, dt: float, u: float, M: int):
    H, W = display.shape[:2]
    span = max(1e-6, state.top_threshold - state.target_angle)

    def progress(angle):
        return min(_GAUGE_RANGE, max(0.0, (state.top_threshold - angle) / span))

    def clamp_range(value):
        return min(_GAUGE_RANGE, max(0.0, value))

    if state.progress_mode:
        p = clamp_range(state.progress) if state.progress is not None else 0.0
        best = clamp_range(state.best_progress) if state.best_progress is not None else None
        readout = f"{round(state.progress * 100)} %" if state.progress is not None else "—"
        caption = STRINGS["gauge_custom"]
    else:
        p = progress(state.rep_angle) if state.rep_angle is not None else 0.0
        best = progress(state.rep_min_angle) if state.rep_min_angle is not None else None
        readout = f"{round(state.rep_angle)}°" if state.rep_angle is not None else "—"
        caption = STRINGS["depth_caption"]
    anim.gauge_p = p if anim.gauge_p is None else anim.gauge_p + 0.35 * (p - anim.gauge_p)
    p = anim.gauge_p

    idle = state.phase == "top" and p < 0.1
    anim.gauge_opacity = _approach(anim.gauge_opacity, 0.6 if idle else 1.0, 0.4 * dt / theme.DUR_BASE)
    opacity = anim.gauge_opacity

    card = _gauge_card_bitmap(u, caption)
    gh, gw = card.shape[:2]
    gx, gy = W - M - gw, (H - gh) // 2
    blit_rgba(display, card, gx, gy, opacity)

    track_w, track_h = theme.px(_TRACK_W, u), theme.px(_TRACK_H, u)
    tx = gx + (gw - track_w) / 2
    ty = gy + theme.px(_TRACK_TOP, u)
    bottom = ty + track_h

    fill_h = int(round(p / _GAUGE_RANGE * track_h))
    if fill_h >= 1:
        color = theme.ACCENT if p >= 1.0 else (theme.WARNING if p >= 0.6 else theme.TEXT_MUTED)
        blit_rgba(display, _bar_bitmap(track_w, fill_h, track_w / 2, color), tx, bottom - fill_h, opacity)

    line_h = theme.px(2, u)
    if best is not None:
        best_y = bottom - best / _GAUGE_RANGE * track_h
        tick = _bar_bitmap(theme.px(20, u), line_h, line_h / 2, theme.with_alpha(theme.TEXT, 0.5))
        blit_rgba(display, tick, tx + (track_w - tick.shape[1]) / 2, best_y - line_h / 2, opacity)

    if state.progress_mode and state.peak_threshold is not None:
        # how far a rep must go to count
        threshold_y = bottom - clamp_range(state.peak_threshold) / _GAUGE_RANGE * track_h
        tick = _bar_bitmap(theme.px(16, u), line_h, line_h / 2, theme.ACCENT)
        blit_rgba(display, tick, tx + (track_w - tick.shape[1]) / 2, threshold_y - line_h / 2, opacity)

    target_y = bottom - 1.0 / _GAUGE_RANGE * track_h
    marker = _bar_bitmap(theme.px(28, u), line_h, line_h / 2, theme.TEXT)
    blit_rgba(display, marker, tx + (track_w - marker.shape[1]) / 2, target_y - line_h / 2, opacity)

    bitmap, baseline = text_bitmap(readout, _fs(theme.T_MENU, u), theme.TEXT)
    blit_rgba(display, bitmap, gx + (gw - bitmap.shape[1]) / 2, gy + gh - 21 * u - baseline, opacity)


def _draw_rep_card(display, state: HudState, anim: HudAnim, now: float, u: float, M: int) -> Rect:
    H = display.shape[0]
    number = str(state.reps)
    base_spec = _fs(theme.T_DISPLAY, u)

    scale, color = 1.0, theme.TEXT
    if anim.rep_completed_at is not None:
        elapsed = now - anim.rep_completed_at
        if elapsed < theme.DUR_PULSE:
            scale = theme.pulse_scale(elapsed / theme.DUR_PULSE)
        if elapsed < theme.REP_TINT_DUR:
            start = theme.REP_LABEL_COLORS.get(anim.last_rep_label, theme.SUCCESS)
            step = round(theme.ease_out_cubic(elapsed / theme.REP_TINT_DUR) * 12) / 12  # cache-friendly
            color = theme.mix(start, theme.TEXT, step)

    width = int(round(max(200 * u, 2 * _CARD_PAD_SIDE * u + text_width(number, base_spec))))
    card = _rep_card_bitmap(state.phase, state.person_visible, width, u)
    ch, cw = card.shape[:2]
    x, y = M, H - M - ch
    blit_rgba(display, card, x, y)

    num_spec = (base_spec[0], round(base_spec[1] * scale))
    bitmap, baseline = text_bitmap(number, num_spec, color)
    baseline_y = y + (_CARD_NUMBER_TOP + _CARD_NUMBER_H / 2) * u + cap_height(base_spec) / 2
    blit_rgba(display, bitmap, x + _CARD_PAD_SIDE * u - 2, baseline_y - baseline)
    return x, y, x + cw, y + ch


def _draw_toast(display, anim: HudAnim, now: float, u: float, M: int, card_rect: Rect):
    if anim.rep_completed_at is None or anim.last_rep_label is None:
        return
    t = now - anim.rep_completed_at
    if t >= theme.DUR_BASE + theme.TOAST_HOLD + theme.TOAST_OUT:
        return
    if t < theme.DUR_BASE:
        k = theme.ease_out_cubic(t / theme.DUR_BASE)
        opacity, rise = k, 12 * u * (1 - k)
    elif t < theme.DUR_BASE + theme.TOAST_HOLD:
        opacity, rise = 1.0, 0.0
    else:
        opacity, rise = 1.0 - theme.ease_in_quad((t - theme.DUR_BASE - theme.TOAST_HOLD) / theme.TOAST_OUT), 0.0

    label = STRINGS["rep_label"].get(anim.last_rep_label, anim.last_rep_label)
    text = f"{label} · {anim.last_rep_score} {STRINGS['points']}"
    bitmap = _toast_bitmap(text, anim.last_rep_label, u)
    y = card_rect[1] - theme.px(12, u) - bitmap.shape[0]
    blit_rgba(display, bitmap, M, y + rise, opacity)
    anim.toast_anchor = (M + bitmap.shape[1] + theme.px(8, u), y + bitmap.shape[0] / 2)


def _draw_banner(display, anim: HudAnim, now: float, u: float, M: int, card_rect: Rect):
    H, W = display.shape[:2]
    zone_left = card_rect[2] + theme.px(16, u)
    zone_w = (W - M) - zone_left
    if zone_w < 80 * u or anim.feedback_shown_text is None:
        return

    def draw(text, severity, opacity):
        bitmap = _banner_bitmap(text, severity, int(zone_w), u)
        bh, bw = bitmap.shape[:2]
        blit_rgba(display, bitmap, zone_left + (zone_w - bw) / 2, H - M - bh, opacity)

    t = theme.clamp01((now - anim.feedback_changed_at) / theme.DUR_FAST)
    if t < 1.0 and anim.feedback_prev_text:
        draw(anim.feedback_prev_text, anim.feedback_prev_severity, 1.0 - t)
        draw(anim.feedback_shown_text, anim.feedback_shown_severity, t)
    else:
        draw(anim.feedback_shown_text, anim.feedback_shown_severity, 1.0)


def _draw_empty_state(display, state: HudState, u: float, fade: float):
    H, W = display.shape[:2]
    key = "no_person_live" if state.source_mode == "live" else "no_person_video"
    title, body = STRINGS[key]
    bitmap = _empty_card_bitmap(title, body, u)
    bh, bw = bitmap.shape[:2]
    blit_rgba(display, bitmap, (W - bw) / 2, (H - bh) / 2, fade)


def _draw_source_chip(display, state: HudState, now: float, u: float, M: int) -> Rect:
    H, W = display.shape[:2]
    time_text = ""
    if state.source_mode == "video" and state.video_pos_sec is not None:
        time_text = _format_time(state.video_pos_sec)
        if state.video_len_sec:
            time_text += f" / {_format_time(state.video_len_sec)}"

    if state.chip_hint:
        bitmap, _ = _chip_bitmap("hint", state.chip_hint, u)
        bh, bw = bitmap.shape[:2]
        x, y = W - M - bw, M
        blit_rgba(display, bitmap, x, y)
        return x, y, x + bw, y + bh

    bitmap, dot_cx = _chip_bitmap(state.source_mode, time_text, u)
    bh, bw = bitmap.shape[:2]
    x, y = W - M - bw, M
    blit_rgba(display, bitmap, x, y)

    if state.source_mode == "live":
        dot = _dot_bitmap(4 * u, theme.DANGER)
        phase = 2 * math.pi * now / theme.LIVE_DOT_PERIOD
        opacity = 0.675 + 0.325 * math.cos(phase)
        blit_rgba(display, dot, x + dot_cx - dot.shape[1] / 2, y + bh / 2 - dot.shape[0] / 2, opacity)
    elif state.video_pos_sec is not None and state.video_len_sec:
        line_h = theme.px(3, u)
        blend_rect(display, 0, H - line_h, W, H, theme.TRACK_DIM)
        fill_w = int(W * theme.clamp01(state.video_pos_sec / state.video_len_sec))
        blend_rect(display, 0, H - line_h, fill_w, H, theme.ACCENT)
    return x, y, x + bw, y + bh


def _draw_hints(display, state: HudState, anim: HudAnim, now: float, u: float, M: int, chip_rect: Rect):
    W = display.shape[1]
    if state.menu_open or state.hints_mode == "on":
        opacity = 1.0
    elif state.hints_mode == "off":
        opacity = 0.0
    else:
        elapsed = now - anim.session_started_at
        opacity = 1.0 - theme.clamp01((elapsed - theme.HINTS_VISIBLE_FOR) / theme.HINTS_FADE)
    if opacity <= 0.0:
        return
    bitmap = _hints_bitmap(u)
    blit_rgba(display, bitmap, W - M - bitmap.shape[1], chip_rect[3] + theme.px(8, u), opacity)


def _draw_level_panel(display, state: HudState, anim: HudAnim, now: float, u: float, y: float, M: int,
                      width: int):
    level, progress = _shown_level(state, anim, now)
    anim.level_shown = (level, progress)
    rank = STRINGS["rank"].get(state.rank, state.rank).upper()
    since = _xp_since_landing(anim, now)
    count_text = ""
    if state.level_xp is not None and state.level_span:
        count_text = STRINGS["launcher_xp"].format(done=int(state.level_xp), total=int(state.level_span))
    # at rest the XP count is part of the cached panel; while XP lands it is faded separately
    baked = count_text if since is None else ""
    blit_rgba(display, _level_panel_bitmap(STRINGS["level_panel"].format(level=level), rank, baked, width, u),
              M, y)

    glow = 0.0
    if since is not None and 0 <= since < theme.XP_GLOW_DUR:   # pop: the panel flashes as the XP lands
        glow = 1.0 - theme.ease_in_quad(since / theme.XP_GLOW_DUR)
        blit_rgba(display, _level_panel_glow_bitmap(width, u), M, y, glow)

    pad = _PANEL_PAD * u
    bar_x, bar_y, bar_h = M + pad, y + _PANEL_BAR_Y * u, theme.px(_PANEL_BAR_H, u)
    track_w = width - 2 * pad
    fill_w = int(round(theme.clamp01(progress) * track_w))
    if progress > 0:
        fill_w = max(fill_w, bar_h)
        blit_rgba(display, _bar_bitmap(fill_w, bar_h, bar_h / 2, theme.ACCENT), bar_x, bar_y)
        if glow > 0:
            blit_rgba(display, _bar_bitmap(fill_w, bar_h, bar_h / 2, theme.TEXT), bar_x, bar_y, 0.5 * glow)
    anim.bar_target = (bar_x + max(fill_w, bar_h / 2), bar_y + bar_h / 2)

    # right of the level: "40 / 100 XP", swapped for "+12 XP" while the gain lands
    count_op, gain_op, gain_scale = 1.0, 0.0, 1.0
    if since is not None:
        hold_end = theme.XP_VALUE_HOLD
        if since < 0:
            count_op = 1.0 - theme.clamp01((now - anim.xp_fly_at) / theme.DUR_FAST)
        elif since < hold_end:
            count_op, gain_op = 0.0, 1.0
            gain_scale = round(theme.pulse_scale(since / theme.DUR_PULSE, peak=1.35), 2)
        elif since < hold_end + theme.XP_VALUE_OUT:
            k = theme.ease_out_cubic((since - hold_end) / theme.XP_VALUE_OUT)
            count_op, gain_op = k, 1.0 - k
        else:
            anim.xp_fly_at = None   # the whole sequence is over

    right, cy = M + width - pad, y + _PANEL_ROW_CY * u
    if count_op > 0 and count_text and not baked:
        spec = _fs(theme.T_CAPTION, u)
        bitmap, baseline = _label_bitmap(count_text, spec, theme.TEXT_MUTED)
        blit_rgba(display, bitmap, right - bitmap.shape[1], cy + cap_height(spec) / 2 - baseline, count_op)
    if gain_op > 0 and anim.last_rep_xp:
        text = STRINGS["xp_gain"].format(xp=format_xp(anim.last_rep_xp))
        base = _fs(theme.T_BODY_STRONG, u)
        spec = (base[0], round(base[1] * gain_scale))
        bitmap, baseline = _label_bitmap(text, spec, theme.ACCENT)
        # scaled around its centre, so it pops in place
        x = right - text_width(text, base) / 2 - bitmap.shape[1] / 2
        blit_rgba(display, bitmap, x, cy + cap_height(spec) / 2 - baseline, gain_op)


def _draw_xp_fly(display, anim: HudAnim, now: float, u: float, card_rect: Rect):
    """+N XP arcs from the rep toast to the level bar's fill end with a short trail, then bursts."""
    if anim.xp_fly_at is None or anim.bar_target is None or not anim.last_rep_xp:
        return
    t = now - anim.xp_fly_at - theme.XP_FLY_DELAY
    burst_dur = 0.35
    if t < 0 or t > theme.XP_FLY_DUR + burst_dur:
        return
    sx, sy = anim.toast_anchor or ((card_rect[0] + card_rect[2]) / 2, card_rect[1])
    ex, ey = anim.bar_target
    cx, cy = max(sx, ex) + 160 * u, (sy + ey) / 2   # the arc bows out to the right
    if t <= theme.XP_FLY_DUR:
        text = STRINGS["xp_gain"].format(xp=format_xp(anim.last_rep_xp))
        for lag, ghost_op in ((0.08, 0.18), (0.04, 0.35), (0.0, 1.0)):   # trail first, the chip on top
            tt = t - lag
            if tt < 0:
                continue
            k = theme.ease_in_out_cubic(tt / theme.XP_FLY_DUR)
            x = (1 - k) ** 2 * sx + 2 * (1 - k) * k * cx + k ** 2 * ex
            y = (1 - k) ** 2 * sy + 2 * (1 - k) * k * cy + k ** 2 * ey
            chip = _xp_chip_bitmap(text, round(u * (1.0 - 0.4 * k), 2))
            opacity = ghost_op * (1.0 - 0.6 * theme.clamp01((k - 0.85) / 0.15))
            blit_rgba(display, chip, x - chip.shape[1] / 2, y - chip.shape[0] / 2, opacity)
    else:
        k = theme.ease_out_cubic((t - theme.XP_FLY_DUR) / burst_dur)
        ring = _ring_bitmap(int(round((6 + 20 * k) * u)), round(2 * u, 2))
        blit_rgba(display, ring, ex - ring.shape[1] / 2, ey - ring.shape[0] / 2, 1.0 - k)


def _draw_record_toast(display, anim: HudAnim, now: float, u: float, M: int):
    if anim.record_text is None:
        return
    t = now - anim.record_started_at
    if t >= theme.DUR_BASE + theme.RECORD_HOLD + theme.TOAST_OUT:
        anim.record_text = None
        if anim.record_queue:
            anim.record_text = anim.record_queue.popleft()
            anim.record_started_at = now
        return
    if t < theme.DUR_BASE:
        k = theme.ease_out_cubic(t / theme.DUR_BASE)
        opacity, drop = k, -12 * u * (1 - k)
    elif t < theme.DUR_BASE + theme.RECORD_HOLD:
        opacity, drop = 1.0, 0.0
    else:
        opacity = 1.0 - theme.ease_in_quad((t - theme.DUR_BASE - theme.RECORD_HOLD) / theme.TOAST_OUT)
        drop = 0.0
    bitmap = _record_toast_bitmap(anim.record_text, u)
    blit_rgba(display, bitmap, (display.shape[1] - bitmap.shape[1]) / 2, M + drop, opacity)


def _draw_selector(display, state: HudState, anim: HudAnim, now: float, u: float, M: int, targets: HitTargets):
    label = state.exercise_label or STRINGS["exercise"].get(state.exercise, state.exercise).upper()
    pill = _selector_bitmap(label, state.hovered == "selector", state.menu_open, u)
    ph, pw = pill.shape[:2]
    blit_rgba(display, pill, M, M)
    targets["selector"] = (M, M, M + pw, M + ph)
    width = int(round(max(240 * u, pw)))   # the level panel and the menu share one width
    if not state.menu_open:   # the open menu takes the level panel's place
        _draw_level_panel(display, state, anim, now, u, M + ph + theme.px(8, u), M, width)
        return

    hovered_key = state.hovered[5:] if state.hovered and state.hovered.startswith("menu:") else None
    items = state.menu_items or _default_menu_items()
    menu = _menu_bitmap(state.exercise, hovered_key, width, u, items)
    k = theme.ease_out_cubic((now - anim.menu_opened_at) / theme.DUR_FAST)
    menu_y = M + ph + theme.px(8, u)
    blit_rgba(display, menu, M, menu_y - 6 * u * (1 - k), k)

    rows, _ = _menu_layout(items, u)
    item_h = 48 * u
    for kind, data, y0 in rows:
        if kind == "item":
            top = menu_y + y0
            targets[f"menu:{data[0]}"] = (M, int(top), M + width, int(top + item_h))


# =====================================================================  entry point
def render_hud(display: np.ndarray, state: HudState, anim: HudAnim, now: float) -> HitTargets:
    started = time.perf_counter()
    H, W = display.shape[:2]
    u = theme.unit_scale(W, H)
    M = theme.px(theme.MARGIN, u)
    targets: HitTargets = {}
    anim.bar_target = anim.toast_anchor = None

    dt = 0.0 if anim.last_frame_at is None else min(0.25, max(0.0, now - anim.last_frame_at))
    anim.last_frame_at = now
    _update_person(anim, state, now)
    _update_feedback(anim, state, now)
    if state.menu_open and not anim.menu_was_open:
        anim.menu_opened_at = now
    anim.menu_was_open = state.menu_open

    no_person = _no_person_progress(anim, state, now)
    if no_person is not None:
        fade = theme.ease_out_cubic(no_person)
        display[:] = cv2.convertScaleAbs(display, alpha=1.0 - theme.DIM[1] * fade)

    if no_person is None and state.person_visible and W >= 720:
        _draw_gauge(display, state, anim, dt, u, M)
    else:
        anim.gauge_p = None

    card_rect = _draw_rep_card(display, state, anim, now, u, M)
    _draw_toast(display, anim, now, u, M, card_rect)
    if no_person is not None:
        _draw_empty_state(display, state, u, theme.ease_out_cubic(no_person))
    else:
        _draw_banner(display, anim, now, u, M, card_rect)

    _draw_record_toast(display, anim, now, u, M)
    chip_rect = _draw_source_chip(display, state, now, u, M)
    _draw_hints(display, state, anim, now, u, M, chip_rect)
    _draw_selector(display, state, anim, now, u, M, targets)
    _draw_xp_fly(display, anim, now, u, card_rect)

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    anim.frames_rendered += 1
    if anim.frames_rendered > PERF_WARMUP_FRAMES:  # first frames build the bitmap caches
        anim.render_ms.append(elapsed_ms)
    if len(anim.render_ms) == anim.render_ms.maxlen:
        average = sum(anim.render_ms) / len(anim.render_ms)
        if average > PERF_BUDGET_MS and now - anim.perf_warned_at > 10.0:
            print(f"[WARN] HUD render averages {average:.1f} ms (budget {PERF_BUDGET_MS:.0f} ms).")
            anim.perf_warned_at = now
    return targets
