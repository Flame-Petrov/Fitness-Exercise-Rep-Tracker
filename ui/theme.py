"""
Design tokens for the live HUD and skeleton.

Every colour used by the HUD lives here. Colours are (hex, alpha) tokens;
use rgba() for PIL and bgr() for OpenCV instead of writing tuples elsewhere.
All sizes are design pixels at a 720 px reference height: convert them with px().
"""
import math
import os
import sys
from functools import lru_cache
from typing import Tuple, Union

from PIL import ImageFont


Color = Tuple[str, float]

# ---------------------------------------------------------------- colour
SURFACE: Color = ("#0F1216", 0.72)
SURFACE_STRONG: Color = ("#0F1216", 0.86)
SURFACE_RAISED: Color = ("#1A1F26", 0.96)
STROKE: Color = ("#FFFFFF", 0.10)
STROKE_STRONG: Color = ("#2A313B", 1.0)
TEXT: Color = ("#F2F5F8", 1.0)
TEXT_MUTED: Color = ("#8C96A3", 1.0)
ACCENT: Color = ("#00E676", 1.0)
SUCCESS: Color = ("#00E676", 1.0)
WARNING: Color = ("#FFB020", 1.0)
DANGER: Color = ("#FF5252", 1.0)
INFO: Color = ("#40C4FF", 1.0)
DIM: Color = ("#000000", 0.45)

# Supporting tints referenced by the spec
INK: Color = ("#0F1216", 1.0)            # glyphs on coloured discs, joint outlines
HOVER_TINT: Color = ("#FFFFFF", 0.06)
TRACK: Color = ("#FFFFFF", 0.12)
TRACK_DIM: Color = ("#FFFFFF", 0.15)
TEXT_SHADOW: Color = ("#000000", 0.6)

# Launcher-only shades (Tk window, see choose_input_source)
LAUNCHER_CARD_HOVER: Color = ("#212833", 1.0)
LAUNCHER_BADGE: Color = ("#123222", 1.0)

SEVERITY_COLORS = {
    "success": SUCCESS,
    "info": INFO,
    "warning": WARNING,
    "danger": DANGER,
}
SEVERITY_RANK = {"success": 0, "info": 1, "warning": 2, "danger": 3}

REP_LABEL_COLORS = {
    "correct": SUCCESS,
    "acceptable": WARNING,
    "incorrect": DANGER,
}


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def with_alpha(color: Color, alpha: float) -> Color:
    return color[0], alpha


def rgba(color: Union[Color, str], alpha: float = None) -> Tuple[int, int, int, int]:
    """PIL colour (R, G, B, A). `color` is a token or a hex string."""
    hex_color, token_alpha = (color, 1.0) if isinstance(color, str) else color
    a = token_alpha if alpha is None else alpha
    r, g, b = _hex_to_rgb(hex_color)
    return r, g, b, int(round(255 * max(0.0, min(1.0, a))))


def bgr(color: Union[Color, str]) -> Tuple[int, int, int]:
    """OpenCV colour (B, G, R). Alpha is ignored."""
    hex_color = color if isinstance(color, str) else color[0]
    r, g, b = _hex_to_rgb(hex_color)
    return b, g, r


