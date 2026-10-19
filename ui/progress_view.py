"""
ProgressWindow: "Levels & progress" (brief 004) — level, rank and history of every
exercise, built-in and custom. Opened from the launcher; returns ("train", key)
or None.
"""
import json
import math
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime
from tkinter import ttk
from typing import Callable, Dict, List, Optional

from PIL import Image, ImageDraw, ImageTk

from core import progression
from core.exercises import is_custom
from ui import theme
from ui.strings import (PROGRESS as P, STRINGS, error_label, format_date, format_int, record_caption,
                        relative_day)
from ui.studio.widgets import Button, SegmentedControl
from ui.tk_common import LAUNCHER_COLORS as C, _apply_dark_title_bar, _ellipsize, _emoji_photo, \
    _make_streak_chip, _rounded_rect

PREFS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ui_prefs.json")

WINDOW_W, WINDOW_H, MIN_W, MIN_H = 1040, 860, 900, 620
PAD, LIST_W, GAP = 24, 400, 16
ROW_H, ROW_GAP = 84, 8
CARD_PAD = 20
SECTION_GAP = 20
RING = 96
TWEEN_MS, TWEEN_FRAME_MS = 400, 1000 / 60   # value-change animation when switching exercises

QUALITY = (("correct", theme.SUCCESS[0]), ("acceptable", theme.WARNING[0]), ("incorrect", theme.DANGER[0]))
RANK_STOPS = sorted(progression.RANKS)          # [(1, "beginner"), (5, "athlete"), (10, "pro"), (20, "legend")]
SORTS = ("level", "recent", "name")

# Pictograms on a 24-unit grid: (circles (cx, cy, r), polylines)
GLYPHS = {
    "squat": ([(12, 4.5, 2)], [[(12, 7), (12, 13), (8, 16), (8, 20)], [(12, 13), (16, 16), (15, 20)],
                               [(8, 9), (16, 9)]]),
    "pushup": ([(5, 9, 2)], [[(7, 10), (20, 13)], [(9, 11), (8, 16)], [(20, 13), (20, 17)]]),
    "person": ([(12, 5, 1.8)], [[(12, 7), (12, 14)], [(12, 14), (9.5, 20)], [(12, 14), (14.5, 20)],
                                [(9, 12), (12, 9), (15, 12)]]),
}


def _parse_ts(ts: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


def _load_prefs(path: str) -> Dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_pref(path: str, key: str, value):
    prefs = _load_prefs(path)
    prefs[key] = value
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(prefs, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError as e:
        print(f"[WARN] Could not save UI preferences: {e}")


TITLE_BAR_H = 32


def _work_area(root):
    """(x, y, w, h) of the screen minus the taskbar (Windows); the whole screen elsewhere."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):   # SPI_GETWORKAREA
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def _hex_rgba(hex_color: str, alpha: int = 255):
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), alpha


# ---------------------------------------------------------------- images (PIL, supersampled)
def ring_image(progress: float, scale: int = 4) -> Image.Image:
    """Level ring Ø96: 8 px track, accent arc from 12 o'clock clockwise with round caps."""
    size, width = RING * scale, 8 * scale
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    box = (0, 0, size - 1, size - 1)
    draw.ellipse(box, outline=_hex_rgba(C["border"]), width=width)
    progress = max(0.0, min(1.0, progress))
    if progress > 0:
        accent = _hex_rgba(C["accent"])
        if progress >= 0.999:
            draw.ellipse(box, outline=accent, width=width)
        else:
            draw.arc(box, start=-90, end=-90 + 360 * progress, fill=accent, width=width)
            center, radius = (size - 1) / 2, (size - width) / 2
            for angle in (-90, -90 + 360 * progress):
                cx = center + radius * math.cos(math.radians(angle))
                cy = center + radius * math.sin(math.radians(angle))
                draw.ellipse((cx - width / 2, cy - width / 2, cx + width / 2, cy + width / 2), fill=accent)
    return image.resize((RING, RING), Image.LANCZOS)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def pictogram_image(glyph: str, size: int = 48) -> Image.Image:
    """Built-in thumb: accent stick figure on the launcher badge colour, radius 10."""
    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), _hex_rgba(C["badge"]))
    draw = ImageDraw.Draw(image)
    glyph_px = size * 0.55 * scale
    unit = glyph_px / 24
    offset = (big - glyph_px) / 2
    stroke = 1.8 * unit
    accent = _hex_rgba(C["accent"])

    def pt(x, y):
        return offset + x * unit, offset + y * unit

    circles, lines = GLYPHS[glyph]
    for line in lines:
        points = [pt(*p) for p in line]
        draw.line(points, fill=accent, width=round(stroke), joint="curve")
        for x, y in points:   # round caps
            draw.ellipse((x - stroke / 2, y - stroke / 2, x + stroke / 2, y + stroke / 2), fill=accent)
    for cx, cy, r in circles:
        x, y = pt(cx, cy)
        r *= unit
        draw.ellipse((x - r, y - r, x + r, y + r), outline=accent, width=round(stroke))
    image.putalpha(_rounded_mask(big, 10 * scale))
    return image.resize((size, size), Image.LANCZOS)


def photo_thumb_image(path, size: int = 48) -> Optional[Image.Image]:
    """Custom thumb: thumb.jpg centre-cropped to a square, radius 10."""
    try:
        image = Image.open(path).convert("RGB")
    except OSError:
        return None
    side = min(image.width, image.height)
    x0, y0 = (image.width - side) // 2, (image.height - side) // 2
    image = image.crop((x0, y0, x0 + side, y0 + side)).resize((size * 2, size * 2), Image.LANCZOS).convert("RGBA")
    image.putalpha(_rounded_mask(size * 2, 20))
    return image.resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------- scroll area
