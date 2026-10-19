"""Step 3 — Analyze: pose on every frame, quality report, AI rep proposals (spec §6.3)."""
import time
import tkinter as tk

import numpy as np

from core.custom import driver_curve, suggest_reps
from services.pose_batch import pose_batch_job, track_sequence
from services.video_io import Worker
from ui import theme
from ui.overlay import draw_pose
from ui.strings_studio import S, driver_joint_name
from ui.studio.base import Step
from ui.studio.rep_editing import RepEditing
from ui.studio.widgets import Button, Card, ProgressBar, StatusIcon, label

# Quality report thresholds (spec §6.3): (pass ≥, block <)
PERSON_PASS, PERSON_BLOCK = 0.90, 0.70
FULL_PASS, FULL_BLOCK = 0.80, 0.50


def detect_camera_view(kpts, visible, frames) -> str:
    """Front if shoulder width / torso length > 0.5 at the rest pose, else side."""
    ratios = []
    for t in frames:
        if all(visible[t][i] for i in (5, 6, 11, 12)):
            shoulders = np.linalg.norm(kpts[t][5] - kpts[t][6])
            torso = np.linalg.norm((kpts[t][5] + kpts[t][6]) / 2 - (kpts[t][11] + kpts[t][12]) / 2)
            if torso > 1e-3:
                ratios.append(shoulders / torso)
    return "front" if ratios and float(np.median(ratios)) > 0.5 else "side"


def quality_level(value: float, pass_at: float, block_below: float) -> str:
    return "ok" if value >= pass_at else ("error" if value < block_below else "warn")


