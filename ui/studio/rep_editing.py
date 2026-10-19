"""Rep editing on the "mark" timeline, shared by the steps that dock it (Анализ, Маркиране)."""
import tkinter as tk
from typing import Optional

import numpy as np

from core.custom import RepMark
from ui import theme
from ui.strings_studio import S


class RepEditing:
    """Mixin for a Step: the timeline forwards select / drag / add / delete here."""

    def _sort_marks(self):
        selected = self.state.marks[self.studio.selected_rep] if self.studio.selected_rep is not None \
            and self.studio.selected_rep < len(self.state.marks) else None
        self.state.marks.sort(key=lambda m: m.start)
        self.studio.selected_rep = self.state.marks.index(selected) if selected in self.state.marks else None

    def _bounds(self, index: int):
        marks = self.state.marks
        low = marks[index - 1].end if index > 0 else 0
        high = marks[index + 1].start if index + 1 < len(marks) else max(1, self.state.n_frames - 1)
        return low, high

    def _set_handle(self, index: int, which: str, frame: int):
        m = self.state.marks[index]
        low, high = self._bounds(index)
        if which == "start":
            m.start = int(max(low, min(frame, m.peak - 1)))
        elif which == "peak":
            m.peak = int(max(m.start + 1, min(frame, m.end - 1)))
        else:
            m.end = int(max(m.peak + 1, min(frame, high)))
        m.source = "user"

    def drag_handle(self, index: int, which: str, frame: int):
        self._set_handle(index, which, frame)
        self.studio.seek(getattr(self.state.marks[index], which), redraw_timeline=False)
        self.studio.timeline.redraw()

    def add_rep_at(self, frame: int):
        state = self.state
        fps = state.fps or 30.0
        marks = sorted(state.marks, key=lambda m: m.start)
        if any(m.start <= frame <= m.end for m in marks):
            return
        low = max([m.end for m in marks if m.end <= frame], default=0)
        high = min([m.start for m in marks if m.start >= frame], default=state.n_frames - 1)
        if high - low < 3:
            return
        curve = self.studio.timeline.curve
        if curve is not None:
            window = int(0.75 * fps)
            a, b = max(low + 1, frame - window), min(high - 1, frame + window)
            peak = a + int(np.argmax(curve[a:b + 1])) if b > a else frame
            start = low + int(np.argmin(curve[low:peak + 1])) if peak > low else low
            end = peak + int(np.argmin(curve[peak:high + 1])) if high > peak else high
        else:
            half = int(0.6 * fps)
            start, peak, end = max(low, frame - half), frame, min(high, frame + half)
        if not (start < peak < end):
            start, peak, end = max(low, frame - 2), frame, min(high, frame + 2)
            if not (start < peak < end):
                return
        new_mark = RepMark(int(start), int(peak), int(end), True, "user")

        def apply():
            state.marks.append(new_mark)
        self.studio.change(apply)
        self.studio.select_rep(state.marks.index(new_mark))

    def set_valid(self, index: int, valid: bool):
        def apply():
            m = self.state.marks[index]
            m.valid, m.source = valid, "user"
        self.studio.change(apply)

    def delete_rep(self, index: Optional[int] = None):
        index = self.studio.selected_rep if index is None else index
        if index is None:
            return
        self.studio.change(lambda: self.state.marks.pop(index))
        self.studio.selected_rep = None
        self.studio.timeline.redraw()
        self.studio.show_toast(S["mark.deleted"], S["mark.undo"], self.studio.undo)

    def show_rep_menu(self, index: int, x: int, y: int):
        menu = tk.Menu(self.studio.root, tearoff=0, bg=theme.PANEL, fg=theme.STUDIO_TEXT,
                       activebackground=theme.PANEL_HOVER, activeforeground=theme.STUDIO_TEXT)
        menu.add_command(label=S["mark.counts"], command=lambda: self.set_valid(index, True))
        menu.add_command(label=S["mark.not_counts"], command=lambda: self.set_valid(index, False))
        menu.add_separator()
        menu.add_command(label="Изтрий", command=lambda: self.delete_rep(index))
        menu.tk_popup(x, y)

    def on_rep_key(self, event) -> bool:
        """Tab / Shift+Tab walk the reps, Delete removes the selected one."""
        marks = self.state.marks
        shift = bool(event.state & 0x0001)
        if event.keysym in ("Tab", "ISO_Left_Tab") and marks:
            current = self.studio.selected_rep
            step = -1 if shift or event.keysym == "ISO_Left_Tab" else 1
            index = 0 if current is None else (current + step) % len(marks)
            self.studio.select_rep(index)
            return True
        if event.keysym in ("Delete", "KP_Delete"):
            self.delete_rep()
            return True
        return False