def _style_scrollbar(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.layout("Dark.Vertical.TScrollbar", [
        ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Dark.Vertical.TScrollbar", background=C["border"], troughcolor=C["bg"], bordercolor=C["bg"],
                    lightcolor=C["border"], darkcolor=C["border"], gripcount=0, width=8)
    style.map("Dark.Vertical.TScrollbar", background=[("active", C["muted"])])


class ScrollArea(tk.Frame):
    """
    Vertical scroll area: content goes in `.inner` (width = area width − gutter);
    the dark scrollbar sits in the gutter and only shows when the content overflows.
    """

    def __init__(self, parent, bg: str, gutter: int, bar_margin: int = 4,
                 on_width: Optional[Callable[[int], None]] = None):
        super().__init__(parent, bg=bg)
        self.gutter, self.bar_margin, self.on_width = gutter, bar_margin, on_width
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Dark.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.inner.bind("<Configure>", lambda e: self._sync())
        self.canvas.bind("<Configure>", self._on_resize)
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")

    @property
    def content_width(self) -> int:
        return max(10, self.canvas.winfo_width() - self.gutter)

    def _on_resize(self, event):
        width = max(10, event.width - self.gutter)
        self.canvas.itemconfigure(self._window, width=width)
        self._sync()
        if self.on_width:
            self.on_width(width)

    def _sync(self):
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), self.inner.winfo_reqheight()))

    def _on_scroll(self, first, last):
        self.bar.set(first, last)
        if float(first) > 0 or float(last) < 1:
            self.bar.place(relx=1.0, x=-self.bar_margin, rely=0, relheight=1, anchor="ne")
        else:
            self.bar.place_forget()

    def _on_wheel(self, event):
        if not self.winfo_exists():
            return
        # only the innermost ScrollArea under the pointer scrolls
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None and not isinstance(widget, ScrollArea):
            widget = widget.master
        if widget is self and self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120) * 2, "units")

    def see(self, y0: int, y1: int):
        """Scroll just enough to show content rows y0..y1."""
        total = max(1, self.inner.winfo_reqheight())
        view_h = self.canvas.winfo_height()
        top = self.canvas.canvasy(0)
        if y0 < top:
            self.canvas.yview_moveto(y0 / total)
        elif y1 > top + view_h:
            self.canvas.yview_moveto((y1 - view_h) / total)