class AnalyzeStep(RepEditing, Step):
    number = 3
    dock = "mark"

    def __init__(self, studio):
        super().__init__(studio)
        self.worker = None
        self.processing_head = None
        self._raw = {}
        self._started = None
        self._last_shown = -1

    # ------------------------------------------------------------ lifecycle
    def enter(self):
        self.studio.ensure_clip_cache()
        if self.state.analyzed:
            self._show_curve()
            return
        self._raw = {}
        self.processing_head = 0
        self._started = time.perf_counter()
        self.worker = Worker(pose_batch_job, str(self.state.clip_path))

    def leave(self):
        if self.worker is not None:
            self.worker.stop()
            self.worker = None
        self.processing_head = None

    def _show_curve(self):
        state = self.state
        self.studio.timeline.curve = driver_curve(state.F, state.fps, state.driver) if state.driver else None
        self.studio.timeline.redraw()

    # ------------------------------------------------------------ panel
    def build_panel(self, parent):
        self.parent = parent
        if self.state.analyzed:
            self._build_report(parent)
        else:
            self._build_running(parent)

    def _build_running(self, parent):
        label(parent, S["an.title"], "title").pack(anchor="w", pady=(0, 14))
        self.progress_bar = ProgressBar(parent)
        self.progress_bar.pack(fill="x")
        self.progress_label = label(parent, S["an.loading_model"], "body", fg=theme.STUDIO_MUTED)
        self.progress_label.pack(anchor="w", pady=(8, 16))
        Button(parent, S["an.cancel"], self._cancel, kind="secondary").pack(anchor="w")

    def _build_report(self, parent):
        q = self.state.quality or {}
        label(parent, S["an.done_title"], "title").pack(anchor="w", pady=(0, 14))
        card = Card(parent)
        card.pack(fill="x")
        rows = [
            (q.get("person_level", "ok"), S["an.q_person"].format(pct=round(100 * q.get("person", 0)))),
            (q.get("full_level", "ok"), S["an.q_full"].format(pct=round(100 * q.get("full", 0)))),
            ("ok" if q.get("motion") else "error", S["an.q_motion_ok"] if q.get("motion") else S["an.q_motion_bad"]),
        ]
        for level, text in rows:
            row = tk.Frame(card.body, bg=theme.PANEL)
            row.pack(anchor="w", fill="x", pady=3)
            StatusIcon(row, level, size=16).pack(side="left", anchor="n", pady=2)
            label(row, text, "body", bg=theme.PANEL, wrap=250).pack(side="left", padx=(8, 0))
        if q.get("full_level") == "warn":
            label(card.body, S["an.q_full_warn"].format(pct=round(100 * (1 - q.get("full", 0)))), "body_small",
                  fg=theme.WARN, bg=theme.PANEL, wrap=280).pack(anchor="w", pady=(6, 0))

        if self.blocked:
            label(parent, S["an.blocked"], "body", fg=theme.INVALID, wrap=300).pack(anchor="w", pady=(16, 8))
            Button(parent, S["rec.redo"], self._record_again, kind="primary", width=300).pack(anchor="w")
            return

        n = sum(1 for m in self.state.marks if m.valid)
        label(parent, S["an.found"].format(n=n) if self.state.driver else S["an.no_motion"], "subtitle").pack(
            anchor="w", pady=(18, 2))
        if self.state.driver:
            label(parent, S["an.driver"].format(joint=driver_joint_name(self.state.driver)), "body",
                  fg=theme.STUDIO_MUTED).pack(anchor="w")
        view = S["view_names"].get(self.state.camera_view, self.state.camera_view)
        label(parent, S["an.camera_view"].format(view=view), "body", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(2, 0))

    @property
    def blocked(self) -> bool:
        q = self.state.quality or {}
        return q.get("person_level") == "error" or q.get("full_level") == "error" or not q.get("motion")

    def _cancel(self):
        self.leave()
        self.studio.go_to(2)

    def _record_again(self):
        self.state.clear_recording()
        self.studio.raw_cache = None
        self.studio.clip_cache = None
        self.studio.go_to(1)

    # ------------------------------------------------------------ worker
    def tick(self):
        if self.worker is None:
            return
        newest = None
        for kind, payload in self.worker.drain():
            if kind == "frame":
                i, kpts, conf, w, h = payload
                self._raw[i] = (kpts, conf)
                self._frame_size = (w, h)
                newest = i
            elif kind == "model_ready":
                self._started = time.perf_counter()
            elif kind == "done":
                self._finish(payload)
                return
            elif kind == "error":
                self.worker = None
                self.progress_label.configure(text=str(payload), fg=theme.INVALID)
                return
        if newest is not None:
            self.processing_head = newest + 1
            total = max(1, self.state.n_frames)
            elapsed = time.perf_counter() - self._started
            eta = (total - self.processing_head) * elapsed / max(1, self.processing_head)
            self.progress_bar.set(self.processing_head / total)
            self.progress_label.configure(text=S["an.progress"].format(i=self.processing_head, n=total, eta=int(eta) + 1))
            self.studio.seek(newest)

    def render(self, frame_index):
        if self.state.analyzed:
            return super().render(frame_index)
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index) if cache else None
        if frame is None:
            return
        detection = self._raw.get(frame_index)

        def draw(img, k):
            if detection and detection[0] is not None:
                kpts, conf = detection
                draw_pose(img, kpts * cache.scale * k, conf, "custom", visible=conf >= 0.3)

        self.studio.view.show(frame, draw)

    def _finish(self, n_frames: int):
        self.worker = None
        state = self.state
        T = min(n_frames, state.n_frames) if state.n_frames else n_frames
        kpts_list = [self._raw.get(i, (None, None))[0] for i in range(T)]
        conf_list = [self._raw.get(i, (None, None))[1] for i in range(T)]
        try:
            timestamps = np.load(state.clip_timestamps_path)[:T]
        except (OSError, ValueError):
            timestamps = np.arange(T) / state.fps
        if len(timestamps) < T:
            timestamps = np.arange(T) / state.fps
        w, h = getattr(self, "_frame_size", state.frame_size)
        kpts, conf, visible = track_sequence(kpts_list, conf_list, timestamps, w, h)
        state.n_frames = T
        state.set_analysis(kpts, conf, visible, timestamps)

        person = np.mean([k is not None for k in kpts_list]) if T else 0.0
        full = np.mean([c is not None and np.sum(c >= 0.3) >= 13 for c in conf_list]) if T else 0.0
        marks, driver = suggest_reps(state.F, state.fps)
        state.driver = driver
        state.marks = marks
        state.undo_stack.clear()
        state.redo_stack.clear()
        state.quality = {
            "person": float(person), "full": float(full), "motion": driver is not None,
            "person_level": quality_level(person, PERSON_PASS, PERSON_BLOCK),
            "full_level": quality_level(full, FULL_PASS, FULL_BLOCK),
        }
        rest_frames = [m.start for m in marks] or list(range(0, max(1, T // 10)))
        state.camera_view = detect_camera_view(kpts, visible, rest_frames)
        self.processing_head = None
        self._show_curve()
        self.studio.panel.clear()
        self._build_report(self.studio.panel.inner)
        self.studio.update_footer()
        self.studio.seek(0)
        self.studio.autosave()

    # ------------------------------------------------------------ rep editing (timeline + keys)
    def on_state_changed(self):
        if not self.state.analyzed:
            return
        self._sort_marks()
        self.studio.panel.clear()      # the report shows the rep count
        self._build_report(self.studio.panel.inner)

    def on_key(self, event) -> bool:
        if event.state & 0x0004 or not self.state.analyzed:
            return False
        return self.on_rep_key(event)

    # ------------------------------------------------------------ navigation
    def can_next(self):
        if not self.state.analyzed:
            return False, ""
        if self.blocked:
            return False, S["an.blocked"]
        return True, ""
