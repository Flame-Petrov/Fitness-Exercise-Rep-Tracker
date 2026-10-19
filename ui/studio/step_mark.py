"""Step 4 — Маркиране: check the AI proposals, adjust start/peak/end, mark half reps (spec §6.4)."""
import tkinter as tk
from typing import Optional

import cv2
from PIL import Image, ImageTk

from core.custom import FitError, JOINT_GROUPS, driver_curve, fit
from ui import theme
from ui.overlay import draw_pose
from ui.strings_studio import S
from ui.studio.base import Step
from ui.studio.rep_editing import RepEditing
from ui.studio.skeleton_editor import SkeletonEditor
from ui.studio.step_trim import key_is
from ui.studio.widgets import FONTS, Button, Card, Chip, ScrollPanel, SegmentedControl, StatusIcon, label

MIN_VALID_REPS = 3
ROW_H = 34
VISIBLE_ROWS = 4
THUMB = (120, 68)
THUMB_STRIP_H = THUMB[1] + 48   # the strip's box (see _draw_thumbs) plus a gap above it


class MarkStep(RepEditing, Step):
    number = 4
    dock = "mark"

    def __init__(self, studio):
        super().__init__(studio)
        self.model = None
        self.fit_error: Optional[str] = None
        self._fit_job = None
        self._help_open = True
        self._thumbs = []
        self._thumb_key = None
        self._keys_popup = None
        self.editor = SkeletonEditor(self)

    # ------------------------------------------------------------ lifecycle
    def enter(self):
        state = self.state
        self.studio.ensure_clip_cache()
        self.editor.attach()
        self._refresh_curve()
        self.studio.timeline.thresholds = None
        self.studio.timeline.flagged = set()
        self._refit_now()
        if self.studio.selected_rep is None and state.marks:
            self.studio.select_rep(0)
        self.studio.timeline.redraw()

    def leave(self):
        if self._fit_job is not None:
            self.studio.root.after_cancel(self._fit_job)
            self._fit_job = None
        self.editor.detach()
        self.studio.view.delete("thumbs")
        self._close_keys()

    def _refresh_curve(self):
        state = self.state
        self.studio.timeline.curve = driver_curve(state.F, state.fps, state.driver) if state.driver else None

    # ------------------------------------------------------------ panel
    def build_panel(self, parent):
        self.parent = parent
        head = tk.Frame(parent, bg=parent["bg"])
        head.pack(fill="x")
        label(head, S["mark.title"], "title").pack(side="left", anchor="w")
        Button(head, "?", self._toggle_keys, kind="secondary", height=30, padx=11).pack(side="right")

        self.help_holder = tk.Frame(parent, bg=parent["bg"])
        self.help_holder.pack(anchor="w", fill="x")
        self.help_label = label(self.help_holder, S["mark.help"], "body", fg=theme.STUDIO_MUTED, wrap=300)
        self.help_toggle = tk.Label(self.help_holder, text="", font=FONTS["body_small"], fg=theme.STUDIO_ACCENT,
                                    bg=parent["bg"], cursor="hand2")
        self.help_toggle.bind("<Button-1>", lambda e: self._toggle_help())
        self._place_help()
        label(parent, S["mark.legend"], "body_small", fg=theme.STUDIO_MUTED, wrap=300).pack(anchor="w", pady=(10, 10))

        self.accept_button = Button(parent, S["mark.accept_all"] + "  A", self.accept_all_ai, kind="secondary",
                                    width=300, height=36)
        self.accept_button.pack(anchor="w", pady=(0, 8))
        self.list_panel = ScrollPanel(parent, parent["bg"])
        self.list_panel.configure(height=ROW_H * VISIBLE_ROWS + 4)
        self.list_panel.pack_propagate(False)
        self.list_panel.pack(fill="x")
        self.more_label = label(parent, "", "body_small", fg=theme.STUDIO_MUTED)
        self.more_label.pack(anchor="w")
        self.add_button = Button(parent, S["mark.add"], lambda: self.add_rep_at(self.studio.playhead),
                                 kind="ghost", height=30, padx=0)
        self.add_button.pack(anchor="w", pady=(2, 0))

        label(parent, S["mark.joints"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(16, 6))
        self.joints_frame = tk.Frame(parent, bg=parent["bg"])
        self.joints_frame.pack(anchor="w", fill="x")
        self.readiness = Card(parent)
        self.readiness.pack(fill="x", pady=(16, 0))
        self.refresh_panel()

    def _place_help(self):
        self.help_label.pack_forget()
        self.help_toggle.pack_forget()
        if self._help_open:
            self.help_label.pack(anchor="w", pady=(8, 0))
        self.help_toggle.configure(text="Скрий ▲" if self._help_open else "Помощ ▼")
        self.help_toggle.pack(anchor="w")

    def _toggle_help(self):
        self._help_open = not self._help_open
        self._place_help()

    def refresh_panel(self):
        state = self.state
        has_ai = any(m.source == "ai" for m in state.marks)
        self.accept_button.set_enabled(has_ai)
        self._build_rep_list()
        self._build_chips()
        self._build_readiness()

    def _build_rep_list(self):
        self.list_panel.clear()
        inner = self.list_panel.inner
        marks = self.state.marks
        if not marks:
            label(inner, S["mark.empty"], "body_small", fg=theme.STUDIO_MUTED, wrap=290).pack(anchor="w", pady=6)
        fps = self.state.fps or 30.0
        for i, m in enumerate(marks):
            selected = i == self.studio.selected_rep
            row = tk.Frame(inner, bg=theme.PANEL_HOVER if selected else inner["bg"], height=ROW_H,
                           highlightthickness=1, highlightbackground=theme.STUDIO_TEXT if selected else inner["bg"])
            row.pack(fill="x", pady=(0, 2))
            row.pack_propagate(False)
            bg = row["bg"]
            number = tk.Label(row, text=str(i + 1), font=FONTS["label"], bg=bg,
                              fg=theme.INVALID if not m.valid else theme.STUDIO_MUTED, width=2)
            number.pack(side="left", padx=(6, 2))
            name = tk.Label(row, text=S["mark.rep"].format(i=i + 1), font=FONTS["body"], bg=bg, fg=theme.STUDIO_TEXT)
            name.pack(side="left")
            if m.source == "ai":
                tk.Label(row, text="AI", font=FONTS["badge"], bg=bg, fg=theme.AI_PROPOSAL).pack(side="left", padx=6)
            toggle = SegmentedControl(row, [("1", "✓"), ("0", "✗")], "1" if m.valid else "0",
                                      lambda value, index=i: self.set_valid(index, value == "1"),
                                      height=26, segment_width=30, bg=bg)
            toggle.pack(side="right", padx=4)
            tk.Label(row, text=f"{(m.end - m.start) / fps:.1f} s".replace(".", ","), font=FONTS["body_small"],
                     bg=bg, fg=theme.STUDIO_MUTED).pack(side="right", padx=4)
            for widget in (row, number, name):
                widget.bind("<Button-1>", lambda e, index=i: self.studio.select_rep(index))
                widget.bind("<Button-3>", lambda e, index=i: self.show_rep_menu(index, e.x_root, e.y_root))
        hidden = max(0, len(marks) - VISIBLE_ROWS)
        self.more_label.configure(text=S["mark.more"].format(n=hidden) if hidden else "")

    def _build_chips(self):
        for child in self.joints_frame.winfo_children():
            child.destroy()
        used = set(self.model.features) if self.model else set()
        row, width = None, 0
        for group, features in JOINT_GROUPS.items():
            chip = Chip(self.joints_frame if row is None else row, S["joint_chips"][group],
                        lambda g=group: self.toggle_joint(g))
            w = int(chip["width"]) + 6
            if row is None or width + w > 300:
                chip.destroy()
                row = tk.Frame(self.joints_frame, bg=self.joints_frame["bg"])
                row.pack(anchor="w", pady=2)
                width = 0
                chip = Chip(row, S["joint_chips"][group], lambda g=group: self.toggle_joint(g))
            chip.pack(side="left", padx=(0, 6))
            chip.set_state(ai_used=bool(used.intersection(features)), excluded=group in self.state.excluded)
            width += w

    def _build_readiness(self):
        body = self.readiness.body
        for child in body.winfo_children():
            child.destroy()
        ok, text = self._readiness()
        row = tk.Frame(body, bg=theme.PANEL)
        row.pack(fill="x")
        StatusIcon(row, "ok" if ok else "error", size=18).pack(side="left", anchor="n", pady=1)
        label(row, text, "label", fg=theme.STUDIO_ACCENT if ok else theme.STUDIO_TEXT, bg=theme.PANEL,
              wrap=250).pack(side="left", padx=(8, 0))

    def _readiness(self):
        valid = len(self.state.valid_marks())
        invalid = len(self.state.marks) - valid
        if valid < MIN_VALID_REPS:
            return False, S["mark.need_more"].format(n=valid)
        if self.fit_error:
            return False, S["fit_error"].get(self.fit_error, self.fit_error)
        return True, S["mark.ready"].format(valid=valid, invalid=invalid)

    # ------------------------------------------------------------ fitting
    def _refit_now(self):
        self._fit_job = None
        state = self.state
        self.model, self.fit_error = None, None
        if state.F is None or len(state.valid_marks()) < 2:
            return
        try:
            self.model = fit(state.F, state.marks, state.fps, excluded=state.excluded_features())
        except FitError as e:
            self.fit_error = e.code

    def _schedule_refit(self):
        if self._fit_job is not None:
            self.studio.root.after_cancel(self._fit_job)
        self._fit_job = self.studio.root.after(300, self._after_refit)

    def _after_refit(self):
        self._refit_now()
        self._build_chips()
        self._build_readiness()
        self.studio.update_footer()

    def on_state_changed(self):
        self._sort_marks()
        self._refresh_curve()      # skeleton corrections change the features behind the curve
        self.refresh_panel()
        self._schedule_refit()
        self._thumb_key = None
        self.studio.show_frame()

    def on_rep_selected(self):
        self._build_rep_list()
        self._thumb_key = None
        self.studio.show_frame()

    # ------------------------------------------------------------ mark editing (the rest is in RepEditing)
    def handle_here(self, which: str):
        index = self.studio.selected_rep
        if index is None:
            return
        self.studio.change(lambda: self._set_handle(index, which, self.studio.playhead))

    def toggle_valid(self, index: Optional[int] = None):
        index = self.studio.selected_rep if index is None else index
        if index is not None:
            self.set_valid(index, not self.state.marks[index].valid)

    def accept_all_ai(self):
        if not any(m.source == "ai" for m in self.state.marks):
            return

        def apply():
            for m in self.state.marks:
                m.source = "user"
        self.studio.change(apply)

    def toggle_joint(self, group: str):
        def apply():
            if group in self.state.excluded:
                self.state.excluded.discard(group)
            else:
                self.state.excluded.add(group)
        self.studio.change(apply)

    # ------------------------------------------------------------ viewport: thumbnails of the selected rep
    def render(self, frame_index: int):
        # the picture sits above the thumbnail strip, so the strip never hides joints
        self.editor.render(frame_index, THUMB_STRIP_H if self._thumbs_shown() else 0)
        self._draw_thumbs()

    def _thumbs_shown(self) -> bool:
        index = self.studio.selected_rep
        return index is not None and index < len(self.state.marks) and self.editor.zoom <= 1.0

    def _thumb_image(self, frame_index: int):
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index) if cache else None
        if frame is None:
            return None
        h, w = frame.shape[:2]
        k = min(THUMB[0] / w, THUMB[1] / h)
        img = cv2.resize(frame, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        state = self.state
        if state.kpts is not None and frame_index < len(state.kpts):
            draw_pose(img, state.kpts[frame_index] * cache.scale * k, state.conf[frame_index], "custom",
                      visible=state.visible[frame_index])
        return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))

    def _draw_thumbs(self):
        view = self.studio.view
        index = self.studio.selected_rep
        view.delete("thumbs")
        if not self._thumbs_shown():
            return      # zoomed in, the picture gets the whole view
        m = self.state.marks[index]
        key = (m.start, m.peak, m.end)
        if key != self._thumb_key:
            self._thumbs = [self._thumb_image(f) for f in key]
            self._thumb_key = key
        vw, vh = view.winfo_width(), view.winfo_height()
        gap = 10
        total = 3 * THUMB[0] + 2 * gap
        x0, y0 = (vw - total) / 2, vh - THUMB[1] - 34
        view.create_rectangle(x0 - 10, y0 - 8, x0 + total + 10, vh - 6, fill=theme.APP_BG, outline=theme.LINE,
                              tags="thumbs")
        for j, (photo, frame, caption) in enumerate(zip(self._thumbs, key, S["mark.thumb"])):
            x = x0 + j * (THUMB[0] + gap)
            tag = f"thumb{j}"
            if photo is not None:
                view.create_image(x, y0, anchor="nw", image=photo, tags=("thumbs", tag))
            view.create_rectangle(x, y0, x + THUMB[0], y0 + THUMB[1], outline=theme.STUDIO_ACCENT if j == 1
                                  else theme.MARK_START, tags=("thumbs", tag))
            view.create_text(x + THUMB[0] / 2, y0 + THUMB[1] + 12, text=caption, font=FONTS["body_small"],
                             fill=theme.STUDIO_TEXT, tags=("thumbs", tag))
            view.tag_bind(tag, "<Button-1>", lambda e, f=frame: self.studio.seek(f))

    # ------------------------------------------------------------ keyboard
    def _toggle_keys(self):
        if self._keys_popup is not None:
            self._close_keys()
            return
        popup = tk.Toplevel(self.studio.root)
        popup.overrideredirect(True)
        popup.configure(bg=theme.LINE)
        inner = tk.Frame(popup, bg=theme.PANEL, padx=16, pady=12)
        inner.pack(padx=1, pady=1)
        label(inner, S["mark.keys"], "label_large", bg=theme.PANEL).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        for r, (key, text) in enumerate(S["mark.keymap"], start=1):
            tk.Label(inner, text=key, font=FONTS["timecode"], bg=theme.PANEL, fg=theme.STUDIO_TEXT).grid(
                row=r, column=0, sticky="w", padx=(0, 14), pady=1)
            label(inner, text, "body", fg=theme.STUDIO_MUTED, bg=theme.PANEL).grid(row=r, column=1, sticky="w")
        popup.update_idletasks()
        x = self.studio.root.winfo_rootx() + self.studio.root.winfo_width() - popup.winfo_reqwidth() - 30
        y = self.studio.root.winfo_rooty() + 120
        popup.geometry(f"+{x}+{y}")
        popup.bind("<Button-1>", lambda e: self._close_keys())
        self._keys_popup = popup

    def _close_keys(self):
        if self._keys_popup is not None:
            self._keys_popup.destroy()
            self._keys_popup = None

    def on_key(self, event) -> bool:
        if event.state & 0x0004:
            return False
        if self.on_rep_key(event):
            return True
        if event.keysym == "Escape":
            self._close_keys()
            if self.editor.zoom > 1.0:
                self.editor.reset_zoom()
            return True
        if event.char == "?":
            self._toggle_keys()
            return True
        for letter, which in (("S", "start"), ("P", "peak"), ("E", "end")):
            if key_is(event, letter):
                self.handle_here(which)
                return True
        if key_is(event, "N"):
            self.add_rep_at(self.studio.playhead)
            return True
        if key_is(event, "V"):
            self.toggle_valid()
            return True
        if key_is(event, "A"):
            self.accept_all_ai()
            return True
        return False

    # ------------------------------------------------------------ navigation
    def can_next(self):
        ok, text = self._readiness()
        return (ok and self.model is not None), ("" if ok else text)
