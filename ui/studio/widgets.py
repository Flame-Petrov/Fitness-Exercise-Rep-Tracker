"""
Canvas-drawn, token-based widgets for the Exercise Studio and the library
(spec §4): buttons, segmented control, chips, cards, progress bar, dialogs.
"""
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, List, Optional, Sequence, Tuple

from ui import theme
from ui.tk_common import _apply_dark_title_bar, _rounded_rect, enable_keyboard_nav

FONTS = theme.STUDIO_FONTS
_font_cache = {}


def font(name: str) -> tkfont.Font:
    # Font objects belong to one Tk interpreter; the launcher, Studio and library each have their own root.
    key = (name, id(tk._default_root))
    if key not in _font_cache:
        _font_cache[key] = tkfont.Font(font=FONTS[name])
    return _font_cache[key]


def label(parent, text="", font_name="body", fg=theme.STUDIO_TEXT, bg=None, wrap=None, **kw):
    return tk.Label(parent, text=text, font=FONTS[font_name], fg=fg, bg=bg or parent["bg"],
                    wraplength=wrap or 0, justify="left", anchor="w", **kw)


class Button(tk.Canvas):
    """primary | secondary | ghost | destructive; hover lightens 6 %, focus = 2 px accent ring."""

    def __init__(self, parent, text: str, command: Optional[Callable] = None, kind: str = "primary",
                 height: int = 40, width: Optional[int] = None, padx: int = 20, font_name: str = "label",
                 bg: Optional[str] = None):
        self._bg = bg or parent["bg"]
        self._font = font(font_name)
        self._text, self._kind, self._padx, self._fixed_width = text, kind, padx, width
        self._command = command
        self._enabled, self._hover, self._focus = True, False, False
        super().__init__(parent, width=self._measure(), height=height, bg=self._bg,
                         highlightthickness=0, cursor="hand2", takefocus=1)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.bind("<Return>", self._on_click)
        self.bind("<KP_Enter>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<Configure>", lambda e: self._draw())
        self._draw()

    def _measure(self) -> int:
        return self._fixed_width or self._font.measure(self._text) + 2 * self._padx

    def set_text(self, text: str):
        self._text = text
        self.configure(width=self._measure())
        self._draw()

    def set_command(self, command: Callable):
        self._command = command

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _set_hover(self, value):
        self._hover = value
        self._draw()

    def _set_focus(self, value):
        self._focus = value
        self._draw()

    def _on_click(self, _event=None):
        if self._enabled and self._command:
            self._command()
        return "break"   # a dialog's own <Return> must not fire as well

    def _colors(self) -> Tuple[Optional[str], Optional[str], str]:
        """(fill, border, text)"""
        if not self._enabled:
            if self._kind == "primary":
                return theme.LINE, None, theme.STUDIO_MUTED
            return None, theme.LINE if self._kind != "ghost" else None, theme.blend_hex(theme.STUDIO_MUTED, self._bg, 0.6)
        if self._kind == "primary":
            fill = theme.lighten(theme.STUDIO_ACCENT) if self._hover else theme.STUDIO_ACCENT
            return fill, None, theme.APP_BG
        if self._kind == "secondary":
            return (theme.lighten(self._bg) if self._hover else None), theme.LINE, theme.STUDIO_TEXT
        if self._kind == "destructive":
            return (theme.lighten(self._bg) if self._hover else None), \
                theme.blend_hex(theme.INVALID, self._bg, 0.5), theme.INVALID
        return None, None, theme.STUDIO_TEXT if self._hover else theme.STUDIO_MUTED   # ghost

    def _draw(self):
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        fill, border, text_color = self._colors()
        if fill or border:
            _rounded_rect(self, 2, 2, w - 2, h - 2, 8, fill=fill or self._bg,
                          outline=border or fill, width=1)
        if self._focus and self._enabled:
            _rounded_rect(self, 1, 1, w - 1, h - 1, 9, fill="", outline=theme.STUDIO_ACCENT, width=2)
        self.create_text(w / 2, h / 2, text=self._text, font=self._font, fill=text_color)


