"""Step 2 — Изрязване: in/out points and cut ranges, then export clip.mp4 (spec §6.2)."""
import time
import tkinter as tk

from services.video_io import Worker, export_clip_job, probe_video
from ui import theme
from ui.strings_studio import S, cut_count_text, format_timecode
from ui.studio.base import Step
from ui.studio.widgets import Button, Card, ask_choice, label

MIN_CLIP_SEC = 3.0

# Windows virtual-key codes: letter shortcuts keep working on Cyrillic keyboard layouts
VK = {"A": 65, "E": 69, "I": 73, "N": 78, "O": 79, "P": 80, "R": 82, "S": 83, "V": 86, "X": 88}


def key_is(event, letter: str) -> bool:
    return event.keycode == VK[letter] or event.keysym.lower() == letter.lower()


class TrimStep(Step):
    number = 2
    dock = "trim"
    plays_clip = False

    def __init__(self, studio):
        super().__init__(studio)
        self.export_worker = None
        self._confirmed = False

    # ------------------------------------------------------------ lifecycle
    def enter(self):
        self.studio.ensure_raw_cache()
        self._confirmed = False
        if self.state.edit is not None:
            self.studio.seek(self.state.edit.in_frame)

    def leave(self):
        if self.export_worker is not None:
            self.export_worker.stop()
            self.export_worker = None
            self.studio.set_footer_progress(None)

    # ------------------------------------------------------------ panel
    def build_panel(self, parent):
        label(parent, S["trim.title"], "title").pack(anchor="w", pady=(0, 8))
        label(parent, S["trim.help"], "body", fg=theme.STUDIO_MUTED, wrap=300).pack(anchor="w", pady=(0, 14))
        card = Card(parent)
        card.pack(fill="x")
        self.summary = label(card.body, "", "body", bg=theme.PANEL, wrap=280)
        self.summary.pack(anchor="w")

        row = tk.Frame(parent, bg=parent["bg"])
        row.pack(anchor="w", pady=(14, 0), fill="x")
        Button(row, S["trim.in"] + "  I", lambda: self.set_point("in"), kind="secondary", width=146, padx=8,
               height=36).pack(side="left")
        Button(row, S["trim.out"] + "  O", lambda: self.set_point("out"), kind="secondary", width=146, padx=8,
               height=36).pack(side="left", padx=(8, 0))
        self.cut_button = Button(parent, S["trim.cut"] + "  X", self.cut_selection, kind="secondary", width=300,
                                 height=36)
        self.cut_button.pack(anchor="w", pady=(8, 0))
        self.cut_button.set_enabled(False)
        label(parent, S["trim.select_hint"], "body_small", fg=theme.STUDIO_MUTED, wrap=300).pack(anchor="w", pady=(6, 0))
        Button(parent, S["trim.reset"], self.reset, kind="ghost", height=32, padx=0).pack(anchor="w", pady=(10, 0))
        label(parent, "Ctrl+Z / Ctrl+Y", "body_small", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(8, 0))
        self._refresh_summary()

    def _refresh_summary(self):
        edit, fps = self.state.edit, self.state.raw_fps or 30.0
        if edit is None:
            return
        self.summary.configure(text=S["trim.summary"].format(
            start=format_timecode(edit.in_frame / fps), end=format_timecode(edit.out_frame / fps),
            cuts=cut_count_text(len(edit.cuts)), length=format_timecode(edit.length() / fps)))

    def on_state_changed(self):
        self._refresh_summary()

    # ------------------------------------------------------------ editing
    def _guard(self) -> bool:
        """Changing the trim after analysis throws the marks away: ask once per visit."""
        if self._confirmed or not (self.state.analyzed or self.state.marks):
            return True
        choice = ask_choice(self.studio.root, S["trim.title"], S["trim.reset_marks"],
                            [("no", S["confirm.no"], "secondary"), ("yes", S["confirm.yes"], "primary")])
        self._confirmed = choice == "yes"
        return self._confirmed

    def set_point(self, which: str):
        edit = self.state.edit
        if edit is None or not self._guard():
            return
        frame = self.studio.playhead

        def apply():
            if which == "in":
                edit.in_frame = min(frame, edit.out_frame - 1)
            else:
                edit.out_frame = max(frame, edit.in_frame + 1)
        self.studio.change(apply)

    def drag_trim(self, which: str, frame: int):
        edit = self.state.edit
        if edit is None:
            return
        if not self._confirmed and (self.state.analyzed or self.state.marks):
            self.studio.timeline._drag = None
            self.state.undo_stack.pop()       # snapshot pushed when the drag began
            if not self._guard():
                return
            self.state.push_undo()
        if which == "in":
            edit.in_frame = max(0, min(frame, edit.out_frame - 1))
        else:
            edit.out_frame = min(self.state.raw_n_frames - 1, max(frame - 1, edit.in_frame + 1))
        self.studio.seek(frame)
        self._refresh_summary()

    def on_selection_changed(self):
        self.cut_button.set_enabled(self.studio.timeline.selection is not None)

    def cut_selection(self):
        selection = self.studio.timeline.selection
        if not selection or not self._guard():
            return
        a, b = sorted(selection)
        if b - a < 1:
            return

        def apply():
            cuts = sorted(self.state.edit.cuts + [(a, b)])
            merged = []
            for c in cuts:
                if merged and c[0] <= merged[-1][1] + 1:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], c[1]))
                else:
                    merged.append(c)
            self.state.edit.cuts = merged
        self.studio.timeline.selection = None
        self.cut_button.set_enabled(False)
        self.studio.change(apply)

    def restore_cut(self, index: int):
        if not self._guard():
            return
        self.studio.change(lambda: self.state.edit.cuts.pop(index))

    def reset(self):
        if self.state.edit is None or not self._guard():
            return

        def apply():
            self.state.edit.in_frame, self.state.edit.out_frame = 0, self.state.raw_n_frames - 1
            self.state.edit.cuts = []
        self.studio.change(apply)

    # ------------------------------------------------------------ playback
    def playback_frame(self, target: int) -> int:
        edit = self.state.edit
        if edit is None:
            return target
        if target < edit.in_frame:
            return edit.in_frame
        for a, b in edit.cuts:
            if a <= target <= b:
                self.studio._play_from = (b + 1, time.perf_counter())
                return b + 1
        if target > edit.out_frame:
            return 10 ** 9      # past the end → stop
        return target

    def render(self, frame_index: int):
        cache = self.studio.ensure_raw_cache()
        self.studio.view.show(cache.get(frame_index))

    # ------------------------------------------------------------ next = export
    def can_next(self):
        edit = self.state.edit
        if edit is None:
            return False, ""
        if edit.length() / (self.state.raw_fps or 30.0) < MIN_CLIP_SEC:
            return False, S["trim.too_short"]
        return True, ""

    def next(self):
        state = self.state
        if state.has_clip and state.exported_edit == state.edit.to_json():
            self.studio.go_to(3)
            return
        self.studio.set_footer_progress(S["trim.exporting"].format(pct=0))
        self.export_worker = Worker(export_clip_job, str(state.raw_path), state.edit.kept(), str(state.clip_path),
                                    str(state.raw_timestamps_path), str(state.clip_timestamps_path))

    def tick(self):
        if self.export_worker is None:
            return
        for kind, payload in self.export_worker.drain():
            if kind == "progress":
                self.studio.set_footer_progress(S["trim.exporting"].format(pct=payload))
            elif kind == "done":
                self.export_worker = None
                state = self.state
                state.clear_analysis()
                state.exported_edit = state.edit.to_json()
                state.fps, state.n_frames = float(payload["fps"]), int(payload["n_frames"])
                info = probe_video(state.clip_path)
                if info:
                    state.frame_size = (info[2], info[3])
                state.max_reached = 3
                self.studio.ensure_clip_cache(reload=True)
                self.studio.set_footer_progress(None)
                self.studio.go_to(3)
                return
            elif kind == "error":
                self.export_worker = None
                self.studio.set_footer_progress(None)
                self.studio.hint_label.configure(text=str(payload), fg=theme.INVALID)

    # ------------------------------------------------------------ keys
    def on_key(self, event) -> bool:
        if event.state & 0x0004:      # Ctrl combos are global (undo / redo)
            return False
        if key_is(event, "I"):
            self.set_point("in")
            return True
        if key_is(event, "O"):
            self.set_point("out")
            return True
        if key_is(event, "X"):
            self.cut_selection()
            return True
        return False
