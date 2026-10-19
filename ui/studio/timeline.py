"""
Canvas timeline reused by steps 2–5 (spec §5.1): ruler, filmstrip, playhead,
trim layer, motion curve, rep track with draggable start/peak/end handles and
the detected-reps track of the test step. All state lives in StudioState; the
timeline asks StudioWindow to change it.
"""
import math
import tkinter as tk
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageTk

from ui import theme
from ui.studio.widgets import FONTS

PAD_X = 12
THUMB_W, THUMB_H = 78, 44
RULER_TOP, RULER_H = 2, 18
FILM_TOP = RULER_TOP + RULER_H
CURVE_TOP = FILM_TOP + THUMB_H + 4
CURVE_H = 48
TRACK_TOP = CURVE_TOP + CURVE_H + 4
TRACK_H = 26
DETECT_TOP = TRACK_TOP + TRACK_H + 6
DETECT_H = 8
HANDLE_HIT = 7

HEIGHTS = {"trim": FILM_TOP + THUMB_H + 8, "mark": TRACK_TOP + TRACK_H + 8, "test": DETECT_TOP + DETECT_H + 8}


class Timeline(tk.Canvas):
    def __init__(self, parent, studio):
        super().__init__(parent, bg=theme.PANEL, highlightthickness=0, height=HEIGHTS["trim"])
        self.studio = studio
        self.mode = "trim"
        self.view_start = 0
        self.view_frames: Optional[int] = None      # None = fit all
        self.curve: Optional[np.ndarray] = None
        self.thresholds: Optional[Tuple[float, float]] = None
        self.detected: List[Tuple[int, int]] = []
        self.flagged: set = set()
        self.selection: Optional[Tuple[int, int]] = None   # trim: range picked with Shift+drag
        self._thumbs: Dict[Tuple[int, int, int], ImageTk.PhotoImage] = {}
        self._drag = None
        self._hover_guide: Optional[int] = None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<Button-3>", self._on_right)
        self.bind("<Motion>", self._on_motion)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Control-MouseWheel>", self._on_ctrl_wheel)

    # ------------------------------------------------------------ geometry
    def set_mode(self, mode: str):
        self.mode = mode
        self.configure(height=HEIGHTS[mode])
        self.view_start, self.view_frames = 0, None
        self.selection = None
        self.redraw()

    @property
    def total(self) -> int:
        return max(1, self.studio.timeline_frame_count())

    @property
    def visible(self) -> int:
        return self.total if self.view_frames is None else max(2, min(self.view_frames, self.total))

    def _usable_width(self) -> float:
        return max(10.0, self.winfo_width() - 2 * PAD_X)

    def frame_to_x(self, frame: float) -> float:
        return PAD_X + (frame - self.view_start) * self._usable_width() / self.visible

    def x_to_frame(self, x: float) -> int:
        frame = self.view_start + (x - PAD_X) * self.visible / self._usable_width()
        return int(max(0, min(self.total - 1, round(frame))))

    def zoom(self, factor: float, anchor: Optional[int] = None):
        fps = self.studio.timeline_fps()
        anchor = self.studio.playhead if anchor is None else anchor
        new_visible = int(max(3 * fps, min(self.total, self.visible * factor)))
        self.view_frames = None if new_visible >= self.total else new_visible
        self.view_start = int(max(0, min(self.total - self.visible, anchor - self.visible / 2)))
        self.redraw()

    def ensure_visible(self, frame: int):
        if self.view_frames is None:
            return
        if not (self.view_start <= frame < self.view_start + self.visible):
            self.view_start = int(max(0, min(self.total - self.visible, frame - self.visible / 2)))

    # ------------------------------------------------------------ drawing
    def redraw(self):
        self.delete("all")
        if self.winfo_width() < 20:
            return
        self._draw_ruler()
        self._draw_filmstrip()
        if self.mode == "trim":
            self._draw_trim_layer()
        else:
            self._draw_curve()
            self._draw_reps()
            if self.mode == "test":
                self._draw_detected()
        self._draw_playhead()

    def _draw_ruler(self):
        fps = self.studio.timeline_fps()
        seconds_visible = self.visible / fps
        major = 1 if seconds_visible <= 8 else 5
        first = int(self.view_start / fps)
        last = int((self.view_start + self.visible) / fps) + 1
        for s in range(first, last + 1):
            x = self.frame_to_x(s * fps)
            if x < PAD_X - 1 or x > self.winfo_width() - PAD_X + 1:
                continue
            is_major = s % major == 0
            self.create_line(x, RULER_TOP + (6 if is_major else 11), x, RULER_TOP + RULER_H,
                             fill=theme.STUDIO_MUTED if is_major else theme.LINE)
            if is_major:
                self.create_text(x + 3, RULER_TOP + 1, text=f"{s}s", anchor="nw",
                                 font=FONTS["body_small"], fill=theme.STUDIO_MUTED)

    def _thumb(self, frame: int) -> Optional[ImageTk.PhotoImage]:
        cache = self.studio.timeline_cache()
        if cache is None or frame >= cache.ready:
            return None
        key = (id(cache), frame, THUMB_W)
        if key not in self._thumbs:
            img = cache.get(frame)
            if img is None:
                return None
            h, w = img.shape[:2]
            scale = max(THUMB_W / w, THUMB_H / h)
            img = cv2.resize(img, (max(THUMB_W, int(w * scale)), max(THUMB_H, int(h * scale))), interpolation=cv2.INTER_AREA)
            y0 = (img.shape[0] - THUMB_H) // 2
            x0 = (img.shape[1] - THUMB_W) // 2
            img = img[y0:y0 + THUMB_H, x0:x0 + THUMB_W]
            if len(self._thumbs) > 400:
                self._thumbs.clear()
            self._thumbs[key] = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        return self._thumbs[key]

    def _draw_filmstrip(self):
        width = self._usable_width()
        slots = max(1, int(math.ceil(width / THUMB_W)))
        self.create_rectangle(PAD_X, FILM_TOP, PAD_X + width, FILM_TOP + THUMB_H, fill=theme.APP_BG, outline="")
        for j in range(slots):
            frame = int(self.view_start + (j + 0.5) * self.visible / slots)
            photo = self._thumb(min(frame, self.total - 1))
            if photo is not None:
                self.create_image(PAD_X + j * THUMB_W, FILM_TOP, anchor="nw", image=photo)
        # the filmstrip may overshoot the usable width: mask the overflow
        self.create_rectangle(PAD_X + width, FILM_TOP, self.winfo_width(), FILM_TOP + THUMB_H,
                              fill=theme.PANEL, outline="")
        progress = self.studio.timeline_processing_head()
        if progress is not None:   # step 3: analysed part of the clip
            self.create_rectangle(PAD_X, FILM_TOP + THUMB_H - 4, self.frame_to_x(progress), FILM_TOP + THUMB_H,
                                  fill=theme.STUDIO_ACCENT, outline="")

    def _draw_trim_layer(self):
        edit = self.studio.state.edit
        if edit is None:
            return
        top, bottom = FILM_TOP, FILM_TOP + THUMB_H
        x_in, x_out = self.frame_to_x(edit.in_frame), self.frame_to_x(edit.out_frame + 1)
        for x0, x1 in ((PAD_X, x_in), (x_out, PAD_X + self._usable_width())):
            if x1 > x0:
                self.create_rectangle(x0, top, x1, bottom, fill="#000000", stipple="gray75", outline="")
        for i, (a, b) in enumerate(edit.cuts):
            x0, x1 = self.frame_to_x(a), self.frame_to_x(b + 1)
            self.create_rectangle(x0, top, x1, bottom, fill=theme.INVALID, stipple="gray25", outline=theme.INVALID)
            self.create_text(x1 - 8, top + 8, text="✕", font=FONTS["label"], fill=theme.STUDIO_TEXT,
                             tags=(f"restore:{i}",))
        if self.selection:
            a, b = sorted(self.selection)
            self.create_rectangle(self.frame_to_x(a), top, self.frame_to_x(b + 1), bottom,
                                  outline=theme.STUDIO_TEXT, width=2, dash=(4, 3))
        for x, side in ((x_in, "in"), (x_out, "out")):
            arm = 6 if side == "in" else -6
            self.create_line(x + arm, top, x, top, x, bottom, x + arm, bottom, fill=theme.STUDIO_ACCENT, width=4)

    def _draw_curve(self):
        if self.curve is None or len(self.curve) == 0:
            return
        top, h = CURVE_TOP, CURVE_H

        def y_of(value):
            return top + h - 4 - max(-0.1, min(1.15, value)) / 1.15 * (h - 8)

        start = max(0, self.view_start)
        end = min(len(self.curve), self.view_start + self.visible)
        step = max(1, int((end - start) / max(1, self._usable_width() / 2)))
        frames = list(range(start, end, step)) + [end - 1]
        points = []
        for f in frames:
            points += [self.frame_to_x(f), y_of(float(self.curve[f]))]
        if len(points) >= 4:
            base = y_of(0.0)
            area = [points[0], base] + points + [points[-2], base]
            self.create_polygon(area, fill=theme.blend_hex(theme.STUDIO_ACCENT, theme.PANEL, 0.1), outline="")
            self.create_line(points, fill=theme.STUDIO_TEXT, width=1.5)
        if self.thresholds:
            peak, ret = self.thresholds
            x0, x1 = PAD_X, PAD_X + self._usable_width()
            self.create_line(x0, y_of(peak), x1, y_of(peak), fill=theme.STUDIO_ACCENT, dash=(6, 4))
            self.create_line(x0, y_of(ret), x1, y_of(ret), fill=theme.MARK_START, dash=(6, 4))
        if self._hover_guide is not None:
            x = self.frame_to_x(self._hover_guide)
            self.create_line(x, FILM_TOP, x, CURVE_TOP + CURVE_H, fill=theme.STUDIO_ACCENT)

    def _draw_reps(self):
        marks = self.studio.state.marks
        selected = self.studio.selected_rep
        top, bottom = TRACK_TOP, TRACK_TOP + TRACK_H
        for i, m in enumerate(marks):
            x0, x1 = self.frame_to_x(m.start), self.frame_to_x(m.end + 1)
            if x1 < 0 or x0 > self.winfo_width():
                continue
            if not m.valid:
                self.create_rectangle(x0, top, x1, bottom, fill=theme.INVALID, stipple="gray25",
                                      outline=theme.blend_hex(theme.INVALID, theme.PANEL, 0.6))
            elif m.source == "ai":
                self.create_rectangle(x0, top, x1, bottom, fill=theme.PANEL_HOVER, outline=theme.AI_PROPOSAL,
                                      width=1.5, dash=(4, 3))
            else:
                self.create_rectangle(x0, top, x1, bottom, fill=theme.PANEL_HOVER, outline=theme.LINE)
            if i == selected:
                self.create_rectangle(x0, top, x1, bottom, outline=theme.STUDIO_TEXT, width=2)
            if m.source == "ai" and m.valid and x1 - x0 > 28:
                self.create_text(x0 + 4, top + 2, text="AI", anchor="nw", font=FONTS["badge"], fill=theme.AI_PROPOSAL)
            if x1 - x0 > 40:
                self.create_text((x0 + x1) / 2, (top + bottom) / 2 + 1,
                                 text="✗" if not m.valid else str(i + 1), font=FONTS["label"],
                                 fill=theme.STUDIO_TEXT if m.valid else theme.INVALID)
            if i in self.flagged:
                self.create_text((x0 + x1) / 2, top - 6, text="!", font=FONTS["label_large"], fill=theme.INVALID)
            cy = (top + bottom) / 2
            for frame in (m.start, m.end):
                x = self.frame_to_x(frame)
                self.create_polygon(x, cy - 6, x + 6, cy, x, cy + 6, x - 6, cy, fill=theme.MARK_START, outline="")
            xp = self.frame_to_x(m.peak)
            self.create_polygon(xp - 6, top - 1, xp + 6, top - 1, xp, top + 9, fill=theme.STUDIO_ACCENT, outline="")

    def _draw_detected(self):
        for a, b in self.detected:
            self.create_rectangle(self.frame_to_x(a), DETECT_TOP, self.frame_to_x(b + 1), DETECT_TOP + DETECT_H,
                                  fill=theme.STUDIO_ACCENT, outline="")

    def _draw_playhead(self):
        x = self.frame_to_x(self.studio.playhead)
        if PAD_X - 2 <= x <= self.winfo_width() - PAD_X + 2:
            self.create_line(x, RULER_TOP, x, int(self["height"]), fill=theme.PLAYHEAD, width=2)
            self.create_rectangle(x - 4, RULER_TOP, x + 4, RULER_TOP + 8, fill=theme.PLAYHEAD, outline="")

    # ------------------------------------------------------------ hit testing
    def _rep_handle_at(self, x: float, y: float):
        """(rep index, "start"|"peak"|"end") under the pointer, preferring the selected rep."""
        if not (TRACK_TOP - 4 <= y <= TRACK_TOP + TRACK_H + 4):
            return None
        marks = self.studio.state.marks
        order = list(range(len(marks)))
        if self.studio.selected_rep is not None:
            order.sort(key=lambda i: i != self.studio.selected_rep)
        for i in order:
            m = marks[i]
            for which, frame in (("peak", m.peak), ("start", m.start), ("end", m.end)):
                if abs(self.frame_to_x(frame) - x) <= HANDLE_HIT:
                    return i, which
        return None

    def _rep_at(self, x: float, y: float) -> Optional[int]:
        if not (TRACK_TOP <= y <= TRACK_TOP + TRACK_H):
            return None
        frame = self.x_to_frame(x)
        return next((i for i, m in enumerate(self.studio.state.marks) if m.start <= frame <= m.end), None)

    def _trim_handle_at(self, x: float, y: float) -> Optional[str]:
        edit = self.studio.state.edit
        if edit is None or not (FILM_TOP - 2 <= y <= FILM_TOP + THUMB_H + 2):
            return None
        if abs(self.frame_to_x(edit.in_frame) - x) <= HANDLE_HIT:
            return "in"
        if abs(self.frame_to_x(edit.out_frame + 1) - x) <= HANDLE_HIT:
            return "out"
        return None

    # ------------------------------------------------------------ mouse
    def _on_motion(self, event):
        over = None
        if self.mode == "trim":
            over = self._trim_handle_at(event.x, event.y)
        elif self.mode == "mark":
            hit = self._rep_handle_at(event.x, event.y)
            over = hit
            guide = self.studio.state.marks[hit[0]].peak if hit and hit[1] == "peak" else None
            if guide != self._hover_guide:
                self._hover_guide = guide
                self.redraw()
        self.configure(cursor="sb_h_double_arrow" if over else "")

    def _on_press(self, event):
        self.focus_set()
        shift = bool(event.state & 0x0001)
        if self.mode == "trim":
            restore = self.find_withtag("current")
            for item in restore:
                for tag in self.gettags(item):
                    if tag.startswith("restore:"):
                        self.studio.restore_cut(int(tag.split(":")[1]))
                        return
            handle = self._trim_handle_at(event.x, event.y)
            if handle:
                self.studio.begin_change()
                self._drag = ("trim", handle)
                return
            if shift and FILM_TOP <= event.y <= FILM_TOP + THUMB_H:
                frame = self.x_to_frame(event.x)
                self.selection = (frame, frame)
                self._drag = ("select", frame)
                self.redraw()
                self.studio.on_selection_changed()
                return
        elif self.mode == "mark":
            hit = self._rep_handle_at(event.x, event.y)
            if hit:
                self.studio.select_rep(hit[0], seek=False)
                self.studio.begin_change()
                self._drag = ("handle", hit[0], hit[1])
                return
            rep = self._rep_at(event.x, event.y)
            if rep is not None:
                self.studio.select_rep(rep)
                return
            if TRACK_TOP <= event.y <= TRACK_TOP + TRACK_H:
                self.studio.select_rep(None)
                return
        self._drag = ("scrub",)
        self.studio.seek(self.x_to_frame(event.x))

    def _on_drag(self, event):
        if not self._drag:
            return
        frame = self.x_to_frame(event.x)
        kind = self._drag[0]
        if kind == "scrub":
            self.studio.seek(frame)
        elif kind == "trim":
            self.studio.drag_trim(self._drag[1], frame)
        elif kind == "select":
            self.selection = (self._drag[1], frame)
            self.redraw()
            self.studio.on_selection_changed()
        elif kind == "handle":
            self.studio.drag_handle(self._drag[1], self._drag[2], frame)

    def _on_release(self, _event):
        if self._drag and self._drag[0] in ("trim", "handle"):
            self.studio.end_change()
        self._drag = None

    def _on_double(self, event):
        if self.mode == "mark" and TRACK_TOP <= event.y <= TRACK_TOP + TRACK_H \
                and self._rep_at(event.x, event.y) is None:
            self.studio.add_rep_at(self.x_to_frame(event.x))

    def _on_right(self, event):
        if self.mode != "mark":
            return
        rep = self._rep_at(event.x, event.y)
        if rep is None:
            return
        self.studio.select_rep(rep)
        self.studio.show_rep_menu(rep, event.x_root, event.y_root)

    def _on_wheel(self, event):
        if self.view_frames is None:
            return
        step = max(1, self.visible // 10) * (-1 if event.delta > 0 else 1)
        self.view_start = int(max(0, min(self.total - self.visible, self.view_start + step)))
        self.redraw()

    def _on_ctrl_wheel(self, event):
        self.zoom(0.8 if event.delta > 0 else 1.25, anchor=self.x_to_frame(event.x))