class SegmentedControl(tk.Canvas):
    def __init__(self, parent, options: Sequence[Tuple[str, str]], value: str,
                 command: Optional[Callable[[str], None]] = None, height: int = 32,
                 segment_width: Optional[int] = None, bg: Optional[str] = None):
        self._choices, self._value, self._command = list(options), value, command
        self._bg = bg or parent["bg"]
        f = font("label")
        self._seg_w = segment_width or max(f.measure(label_) for _, label_ in options) + 28
        self._focus = False
        super().__init__(parent, width=self._seg_w * len(options) + 2, height=height, bg=self._bg,
                         highlightthickness=0, cursor="hand2", takefocus=1)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Left>", lambda e: self.step(-1))
        self.bind("<Right>", lambda e: self.step(1))
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self._draw()

    def _set_focus(self, value):
        self._focus = value
        self._draw()

    def step(self, delta: int):
        """Left / Right: select the neighbouring segment."""
        values = [value for value, _ in self._choices]
        index = max(0, min(len(values) - 1, values.index(self._value) + delta))
        self._select(values[index])
        return "break"

    def set(self, value: str):
        self._value = value
        self._draw()

    def get(self) -> str:
        return self._value

    def _on_click(self, event):
        index = min(len(self._choices) - 1, max(0, int((event.x - 1) // self._seg_w)))
        self._select(self._choices[index][0])

    def _select(self, value: str):
        if value != self._value:
            self._value = value
            self._draw()
            if self._command:
                self._command(value)

    def _draw(self):
        self.delete("all")
        h = int(self["height"])
        w = self._seg_w * len(self._choices) + 2
        _rounded_rect(self, 1, 1, w - 1, h - 1, 8, fill=self._bg,
                      outline=theme.STUDIO_ACCENT if self._focus else theme.LINE, width=2 if self._focus else 1)
        for i, (value, text) in enumerate(self._choices):
            x0 = 1 + i * self._seg_w
            selected = value == self._value
            if selected:
                _rounded_rect(self, x0 + 3, 4, x0 + self._seg_w - 3, h - 4, 6, fill=theme.PANEL_HOVER, outline="")
            self.create_text(x0 + self._seg_w / 2, h / 2, text=text, font=font("label"),
                             fill=theme.STUDIO_TEXT if selected else theme.STUDIO_MUTED)


class Chip(tk.Canvas):
    """Joint chip: used by the model (accent + "AI" dot), excluded (struck through) or neutral."""

    def __init__(self, parent, text: str, command: Callable[[], None], bg: Optional[str] = None):
        self._text, self._command = text, command
        self._bg = bg or parent["bg"]
        self.ai_used = False
        self.excluded = False
        f = font("label")
        super().__init__(parent, width=f.measure(text) + 34, height=30, bg=self._bg,
                         highlightthickness=0, cursor="hand2")
        self.bind("<ButtonRelease-1>", lambda e: self._command())
        self._draw()

    def set_state(self, ai_used: bool, excluded: bool):
        self.ai_used, self.excluded = ai_used, excluded
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        if self.excluded:
            fill, border, color = self._bg, theme.LINE, theme.STUDIO_MUTED
        elif self.ai_used:
            fill = theme.blend_hex(theme.STUDIO_ACCENT, self._bg, 0.15)
            border, color = theme.STUDIO_ACCENT, theme.STUDIO_TEXT
        else:
            fill, border, color = self._bg, theme.LINE, theme.STUDIO_TEXT
        _rounded_rect(self, 1, 2, w - 1, h - 2, 13, fill=fill, outline=border, width=1)
        text_x = w / 2 + (5 if self.ai_used and not self.excluded else 0)
        self.create_text(text_x, h / 2, text=self._text, font=font("label"), fill=color)
        if self.ai_used and not self.excluded:
            self.create_oval(10, h / 2 - 3, 16, h / 2 + 3, fill=theme.STUDIO_ACCENT, outline="")
        if self.excluded:
            tw = font("label").measure(self._text)
            self.create_line(w / 2 - tw / 2, h / 2, w / 2 + tw / 2, h / 2, fill=theme.STUDIO_MUTED, width=1)


class Card(tk.Canvas):
    """A rounded panel holding normal Tk widgets in `.body` (fills the parent's width)."""

    def __init__(self, parent, fill: str = theme.PANEL, border: str = theme.LINE, radius: int = 14,
                 padding: int = 14):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, height=10)
        self._fill, self._border, self._radius, self._pad = fill, border, radius, padding
        self.body = tk.Frame(self, bg=fill)
        self._body_item = self.create_window(padding, padding, anchor="nw", window=self.body)
        self._sync_job = None
        self.bind("<Configure>", self._on_resize)
        self.bind("<Destroy>", self._on_destroy)
        self._sync_height()

    def _on_destroy(self, event):
        if event.widget is self and self._sync_job is not None:
            try:
                self.after_cancel(self._sync_job)
            except tk.TclError:
                pass
            self._sync_job = None

    def _on_resize(self, event):
        self.itemconfigure(self._body_item, width=max(10, event.width - 2 * self._pad))
        self._redraw()

    def _sync_height(self):
        # Tk unmaps canvas windows outside the visible area, so size from the body's
        # requested height (not its <Configure>), and keep following content changes.
        try:
            if not self.winfo_exists():
                return
            height = self.body.winfo_reqheight() + 2 * self._pad
            if int(self["height"]) != height:
                self.configure(height=height)
                self._redraw()
            self._sync_job = self.after(200, self._sync_height)
        except tk.TclError:   # window closed
            return

    def _redraw(self):
        self.delete("bg")
        w, h = self.winfo_width(), int(self["height"])
        if w > 2:
            item = _rounded_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=self._fill,
                                 outline=self._border, width=1, tags="bg")
            self.tag_lower(item)


class ProgressBar(tk.Canvas):
    def __init__(self, parent, height: int = 6, color: str = theme.STUDIO_ACCENT):
        super().__init__(parent, height=height, bg=parent["bg"], highlightthickness=0)
        self._value, self._color = 0.0, color
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, value: float):
        self._value = max(0.0, min(1.0, value))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), int(self["height"])
        _rounded_rect(self, 0, 0, w, h, h / 2, fill=theme.LINE, outline="")
        if self._value > 0:
            _rounded_rect(self, 0, 0, max(h, w * self._value), h, h / 2, fill=self._color, outline="")