def mix(a: Color, b: Color, t: float) -> Color:
    """Linear blend between two tokens, t=0 → a, t=1 → b."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = _hex_to_rgb(a[0])
    rb, gb, bb = _hex_to_rgb(b[0])
    mixed = "#{:02X}{:02X}{:02X}".format(
        round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t)
    )
    return mixed, a[1] + (b[1] - a[1]) * t


# ---------------------------------------------------------------- scale
REFERENCE_HEIGHT = 720.0


def unit_scale(display_w: int, display_h: int) -> float:
    """
    Design-px → screen-px factor. The spec scales by height; narrow (portrait)
    displays are also limited by width so edge components don't collide.
    """
    u = min(display_h / REFERENCE_HEIGHT, display_w / 960.0)
    return max(0.75, min(1.5, u))


def px(value: float, u: float) -> int:
    return max(1, int(round(value * u)))


# ---------------------------------------------------------------- typography
_FONT_FILES = {
    "regular": ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"],
    "semibold": ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
    "bold": ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
}


def _font_dirs():
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")]
    return [
        "/usr/share/fonts/truetype/dejavu",
        "/usr/share/fonts/TTF",
        "/Library/Fonts",
        os.path.expanduser("~/.fonts"),
    ]


@lru_cache(maxsize=128)
def font(role: str, size_px: int) -> ImageFont.FreeTypeFont:
    size_px = max(1, int(size_px))
    for file_name in _FONT_FILES[role]:
        for directory in _font_dirs():
            try:
                return ImageFont.truetype(os.path.join(directory, file_name), size_px)
            except OSError:
                continue
        try:
            return ImageFont.truetype(file_name, size_px)
        except OSError:
            continue
    return ImageFont.load_default()


# (role, design size)
FontSpec = Tuple[str, float]
T_DISPLAY: FontSpec = ("bold", 88)
T_TITLE: FontSpec = ("semibold", 26)
T_TITLE_SMALL: FontSpec = ("semibold", 22)
T_LABEL: FontSpec = ("semibold", 20)
T_MENU: FontSpec = ("semibold", 18)
T_BODY: FontSpec = ("regular", 16)
T_BODY_STRONG: FontSpec = ("semibold", 16)
T_CAPTION: FontSpec = ("semibold", 13)
T_CAPTION_SMALL: FontSpec = ("semibold", 11)
T_KEY: FontSpec = ("semibold", 12)

# ---------------------------------------------------------------- shape
R_CARD = 16
R_MENU = 14
R_ITEM = 10
R_KEY = 5
BORDER_W = 1
GAP_XS, GAP_S, GAP_M, GAP_L = 4, 8, 12, 16
MARGIN = 24

# ---------------------------------------------------------------- motion (seconds)
DUR_FAST = 0.150
DUR_BASE = 0.220
DUR_PULSE = 0.280
TOAST_HOLD = 2.200
TOAST_OUT = 0.300
LIVE_DOT_PERIOD = 1.200
HINTS_VISIBLE_FOR = 8.0
HINTS_FADE = 0.400
NO_PERSON_DELAY = 0.600
FEEDBACK_MIN_SHOW = 0.700
REP_TINT_DUR = 0.600
RECORD_HOLD = 3.000
# XP gained on a rep: flies from the rep toast into the level bar, which pops and fills
XP_FLY_DELAY = 0.220      # the toast slides in first
XP_FLY_DUR = 0.650
XP_FILL_DUR = 0.450
XP_GLOW_DUR = 0.700
XP_VALUE_HOLD = 1.600     # "+12 XP" stays on the bar, then the XP count fades back
XP_VALUE_OUT = 0.300


def clamp01(t: float) -> float:
    return max(0.0, min(1.0, t))


def ease_out_cubic(t: float) -> float:
    t = clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_quad(t: float) -> float:
    t = clamp01(t)
    return t * t


def ease_in_out_cubic(t: float) -> float:
    t = clamp01(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def pulse_scale(t: float, peak: float = 1.12) -> float:
    """1 → peak → 1 over t ∈ [0, 1], fast rise and soft settle."""
    t = clamp01(t)
    return 1.0 + (peak - 1.0) * math.sin(math.pi * ease_out_cubic(t))


# ---------------------------------------------------------------- Exercise Studio (Tk)
APP_BG = "#0F1216"        # window background (= launcher bg)
PANEL = "#1A1F26"         # side panel, timeline dock (= launcher card)
PANEL_HOVER = "#212833"
LINE = "#2A313B"          # borders, track separators
STUDIO_TEXT = "#F2F5F8"
STUDIO_MUTED = "#8C96A3"
STUDIO_ACCENT = "#00E676"  # primary buttons, current step, peak marker
MARK_START = "#40C4FF"    # start and end markers
INVALID = "#FF5252"       # invalid rep band
PLAYHEAD = "#FF5252"
AI_PROPOSAL = "#B39DDB"   # AI-proposal outline + badge
REC = "#FF5252"
WARN = "#FFB020"

STUDIO_FONTS = {
    "body": ("Segoe UI", 10),
    "body_small": ("Segoe UI", 9),
    "label": ("Segoe UI Semibold", 10),
    "label_large": ("Segoe UI Semibold", 11),
    "title": ("Segoe UI Variable Display", 18, "bold"),
    "subtitle": ("Segoe UI Semibold", 13),
    "timecode": ("Consolas", 10),
    "badge": ("Segoe UI Semibold", 8),
}


def lighten(hex_color: str, amount: float = 0.06) -> str:
    """Mix a colour toward white by `amount` (button hover)."""
    r, g, b = _hex_to_rgb(hex_color)
    return "#{:02X}{:02X}{:02X}".format(*(round(c + (255 - c) * amount) for c in (r, g, b)))


def blend_hex(fg: str, bg: str, alpha: float) -> str:
    """Opaque colour that looks like `fg` at `alpha` over `bg` (Tk has no alpha)."""
    fr, fg_, fb = _hex_to_rgb(fg)
    br, bg_, bb = _hex_to_rgb(bg)
    return "#{:02X}{:02X}{:02X}".format(round(br + (fr - br) * alpha), round(bg_ + (fg_ - bg_) * alpha),
                                        round(bb + (fb - bb) * alpha))