# ---------------------------------------------------------------- window
class ProgressWindow:
    def __init__(self, store, registry, selected: Optional[str] = None, prefs_path: str = PREFS_PATH):
        self.store, self.registry, self.prefs_path = store, registry, prefs_path
        self.result = None
        self.today = date.today()
        self.exercises = registry.list()
        self.data = store.overview([d.key for d in self.exercises])
        self.totals = store.totals()
        self.sort_by = _load_prefs(prefs_path).get("progress_sort", "level")
        if self.sort_by not in SORTS:
            self.sort_by = "level"
        self.filter = "all"
        self.visible: List = []
        self.selected = selected if registry.get(selected or "") else None
        self.hovered: Optional[str] = None
        self.rows: Dict[str, tk.Canvas] = {}
        self._details: Dict[str, Dict] = {}
        self._photos: Dict = {}
        self._train_button: Optional[Button] = None
        self._train_key: Optional[str] = None
        # tween state: values shown when the switch started -> values shown now
        self._tween_from: Dict[str, float] = {}
        self._tween_now: Dict[str, float] = {}
        self._tween_t = 1.0
        self._tween_start = 0.0
        self._tween_job = None
        self._tween_frames = 0
        self._fine_timer = False
        self._detail_width = 0
        self._render_job = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(P["window_title"])
        self.root.configure(bg=C["bg"])
        self.root.minsize(MIN_W, MIN_H)
        area_x, area_y, area_w, area_h = _work_area(self.root)
        height = max(MIN_H, min(WINDOW_H, int(area_h * 0.9)))
        x = area_x + max(0, (area_w - WINDOW_W) // 2)
        y = area_y + max(0, (area_h - height - TITLE_BAR_H) // 2)
        self.root.geometry(f"{WINDOW_W}x{height}+{x}+{y}")
        _style_scrollbar(self.root)
        self._fonts()

        self.root.bind("<Escape>", lambda e: self.close())
        self.root.bind("<Up>", lambda e: self._move(-1))
        self.root.bind("<Down>", lambda e: self._move(1))
        self.root.bind("<Return>", self._on_return)
        self.root.bind("<KP_Enter>", self._on_return)
        self.root.bind("<space>", self._on_return)
        # Left / Right switch the filter tabs (All / Built-in / Mine)
        self.root.bind("<Left>", lambda e: self.filter_control.step(-1))
        self.root.bind("<Right>", lambda e: self.filter_control.step(1))
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self._build_header()
        self._build_summary()
        self._build_body()
        self._refresh_list()

    def _fonts(self):
        def f(family, size, weight="normal"):
            return tkfont.Font(root=self.root, family=family, size=size, weight=weight)

        self.f = {
            "caption": f("Segoe UI Semibold", 9),
            "caption_small": f("Segoe UI Semibold", 8),
            "summary_value": f("Segoe UI Variable Display", 18, "bold"),
            "context": f("Segoe UI", 10),
            "row_name": f("Segoe UI Semibold", 12),
            "row_level": f("Segoe UI Variable Display", 15, "bold"),
            "pill": f("Segoe UI Semibold", 8),
            "small": f("Segoe UI", 9),
            "small_bold": f("Segoe UI Semibold", 9),
            "body": f("Segoe UI", 10),
            "ring_level": f("Segoe UI Variable Display", 28, "bold"),
            "title": f("Segoe UI Variable Display", 20, "bold"),
            "tile_value": f("Segoe UI Variable Display", 14, "bold"),
            "record_value": f("Segoe UI Variable Display", 14, "bold"),
            "sort": f("Segoe UI Semibold", 10),
        }

    def run(self):
        self.root.update_idletasks()
        _apply_dark_title_bar(self.root)
        self.root.deiconify()
        self.root.focus_force()
        self.root.mainloop()
        return self.result

    def close(self):
        self._stop_tween()
        self.root.destroy()

    def _finish(self, result):
        self.result = result
        self._stop_tween()
        self.root.destroy()

    # ------------------------------------------------------------ chrome
    def _build_header(self):
        header = tk.Frame(self.root, bg=C["bg"], height=64)
        header.pack(fill="x")
        header.pack_propagate(False)
        Button(header, P["back"], self.close, kind="ghost", height=36, padx=12).pack(side="left", padx=(16, 0))
        tk.Label(header, text=P["title"], bg=C["bg"], fg=C["text"],
                 font=("Segoe UI Variable Display", 18, "bold")).pack(side="left", padx=(12, 0))
        _make_streak_chip(header, self.store.streak()).pack(side="right", padx=PAD)
        tk.Frame(self.root, bg=C["border"], height=1).pack(fill="x")

    def _build_summary(self):
        self.summary = tk.Canvas(self.root, height=76, bg=C["bg"], highlightthickness=0)
        self.summary.pack(fill="x", padx=PAD, pady=(16, 0))
        self.summary.bind("<Configure>", lambda e: self._draw_summary())

    def _summary_tiles(self):
        totals = self.totals
        trained = [d for d in self.exercises if self.data[d.key]["reps"]]
        best = max(trained, key=lambda d: (self.data[d.key]["level_info"]["level"], self.data[d.key]["xp"]),
                   default=None)
        best_value = str(self.data[best.key]["level_info"]["level"]) if best else "—"
        return [
            (P["sum.xp"], format_int(totals["total_xp"]), ""),
            (P["sum.valid"], format_int(totals["valid"]), P["sum.valid_of"].format(n=format_int(totals["reps"]))),
            (P["sum.best"], best_value, f"· {best.name}" if best else ""),
            (P["sum.days"], str(totals["training_days"]), P["sum.days_ctx"]),
        ]

    def _draw_summary(self):
        canvas = self.summary
        canvas.delete("all")
        width, gap = canvas.winfo_width(), 12
        tile_w = (width - 3 * gap) / 4
        for i, (caption, value, context) in enumerate(self._summary_tiles()):
            x0 = i * (tile_w + gap)
            _rounded_rect(canvas, x0 + 1, 1, x0 + tile_w - 1, 75, 14, fill=C["card"], outline=C["border"])
            inner = tile_w - 32
            canvas.create_text(x0 + 16, 24, text=_ellipsize(self.f["caption"], caption, inner), anchor="w",
                               font=self.f["caption"], fill=C["muted"])
            canvas.create_text(x0 + 16, 50, text=value, anchor="w", font=self.f["summary_value"], fill=C["text"])
            if context:
                value_w = self.f["summary_value"].measure(value) + 6
                canvas.create_text(x0 + 16 + value_w, 52, anchor="w", font=self.f["context"], fill=C["muted"],
                                   text=_ellipsize(self.f["context"], context, inner - value_w))

    def _build_body(self):
        body = tk.Frame(self.root, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=(PAD, PAD), pady=(16, PAD))

        # the list column is LIST_W of rows + a GAP-wide gutter that holds its scrollbar
        left = tk.Frame(body, bg=C["bg"], width=LIST_W + GAP)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        toolbar = tk.Frame(left, bg=C["bg"], height=36, width=LIST_W)
        toolbar.pack(anchor="w")
        toolbar.pack_propagate(False)
        builtins = sum(1 for d in self.exercises if not is_custom(d.key))
        customs = len(self.exercises) - builtins
        filters = [
            ("all", P["filter.all"].format(n=len(self.exercises))),
            ("builtin", P["filter.builtin"].format(n=builtins)),
            ("custom", P["filter.custom"].format(n=customs)),
        ]
        segment_w = max(self.f["sort"].measure(text) for _, text in filters) + 20
        self.filter_control = SegmentedControl(toolbar, filters, self.filter, command=self._set_filter, height=32,
                                               segment_width=segment_w, bg=C["bg"])
        self.filter_control.pack(side="left")
        self.sort_label = tk.Label(toolbar, bg=C["bg"], fg=C["muted"], font=self.f["sort"], cursor="hand2",
                                   takefocus=1, highlightthickness=1, highlightbackground=C["bg"],
                                   highlightcolor=C["accent"])
        self.sort_label.pack(side="right")
        # Tab to it, then Enter / Space opens the sort menu (arrows + Enter inside the menu)
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.sort_label.bind(key, lambda e: (self._sort_menu(), "break")[1])
        self.sort_label.bind("<Enter>", lambda e: self.sort_label.configure(fg=C["text"]))
        self.sort_label.bind("<Leave>", lambda e: self.sort_label.configure(fg=C["muted"]))
        self.sort_label.bind("<Button-1>", lambda e: self._sort_menu())
        self._update_sort_label()

        self.list_area = ScrollArea(left, C["bg"], gutter=GAP)
        self.list_area.pack(fill="both", expand=True, pady=(8, 0))

        # detail: rounded card; its content scrolls inside the card padding
        self.detail_card = tk.Canvas(body, bg=C["bg"], highlightthickness=0)
        self.detail_card.pack(side="left", fill="both", expand=True)
        self.detail_card.bind("<Configure>", self._draw_detail_card)
        # the area reaches 4 px from the card edge; its scrollbar sits in the right padding
        self.detail_area = ScrollArea(self.detail_card, C["card"], gutter=CARD_PAD - 4, bar_margin=2,
                                      on_width=self._on_detail_width)
        self.detail_area.place(x=CARD_PAD, y=CARD_PAD, relwidth=1, width=-(CARD_PAD + 4), relheight=1,
                               height=-2 * CARD_PAD)
        self.detail = tk.Canvas(self.detail_area.inner, bg=C["card"], highlightthickness=0, height=10)
        self.detail.pack(fill="x")

    def _draw_detail_card(self, event):
        self.detail_card.delete("bg")
        _rounded_rect(self.detail_card, 1, 1, event.width - 1, event.height - 1, 14, fill=C["card"],
                      outline=C["border"], tags="bg")

    # ------------------------------------------------------------ list
    def _sorted(self) -> List:
        exercises = [d for d in self.exercises
                     if self.filter == "all" or (self.filter == "custom") == is_custom(d.key)]
        if self.sort_by == "name":
            return sorted(exercises, key=lambda d: d.name.casefold())
        if self.sort_by == "recent":
            return sorted(exercises, key=lambda d: self.data[d.key]["last_ts"] or "", reverse=True)
        return sorted(exercises, key=lambda d: (-self.data[d.key]["level_info"]["level"], -self.data[d.key]["xp"],
                                                d.name.casefold()))

    def _refresh_list(self):
        self.visible = self._sorted()
        if self.visible and self.selected not in [d.key for d in self.visible]:
            self.selected = self.visible[0].key
        for child in self.list_area.inner.winfo_children():
            child.destroy()
        self.rows = {}
        if not self.visible:
            tk.Label(self.list_area.inner, text=P["empty_list"], bg=C["bg"], fg=C["muted"],
                     font=self.f["body"]).pack(anchor="w", pady=12)
        for d in self.visible:
            row = tk.Canvas(self.list_area.inner, width=LIST_W, height=ROW_H, bg=C["bg"], highlightthickness=0,
                            cursor="hand2")
            row.pack(anchor="w", pady=(0, ROW_GAP))
            row.bind("<Enter>", lambda e, k=d.key: self._set_hover(k))
            row.bind("<Leave>", lambda e, k=d.key: self._set_hover(None) if self.hovered == k else None)
            row.bind("<ButtonRelease-1>", lambda e, k=d.key: self._select(k))
            self.rows[d.key] = row
            self._draw_row(d)
        self.list_area.canvas.yview_moveto(0)
        self._render_detail()

    def _thumb_photo(self, d) -> Optional[ImageTk.PhotoImage]:
        if d.key not in self._photos:
            image = None
            custom = self.registry.custom(d.key) if is_custom(d.key) else None
            if custom is not None and custom.folder is not None and (custom.folder / "thumb.jpg").exists():
                image = photo_thumb_image(custom.folder / "thumb.jpg")
            if image is None:
                image = pictogram_image(d.key if d.key in GLYPHS else "person")
            self._photos[d.key] = ImageTk.PhotoImage(image, master=self.root)
        return self._photos[d.key]

    def _draw_row(self, d):
        canvas, info = self.rows[d.key], self.data[d.key]
        level = info["level_info"]
        selected, hovered = d.key == self.selected, d.key == self.hovered
        canvas.delete("all")
        _rounded_rect(canvas, 1, 1, LIST_W - 1, ROW_H - 1, 12,
                      fill=C["card_hover"] if selected or hovered else C["card"],
                      outline=C["accent"] if selected else "", width=1)
        canvas.create_image(14, (ROW_H - 48) / 2, anchor="nw", image=self._thumb_photo(d))

        x0, x1 = 14 + 48 + 12, LIST_W - 14
        level_text = STRINGS["launcher_level"].format(level=level["level"])
        canvas.create_text(x1, 22, text=level_text, anchor="e", font=self.f["row_level"], fill=C["text"])
        rank_text = STRINGS["rank"][level["rank"]]
        pill_w = self.f["pill"].measure(rank_text) + 14
        name_room = x1 - self.f["row_level"].measure(level_text) - 12 - pill_w - 8 - x0
        name = _ellipsize(self.f["row_name"], d.name, name_room)
        canvas.create_text(x0, 22, text=name, anchor="w", font=self.f["row_name"], fill=C["text"])
        pill_x = x0 + self.f["row_name"].measure(name) + 8
        _rounded_rect(canvas, pill_x, 13, pill_x + pill_w, 31, 9, fill=C["badge"], outline="")
        canvas.create_text(pill_x + pill_w / 2, 22, text=rank_text, font=self.f["pill"], fill=C["accent"])

        self._bar(canvas, x0, 40, x1, level["progress"] if info["reps"] else 0.0)

        done, span = int(level["level_xp"]), int(level["level_span"])
        canvas.create_text(x0, 63, anchor="w", font=self.f["small"], fill=C["muted"],
                           text=P["row.xp"].format(done=format_int(done), total=format_int(span),
                                                   left=format_int(span - done)))
        last = _parse_ts(info["last_ts"])
        canvas.create_text(x1, 63, anchor="e", font=self.f["small"], fill=C["muted"],
                           text=relative_day(last.date(), self.today) if last else P["never"])

    @staticmethod
    def _bar(canvas, x0, y, x1, progress, color=C["accent"], height=6):
        _rounded_rect(canvas, x0, y, x1, y + height, height / 2, fill=C["border"], outline="")
        fill_x = x0 + (x1 - x0) * max(0.0, min(1.0, progress))
        if fill_x - x0 >= height:
            _rounded_rect(canvas, x0, y, fill_x, y + height, height / 2, fill=color, outline="")
        elif progress > 0:
            canvas.create_oval(x0, y, x0 + height, y + height, fill=color, outline="")

    def _set_hover(self, key):
        previous, self.hovered = self.hovered, key
        for k in (previous, key):
            if k in self.rows:
                self._draw_row(self.registry.get(k))

    def _select(self, key):
        if key == self.selected:
            return
        previous, self.selected = self.selected, key
        for k in (previous, key):
            if k in self.rows:
                self._draw_row(self.registry.get(k))
        self._start_tween()

    def _move(self, step: int):
        keys = [d.key for d in self.visible]
        if not keys:
            return
        index = keys.index(self.selected) if self.selected in keys else -1
        index = max(0, min(len(keys) - 1, index + step))
        self._select(keys[index])
        y0 = index * (ROW_H + ROW_GAP)
        self.list_area.see(y0, y0 + ROW_H)

    def _on_return(self, event):
        if isinstance(self.root.focus_get(), Button):   # a focused button handles its own Enter
            return
        if self.selected:
            self._finish(("train", self.selected))

    def _set_filter(self, value):
        previous, shown = self.selected, dict(self._tween_now)
        self.filter = value
        self._refresh_list()
        if self.selected != previous:
            self._tween_now = shown   # tween from what was on screen before the list rebuilt
            self._start_tween()

    def _update_sort_label(self):
        by = P["sort.recent_short"] if self.sort_by == "recent" else P[f"sort.{self.sort_by}"]
        self.sort_label.configure(text=P["sort"].format(by=by) + "  ▾")

    def _sort_menu(self):
        menu = tk.Menu(self.root, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["card_hover"],
                       activeforeground=C["text"], selectcolor=C["accent"])
        choice = tk.StringVar(master=self.root, value=self.sort_by)
        for key in SORTS:
            menu.add_radiobutton(label=P[f"sort.{key}"], value=key, variable=choice,
                                 command=lambda k=key: self._set_sort(k))
        widget = self.sort_label
        menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def _set_sort(self, key):
        self.sort_by = key
        _save_pref(self.prefs_path, "progress_sort", key)
        self._update_sort_label()
        self._refresh_list()

    # ------------------------------------------------------------ detail
    def _on_detail_width(self, width):
        if width != self._detail_width:
            self._detail_width = width
            if self._render_job:
                self.root.after_cancel(self._render_job)
            self._render_job = self.root.after(30, self._render_detail)

    def _detail_data(self, key) -> Dict:
        if key not in self._details:
            self._details[key] = {
                "days": self.store.xp_by_training_day(key, 12),
                "quality": self.store.quality_split(key),
                "errors": self.store.top_errors(key, 3),
                "records": self.store.records(key),
            }
        return self._details[key]

    # ------------------------------------------------------------ value tween
    def _start_tween(self):
        """Animate every number, bar and ring from what is on screen now to the selected exercise."""
        self._stop_tween()
        self._tween_from, self._tween_now = self._tween_now, {}
        self._set_fine_timer(True)
        self._tween_t, self._tween_start, self._tween_frames = 0.0, time.perf_counter(), 0
        self._render_detail()
        self._schedule_tween_frame()

    def _schedule_tween_frame(self):
        # frames run on fixed deadlines, so render time does not stretch the frame interval
        self._tween_frames += 1
        deadline = self._tween_start + self._tween_frames * TWEEN_FRAME_MS / 1000
        delay = max(1, round((deadline - time.perf_counter()) * 1000))
        self._tween_job = self.root.after(delay, self._tween_frame)

    def _tween_frame(self):
        self._tween_job = None
        self._tween_t = min(1.0, (time.perf_counter() - self._tween_start) * 1000 / TWEEN_MS)
        self._render_detail(scroll_top=False)
        if self._tween_t < 1.0:
            self._schedule_tween_frame()
        else:
            self._set_fine_timer(False)

    def _stop_tween(self):
        if self._tween_job:
            self.root.after_cancel(self._tween_job)
            self._tween_job = None
        self._tween_t = 1.0
        self._set_fine_timer(False)

    def _set_fine_timer(self, on: bool):
        """1 ms timer resolution while animating; Windows' default ~16 ms tick makes after(16) take ~22 ms."""
        if sys.platform != "win32" or on == self._fine_timer:
            return
        try:
            import ctypes

            (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
            self._fine_timer = on
        except Exception:
            pass

    def _tw(self, name: str, target: float) -> float:
        """Value of `name` at this frame (ease-out cubic); values new on screen grow from 0."""
        begin = self._tween_from.get(name, 0.0)
        eased = 1 - (1 - self._tween_t) ** 3
        value = begin + (target - begin) * eased
        self._tween_now[name] = value
        return value

    def _render_detail(self, scroll_top: bool = True):
        self._render_job = None
        canvas = self.detail
        canvas.delete("all")
        d = self.registry.get(self.selected or "")
        if self._train_button is not None and (d is None or d.key != self._train_key):
            self._train_button.destroy()
            self._train_button = None
        width = self._detail_width or self.detail_area.content_width
        if d is None or width < 100:
            return
        canvas.configure(width=width)
        info = self.data[d.key]
        y = self._draw_header(canvas, d, info, width)
        y = self._draw_ladder(canvas, info, width, y + SECTION_GAP)
        if info["reps"]:
            extra = self._detail_data(d.key)
            y = self._draw_stats(canvas, info, width, y + SECTION_GAP)
            y = self._draw_xp_chart(canvas, extra["days"], width, y + SECTION_GAP)
            y = self._draw_quality(canvas, extra["quality"], width, y + SECTION_GAP)
            y = self._draw_errors(canvas, extra["errors"], width, y + SECTION_GAP)
            y = self._draw_records(canvas, d.key, extra["records"], width, y + SECTION_GAP)
        else:
            y += SECTION_GAP
            canvas.create_text(0, y, text=P["empty"], anchor="nw", font=self.f["body"], fill=C["muted"])
            y += 20
        canvas.configure(height=y + 4)
        if scroll_top:
            self.detail_area.canvas.yview_moveto(0)

    def _caption(self, canvas, y, text) -> int:
        canvas.create_text(0, y, text=text, anchor="nw", font=self.f["caption"], fill=C["muted"])
        return y + 22

    def _ring_photo(self, progress: float):
        if self._tween_t < 1.0:   # in motion: fine arc steps, cheaper supersampling, not cached
            self._photos["ring_live"] = ImageTk.PhotoImage(ring_image(progress, scale=2), master=self.root)
            return self._photos["ring_live"]
        key = ("ring", round(progress, 2))
        if key not in self._photos:
            self._photos[key] = ImageTk.PhotoImage(ring_image(key[1]), master=self.root)
        return self._photos[key]

    def _wrap_title(self, text: str, width: int) -> List[str]:
        """Greedy word wrap to at most 2 lines; the second is ellipsized."""
        font = self.f["title"]
        words, lines, current = text.split(), [], ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if font.measure(candidate) <= width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
        if len(lines) > 2:
            lines = [lines[0], " ".join(lines[1:])]
        return [_ellipsize(font, line, width) for line in lines]

    def _draw_header(self, canvas, d, info, width) -> int:
        level = info["level_info"]
        trained = info["reps"] > 0
        progress = self._tw("ring", level["progress"] if trained else 0.0)
        level_value = self._tw("level", level["level"])
        canvas.create_image(0, 0, anchor="nw", image=self._ring_photo(progress))
        canvas.create_text(RING / 2, RING / 2 - 6, text=str(round(level_value)), font=self.f["ring_level"],
                           fill=C["text"])
        canvas.create_text(RING / 2, RING / 2 + 20, text="LEVEL", font=self.f["caption_small"], fill=C["muted"])

        if self._train_button is None:   # kept across tween frames
            self._train_button = Button(canvas, P["train"], lambda: self._finish(("train", d.key)), kind="primary",
                                        height=36 if trained else 40, padx=18 if trained else 24, bg=C["card"])
            self._train_key = d.key
        canvas.create_window(width, 0, anchor="ne", window=self._train_button)

        x = RING + 18
        text_w = max(80, width - x - int(self._train_button["width"]) - 16)
        y = 2
        for line in self._wrap_title(d.name, text_w):
            canvas.create_text(x, y, text=line, anchor="nw", font=self.f["title"], fill=C["text"])
            y += self.f["title"].metrics("linespace")
        first = _parse_ts(info["first_ts"])
        kind = "custom" if is_custom(d.key) else "builtin"
        kind_text = (P[f"kind.{kind}"].format(date=format_date(first)) if first else P[f"kind.{kind}_new"])
        canvas.create_text(x, y + 2, text=_ellipsize(self.f["body"], kind_text, text_w), anchor="nw",
                           font=self.f["body"], fill=C["muted"])
        y += 26

        done, span = self._tw("level_xp", level["level_xp"]), self._tw("level_span", level["level_span"])
        canvas.create_text(x, y, anchor="nw", font=self.f["body"], fill=C["text"],
                           text=P["to_next"].format(done=format_int(done), total=format_int(span),
                                                    next=round(level_value) + 1))
        y += 20
        k = max(1, math.ceil((span - done) / progression.PERFECT_REP_XP))
        canvas.create_text(x, y, anchor="nw", font=self.f["body"], fill=C["muted"],
                           text=P["perfect_rep"] if k == 1 else P["perfect_reps"].format(k=k))
        y += 20
        return max(RING, y)

    def _draw_ladder(self, canvas, info, width, y) -> int:
        y = self._caption(canvas, y, P["ladder"])
        level = info["level_info"]
        x0, x1 = 8, width - 8
        top_level = RANK_STOPS[-1][0]

        def x_at(lvl):
            return x0 + (x1 - x0) * math.log(max(1.0, min(top_level, lvl))) / math.log(top_level)

        cy = y + 6
        _rounded_rect(canvas, x0, cy - 2, x1, cy + 2, 2, fill=C["border"], outline="")
        position = self._tw("ladder", level["level"] + (level["progress"] if info["reps"] else 0))
        fill_x = x_at(position)
        if fill_x > x0 + 2:
            _rounded_rect(canvas, x0, cy - 2, fill_x, cy + 2, 2, fill=C["accent"], outline="")
        next_marked = False
        for i, (min_level, rank) in enumerate(RANK_STOPS):
            x = x_at(min_level)
            reached = position >= min_level
            is_next = not reached and not next_marked
            next_marked = next_marked or is_next
            canvas.create_oval(x - 6, cy - 6, x + 6, cy + 6, fill=C["accent"] if reached else C["card"],
                               outline=C["accent"] if reached or is_next else C["border"], width=2 if is_next else 1)
            anchor, tx = ("nw", x - 6) if i == 0 else ("ne", x + 6) if i == len(RANK_STOPS) - 1 else ("n", x)
            canvas.create_text(tx, cy + 12, text=STRINGS["rank"][rank], anchor=anchor, font=self.f["small_bold"],
                               fill=C["text"] if reached else C["muted"])
            canvas.create_text(tx, cy + 28, text=P["rank_level"].format(n=min_level), anchor=anchor,
                               font=self.f["caption_small"], fill=C["muted"])
        y = cy + 50

        next_rank = next(((lvl, rank) for lvl, rank in RANK_STOPS if lvl > level["level"]), None)
        if next_rank:
            levels = next_rank[0] - level["level"]
            xp_left = format_int(self._tw("rank_xp_left", progression.xp_for_level(next_rank[0]) - info["xp"]))
            template = P["to_rank_one"] if levels == 1 else P["to_rank"]
            text = template.format(rank=STRINGS["rank"][next_rank[1]], levels=levels, xp=xp_left)
        else:
            text = P["max_rank"]
        canvas.create_text(0, y, text=text, anchor="nw", font=self.f["body"], fill=C["muted"])
        return y + 20

    def _draw_stats(self, canvas, info, width, y) -> int:
        gap, height = 8, 60
        tile_w = (width - 3 * gap) / 4
        last = _parse_ts(info["last_ts"])
        tiles = [
            (P["stat.reps"], format_int(self._tw("stat_reps", info["reps"])), ""),
            (P["stat.valid"], f"{round(self._tw('stat_valid_pct', 100 * info['valid'] / info['reps']))} %",
             f"({format_int(self._tw('stat_valid', info['valid']))})"),
            (P["stat.avg"], f"{round(self._tw('stat_avg', info['avg_score'] or 0))} {STRINGS['points']}", ""),
            (P["stat.last"], relative_day(last.date(), self.today) if last else "—", ""),
        ]
        for i, (caption, value, context) in enumerate(tiles):
            x = i * (tile_w + gap)
            _rounded_rect(canvas, x, y, x + tile_w, y + height, 10, fill=C["bg"], outline="")
            canvas.create_text(x + 12, y + 18, anchor="w", font=self.f["caption_small"], fill=C["muted"],
                               text=_ellipsize(self.f["caption_small"], caption, tile_w - 24))
            canvas.create_text(x + 12, y + 41, anchor="w", text=value, font=self.f["tile_value"], fill=C["text"])
            if context:
                canvas.create_text(x + 12 + self.f["tile_value"].measure(value) + 5, y + 42, anchor="w",
                                   text=context, font=self.f["small"], fill=C["muted"])
        return y + height

    # tooltips are disabled items, so they never steal the pointer from the bar under them
    def _show_tip(self, canvas, cx, bottom, text, width):
        canvas.delete("tip")
        font = self.f["small"]
        box_w, box_h = font.measure(text) + 18, 26
        x = max(0, min(width - box_w, cx - box_w / 2))
        _rounded_rect(canvas, x, bottom - box_h, x + box_w, bottom, 6, fill=C["card_hover"], outline=C["border"],
                      tags="tip", state="disabled")
        canvas.create_text(x + box_w / 2, bottom - box_h / 2, text=text, font=font, fill=C["text"], tags="tip",
                           state="disabled")

    def _draw_xp_chart(self, canvas, days, width, y) -> int:
        y = self._caption(canvas, y, P["chart.xp"])
        plot_h, label_room = 120, 22
        base = y + plot_h
        n = len(days)
        slot = min(width / max(1, n), 64)
        bar_w = max(4, min(28, slot - 8))
        peak = max(xp for _, xp, _, _ in days) or 1
        peak_index = max(range(n), key=lambda i: days[i][1])
        accent, hover = C["accent"], theme.lighten(C["accent"], 0.15)
        for i, (day_text, xp, reps, valid) in enumerate(days):
            cx = slot * i + slot / 2
            bx0, bx1 = cx - bar_w / 2, cx + bar_w / 2
            top = base - max(4, self._tw(f"bar{i}", xp / peak) * (plot_h - label_room))
            tag, fill_tag = f"bar{i}", f"bar{i}fill"
            canvas.create_rectangle(cx - slot / 2 + 1, y, cx + slot / 2 - 1, base, fill=C["card"], outline="",
                                    tags=(tag,))
            if base - top > 8:
                _rounded_rect(canvas, bx0, top, bx1, top + 8, 4, fill=accent, outline="", tags=(tag, fill_tag))
                canvas.create_rectangle(bx0, top + 4, bx1, base, fill=accent, outline="", tags=(tag, fill_tag))
            else:
                canvas.create_rectangle(bx0, top, bx1, base, fill=accent, outline="", tags=(tag, fill_tag))
            day = date.fromisoformat(day_text)
            canvas.create_text(cx, base + 12, text=format_date(day, with_year=False), font=self.f["small"],
                               fill=C["muted"])
            if i == peak_index:
                canvas.create_text(cx, top - 4, text=f"{format_int(self._tw('peak_xp', xp))} XP", anchor="s", font=self.f["small_bold"],
                                   fill=C["text"])
            tip = P["tooltip.day"].format(date=format_date(day), xp=format_int(xp), reps=format_int(reps),
                                          valid=format_int(valid))

            def enter(_e, ft=fill_tag, text=tip, x=cx, t=top - (22 if i == peak_index else 6)):
                canvas.itemconfigure(ft, fill=hover)
                self._show_tip(canvas, x, t, text, width)

            def leave(_e, ft=fill_tag):
                canvas.itemconfigure(ft, fill=accent)
                canvas.delete("tip")

            canvas.tag_bind(tag, "<Enter>", enter)
            canvas.tag_bind(tag, "<Leave>", leave)
        canvas.create_line(0, base, width, base, fill=C["border"])
        y = base + 24
        if n == 1:
            canvas.create_text(0, y, text=P["chart.single_day"], anchor="nw", font=self.f["small"], fill=C["muted"])
            y += 18
        return y

    def _draw_quality(self, canvas, quality, width, y) -> int:
        y = self._caption(canvas, y, P["quality"])
        total = sum(quality.get(label, 0) for label, _ in QUALITY) or 1
        parts = [(label, color, quality.get(label, 0), self._tw(f"q_{label}", quality.get(label, 0) / total))
                 for label, color in QUALITY]
        present = [p for p in parts if p[3] > 0.001]
        available = width - 2 * (len(present) - 1)
        x, h, r = 0.0, 12, 6
        for i, (label, color, count, share) in enumerate(present):
            seg_w = available * share
            x0, x1 = x, x + seg_w
            tag = f"q_{label}"
            first, last = i == 0, i == len(present) - 1
            if (first or last) and seg_w > 2 * r:
                _rounded_rect(canvas, x0, y, x1, y + h, r, fill=color, outline="", tags=tag)
                if not last:
                    canvas.create_rectangle(x1 - r, y, x1, y + h, fill=color, outline="", tags=tag)
                if not first:
                    canvas.create_rectangle(x0, y, x0 + r, y + h, fill=color, outline="", tags=tag)
            else:
                canvas.create_rectangle(x0, y, x1, y + h, fill=color, outline="", tags=tag)
            tip = P["tooltip.quality"].format(label=STRINGS["rep_label"][label], n=count,
                                              pct=round(100 * count / total))
            canvas.tag_bind(tag, "<Enter>", lambda e, t=tip, cx=(x0 + x1) / 2: self._show_tip(canvas, cx, y - 6, t,
                                                                                               width))
            canvas.tag_bind(tag, "<Leave>", lambda e: canvas.delete("tip"))
            x = x1 + 2

        # legend: always shown, never colour alone
        y += h + 12
        x = 0
        for label, color, count, share in parts:
            name = STRINGS["rep_label"][label]
            numbers = f"{format_int(self._tw(f'q_{label}_n', count))} ({round(100 * share)} %)"
            item_w = 14 + self.f["small_bold"].measure(name) + 5 + self.f["small"].measure(numbers) + 18
            if x > 0 and x + item_w > width:
                x, y = 0, y + 20
            canvas.create_oval(x, y + 4, x + 8, y + 12, fill=color, outline="")
            canvas.create_text(x + 14, y + 8, text=name, anchor="w", font=self.f["small_bold"], fill=C["text"])
            nx = x + 14 + self.f["small_bold"].measure(name) + 5
            canvas.create_text(nx, y + 8, text=numbers, anchor="w", font=self.f["small"], fill=C["muted"])
            x += item_w
        return y + 18

    def _draw_errors(self, canvas, errors, width, y) -> int:
        y = self._caption(canvas, y, P["errors"])
        if not errors:
            canvas.create_text(0, y, text=P["no_errors"].replace("👏", "").rstrip(), anchor="nw",
                               font=self.f["body"], fill=C["muted"])
            clap = self._photos.get("clap") or _emoji_photo("👏", 14)
            if clap is not None:
                self._photos["clap"] = clap
                text_w = self.f["body"].measure(P["no_errors"].replace("👏", "").rstrip())
                canvas.create_image(text_w + 4, y + 10, anchor="w", image=clap)
            return y + 22
        label_w = min(200, int(width * 0.42))
        pct_w = 44
        for i, (code, _count, share) in enumerate(errors):
            share = self._tw(f"err{i}", share)
            text = _ellipsize(self.f["body"], error_label(code), label_w - 8)
            canvas.create_text(0, y + 9, text=text, anchor="w", font=self.f["body"], fill=C["text"])
            self._bar(canvas, label_w + 4, y + 6, width - pct_w, share, color=C["muted"])
            canvas.create_text(width, y + 9, text=f"{round(share * 100)} %", anchor="e", font=self.f["small"],
                               fill=C["muted"])
            y += 26
        return y - 4

    def _draw_records(self, canvas, key, records, width, y) -> int:
        y = self._caption(canvas, y, P["records"])
        depth_kind = "best_range" if is_custom(key) else "deepest"
        kinds = ("most_reps", depth_kind, "best_avg", "perfect_run")
        col_w, cell_h = (width - 16) / 2, 60
        for i, kind in enumerate(kinds):
            x, cy = (i % 2) * (col_w + 16), y + (i // 2) * cell_h
            canvas.create_text(x, cy, anchor="nw", font=self.f["small"], fill=C["muted"],
                               text=_ellipsize(self.f["small"], record_caption(kind, key), col_w))
            record = records.get(kind)
            if record:
                value, ts = record
                value = self._tw(f"rec_{kind}", value)
                parsed = _parse_ts(ts)
                note = format_date(parsed, with_year=False) if parsed else ""
            else:
                value, note = None, P["best_avg_hint"].format(n=progression.BEST_AVG_MIN_REPS) \
                    if kind == "best_avg" else ""
            canvas.create_text(x, cy + 17, anchor="nw", font=self.f["record_value"], fill=C["text"],
                               text=self._record_value(kind, value))
            if note:
                canvas.create_text(x, cy + 40, anchor="nw", font=self.f["small"], fill=C["muted"],
                                   text=_ellipsize(self.f["small"], note, col_w))
        return y + 2 * cell_h - 4

    @staticmethod
    def _record_value(kind, value) -> str:
        if value is None:
            return P["no_record"]
        if kind == "deepest":
            return f"{round(value)}°"
        if kind == "best_range":
            return f"{round(value * 100)} %"
        if kind == "best_avg":
            return f"{round(value)} {STRINGS['points']}"
        return format_int(value)


def run_progress(store, registry, selected: Optional[str] = None):
    """Blocks until closed. Returns ("train", key) or None (back to the launcher)."""
    return ProgressWindow(store, registry, selected).run()