class StatusIcon(tk.Canvas):
    """ok (check) | warn (!) | error (×) disc, 18 px."""
    COLORS = {"ok": theme.STUDIO_ACCENT, "warn": theme.WARN, "error": theme.INVALID, "info": theme.MARK_START}

    def __init__(self, parent, kind: str = "ok", size: int = 18):
        super().__init__(parent, width=size, height=size, bg=parent["bg"], highlightthickness=0)
        self.size = size
        self.set(kind)

    def set(self, kind: str):
        self.delete("all")
        s = self.size
        self.create_oval(1, 1, s - 1, s - 1, fill=self.COLORS.get(kind, theme.STUDIO_MUTED), outline="")
        ink = theme.APP_BG
        if kind == "ok":
            self.create_line(s * .28, s * .52, s * .44, s * .68, s * .74, s * .36, fill=ink, width=2, capstyle="round")
        elif kind in ("warn", "info"):
            self.create_line(s / 2, s * .25, s / 2, s * .58, fill=ink, width=2, capstyle="round")
            self.create_oval(s / 2 - 1.3, s * .7, s / 2 + 1.3, s * .78, fill=ink, outline="")
        else:
            self.create_line(s * .33, s * .33, s * .67, s * .67, fill=ink, width=2, capstyle="round")
            self.create_line(s * .67, s * .33, s * .33, s * .67, fill=ink, width=2, capstyle="round")


class ScrollPanel(tk.Frame):
    """Vertically scrollable area (mouse wheel) for the step side panels; content goes in `.inner`."""

    def __init__(self, parent, bg: str):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")

    def _on_wheel(self, event):
        if not self.winfo_exists():
            return
        # only the innermost ScrollPanel under the pointer scrolls (the rep list sits inside the side panel)
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None and not isinstance(widget, ScrollPanel):
            widget = widget.master
        if widget is self and self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120) * 2, "units")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)

    def see_widget(self, widget):
        """Scroll so a (keyboard-focused) descendant is fully visible."""
        total, view = self.inner.winfo_height(), self.canvas.winfo_height()
        if total <= view:
            return
        top = widget.winfo_rooty() - self.inner.winfo_rooty()
        bottom = top + widget.winfo_height()
        shown = self.canvas.canvasy(0)
        if top < shown:
            self.canvas.yview_moveto(max(0, top - 8) / total)
        elif bottom > shown + view:
            self.canvas.yview_moveto(min(total - view, bottom + 8 - view) / total)


def ask_choice(root, title: str, body: str, buttons: Sequence[Tuple[str, str, str]]) -> Optional[str]:
    """
    Small modal dialog styled like the app. buttons: (value, label, kind), rightmost
    is the default. Returns the chosen value (None when closed).
    """
    dialog = tk.Toplevel(root)
    dialog.title(title)
    dialog.configure(bg=theme.APP_BG)
    dialog.resizable(False, False)
    dialog.transient(root)
    result: List[Optional[str]] = [None]

    frame = tk.Frame(dialog, bg=theme.APP_BG, padx=24, pady=20)
    frame.pack(fill="both", expand=True)
    label(frame, title, "subtitle").pack(anchor="w")
    label(frame, body, "body", fg=theme.STUDIO_MUTED, wrap=380).pack(anchor="w", pady=(6, 18))
    row = tk.Frame(frame, bg=theme.APP_BG)
    row.pack(anchor="e")

    def choose(value):
        result[0] = value
        dialog.destroy()

    default = None
    for i, (value, text, kind) in enumerate(buttons):
        default = Button(row, text, lambda v=value: choose(v), kind=kind, height=36, padx=16)
        default.pack(side="left", padx=(0 if i == 0 else 8, 0))
    dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    enable_keyboard_nav(dialog)

    dialog.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 3
    dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
    _apply_dark_title_bar(dialog)
    dialog.grab_set()
    dialog.focus_set()
    if default is not None:
        default.focus_set()   # Enter / Space = the default (rightmost) button
    root.wait_window(dialog)
    return result[0]


