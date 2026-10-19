"""Tk helpers shared by the launcher, the Exercise Studio and the library."""
import sys

from ui import theme


# Same palette as the live HUD (ui/theme.py), so both screens read as one app
LAUNCHER_COLORS = {
    "bg": theme.SURFACE[0],
    "card": theme.SURFACE_RAISED[0],
    "card_hover": theme.LAUNCHER_CARD_HOVER[0],
    "border": theme.STROKE_STRONG[0],
    "accent": theme.ACCENT[0],
    "badge": theme.LAUNCHER_BADGE[0],
    "text": theme.TEXT[0],
    "muted": theme.TEXT_MUTED[0],
}


def _apply_dark_title_bar(root):
    """Windows 10/11: switch the native title bar to dark mode to match the window."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def _rounded_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


def _emoji_photo(emoji: str, size: int, grayscale: bool = False):
    """
    Tk 8.6 draws colour emoji as black outlines, so render it with Pillow
    (Segoe UI Emoji's colour layers) and show it as an image.
    """
    from PIL import Image, ImageDraw, ImageFont, ImageTk

    try:
        font = ImageFont.truetype("C:/Windows/Fonts/seguiemj.ttf", size)
    except OSError:
        return None
    image = Image.new("RGBA", (size + 8, size + 8), (0, 0, 0, 0))
    ImageDraw.Draw(image).text(((size + 8) / 2, (size + 8) / 2), emoji, font=font,
                               embedded_color=True, anchor="mm")
    if grayscale:
        alpha = image.getchannel("A")
        image = image.convert("L").convert("RGBA")
        image.putalpha(alpha.point(lambda a: a // 2))
    return ImageTk.PhotoImage(image)


def _make_streak_chip(parent, streak: int):
    """🔥 N day streak — consecutive days with enough valid reps."""
    import tkinter as tk
    import tkinter.font as tkfont

    from ui.strings import STRINGS

    colors = LAUNCHER_COLORS
    bg = parent["bg"]
    number_font = tkfont.Font(family="Segoe UI Variable Display", size=13, weight="bold")
    label_font = tkfont.Font(family="Segoe UI", size=10)
    label = STRINGS["launcher_streak"]
    height, pad, icon = 36, 12, 22
    width = pad + icon + 6 + number_font.measure(str(streak)) + 6 + label_font.measure(label) + pad + 4

    canvas = tk.Canvas(parent, width=width, height=height, bg=bg, highlightthickness=0)
    _rounded_rect(canvas, 1, 1, width - 1, height - 1, (height - 2) / 2,
                  fill=colors["card"], outline=colors["border"], width=1)
    flame = _emoji_photo("🔥", icon, grayscale=streak == 0)
    x = pad
    if flame is not None:
        canvas.create_image(x + icon / 2, height / 2, image=flame)
        canvas.flame = flame  # keep a reference, or Tk drops the image
    x += icon + 6
    canvas.create_text(x, height / 2, text=str(streak), anchor="w", font=number_font,
                       fill=colors["text"] if streak else colors["muted"])
    x += number_font.measure(str(streak)) + 6
    canvas.create_text(x, height / 2, text=label, anchor="w", font=label_font, fill=colors["muted"])
    return canvas


def _icon_font(root):
    """(family, has_fluent): Segoe Fluent Icons / MDL2 Assets when installed, else Segoe UI Emoji."""
    import tkinter.font as tkfont

    families = set(tkfont.families(root))
    for family in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
        if family in families:
            return family, True
    return "Segoe UI Emoji", False


def _ellipsize(font, text: str, width: float) -> str:
    """Cut `text` with "…" so it fits `width` px in the given tkfont.Font."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


# ------------------------------------------------------------ keyboard navigation
_ARROWS = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


def _focusable(widget) -> bool:
    try:
        if not widget.winfo_viewable() or str(widget.cget("takefocus")) in ("", "0"):
            return False
    except Exception:
        return False
    return getattr(widget, "enabled", True)


def _focus_candidates(top):
    found, stack = [], [top]
    while stack:
        widget = stack.pop()
        if widget is not top and widget.winfo_toplevel() is not top:
            continue   # another Toplevel (a dialog) handles its own keys
        if _focusable(widget):
            found.append(widget)
        stack.extend(reversed(widget.winfo_children()))
    return found


def _center(widget):
    return (widget.winfo_rootx() + widget.winfo_width() / 2, widget.winfo_rooty() + widget.winfo_height() / 2)


def focus_widget(widget):
    """Focus `widget` and scroll it into view inside any enclosing panel that offers see_widget()."""
    widget.focus_set()
    parent = widget.master
    while parent is not None:
        if hasattr(parent, "see_widget"):
            parent.see_widget(widget)
            break
        parent = parent.master


def move_focus(top, direction: str) -> bool:
    """Spatial arrow navigation: focus the nearest focusable widget in that direction."""
    candidates = _focus_candidates(top)
    if not candidates:
        return False
    current = top.focus_get()
    if current not in candidates:
        focus_widget(candidates[0])
        return True
    dx, dy = _ARROWS[direction]
    cx, cy = _center(current)
    best, best_score = None, None
    for widget in candidates:
        if widget is current:
            continue
        x, y = _center(widget)
        along = (x - cx) * dx + (y - cy) * dy          # distance in the arrow's direction
        across = abs((x - cx) * dy) + abs((y - cy) * dx)  # sideways offset
        if along <= 1:
            continue
        score = along + 2 * across
        if best_score is None or score < best_score:
            best, best_score = widget, score
    if best is None:
        return False
    focus_widget(best)
    return True


def enable_keyboard_nav(top, arrows=("Up", "Down", "Left", "Right")):
    """
    Arrows move focus between Tab-focusable widgets of `top` by screen position;
    Enter / Space activate the focused one (its own <Return> binding).
    """
    def on_arrow(event, direction):
        import tkinter as tk

        if isinstance(event.widget, (tk.Entry, tk.Text)):
            return None
        return "break" if move_focus(top, direction) else None

    for direction in arrows:
        top.bind(f"<{direction}>", lambda e, d=direction: on_arrow(e, d), add="+")


def make_canvas_focusable(canvas, command, on_focus=None):
    """Tab / arrow focusable canvas card: Enter and Space run `command`; on_focus(bool) restyles it."""
    canvas.configure(takefocus=1)
    canvas.bind("<Return>", lambda e: command())
    canvas.bind("<KP_Enter>", lambda e: command())
    canvas.bind("<space>", lambda e: command())
    if on_focus is not None:
        canvas.bind("<FocusIn>", lambda e: on_focus(True), add="+")
        canvas.bind("<FocusOut>", lambda e: on_focus(False), add="+")