def ask_text(root, title: str, fields: Sequence[Tuple[str, str]], save_text: str, cancel_text: str,
             validate: Optional[Callable[[List[str]], Optional[str]]] = None) -> Optional[List[str]]:
    """Modal form with text fields [(label, initial)]; validate returns an error message or None."""
    dialog = tk.Toplevel(root)
    dialog.title(title)
    dialog.configure(bg=theme.APP_BG)
    dialog.resizable(False, False)
    dialog.transient(root)
    result: List[Optional[List[str]]] = [None]

    frame = tk.Frame(dialog, bg=theme.APP_BG, padx=24, pady=20)
    frame.pack(fill="both", expand=True)
    label(frame, title, "subtitle").pack(anchor="w", pady=(0, 12))
    variables, entries = [], []
    for caption, initial in fields:
        label(frame, caption, "label", fg=theme.STUDIO_MUTED).pack(anchor="w")
        var = tk.StringVar(value=initial)
        entry = entry_widget(frame, var, width=36)
        entry.pack(anchor="w", fill="x", pady=(4, 12))
        variables.append(var)
        entries.append(entry)
    error = label(frame, "", "body_small", fg=theme.INVALID)
    error.pack(anchor="w")
    row = tk.Frame(frame, bg=theme.APP_BG)
    row.pack(anchor="e", pady=(10, 0))

    def save():
        values = [v.get() for v in variables]
        message = validate(values) if validate else None
        if message:
            error.configure(text=message)
            return
        result[0] = values
        dialog.destroy()

    Button(row, cancel_text, dialog.destroy, kind="secondary", height=36, padx=16).pack(side="left")
    Button(row, save_text, save, kind="primary", height=36, padx=16).pack(side="left", padx=(8, 0))
    dialog.bind("<Return>", lambda e: save())
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    enable_keyboard_nav(dialog)
    dialog.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 3
    dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
    _apply_dark_title_bar(dialog)
    dialog.grab_set()
    if entries:
        entries[0].focus_set()
        entries[0].select_range(0, "end")
    root.wait_window(dialog)
    return result[0]


def entry_widget(parent, variable: tk.StringVar, width: int = 30) -> tk.Entry:
    entry = tk.Entry(parent, textvariable=variable, width=width, font=FONTS["body"],
                     bg=theme.PANEL, fg=theme.STUDIO_TEXT, insertbackground=theme.STUDIO_TEXT,
                     relief="flat", highlightthickness=1, highlightbackground=theme.LINE,
                     highlightcolor=theme.STUDIO_ACCENT)
    entry.configure(disabledbackground=theme.PANEL)
    return entry


class Slider(tk.Canvas):
    """Horizontal slider: accent fill up to the knob; `on_release(value)` fires when the drag ends."""

    def __init__(self, parent, from_: float, to: float, value: float, on_release: Callable[[float], None],
                 width: int = 300, height: int = 26, bg: Optional[str] = None):
        super().__init__(parent, width=width, height=height, bg=bg or parent["bg"], highlightthickness=0,
                         cursor="hand2")
        self._from, self._to, self._on_release = from_, max(to, from_ + 1e-6), on_release
        self.value = min(self._to, max(self._from, value))
        self.bind("<ButtonPress-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda e: self._on_release(self.value))
        self.bind("<Configure>", lambda e: self._draw())
        self._draw()

    def _x_range(self):
        return 9, max(10, int(self["width"]) - 9)

    def _on_drag(self, event):
        x0, x1 = self._x_range()
        t = min(1.0, max(0.0, (event.x - x0) / (x1 - x0)))
        self.value = round(self._from + t * (self._to - self._from), 3)
        self._draw()

    def _draw(self):
        self.delete("all")
        x0, x1 = self._x_range()
        cy = int(self["height"]) / 2
        t = (self.value - self._from) / (self._to - self._from)
        xk = x0 + t * (x1 - x0)
        self.create_line(x0, cy, x1, cy, fill=theme.LINE, width=4, capstyle="round")
        self.create_line(x0, cy, xk, cy, fill=theme.STUDIO_ACCENT, width=4, capstyle="round")
        self.create_oval(xk - 8, cy - 8, xk + 8, cy + 8, fill=theme.STUDIO_TEXT, outline=theme.APP_BG, width=2)
