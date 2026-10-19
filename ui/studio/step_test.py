"""Step 5 — Тест и запис: replay with the live HUD, strictness, name, save (spec §6.5)."""
import time
import tkinter as tk
from typing import Dict, List, Optional

import cv2
import numpy as np

from core.custom import FitError, ProgressCounter, fill_and_smooth, fit, valid_progress_range, validate
from core.custom.analyzer import CustomAnalyzer, default_cues
from core.exercises import BUILTIN_NAMES
from core.feedback import build_custom_feedback_from_summary, build_custom_live_feedback, feedback_severity, \
    register_severity
from services.exercise_store import CustomExercise
from ui import theme
from ui.hud import HudAnim, HudState, render_hud
from ui.overlay import draw_pose
from ui.strings_studio import S, driver_joint_name, format_timecode
from ui.studio.base import Step
from ui.studio.step_trim import VK
from ui.studio.widgets import FONTS, Button, Card, SegmentedControl, Slider, StatusIcon, entry_widget, label

STRICT_MIN = 0.55
THUMB_SIZE = (560, 316)


class TestStep(Step):
    number = 5
    dock = "test"

    def __init__(self, studio):
        super().__init__(studio)
        self.model = None
        self.report: Optional[Dict] = None
        self.timeline_frames: List[Dict] = []
        self.anim: Optional[HudAnim] = None
        self._completions: Dict[int, Dict] = {}
        self._last_played = None
        self.saved_exercise = None

    # ------------------------------------------------------------ model + replay
    def enter(self):
        state = self.state
        self.studio.ensure_clip_cache()
        self.saved_exercise = None
        try:
            self.model = fit(state.F, state.marks, state.fps, excluded=state.excluded_features())
        except FitError:
            self.model = None
            return
        low, _ = valid_progress_range(state.F, self.model, state.marks)
        self.strict_max = max(STRICT_MIN + 0.01, low - 0.03)
        if state.peak_threshold is not None:
            self.model.peak_threshold = float(min(self.strict_max, max(STRICT_MIN, state.peak_threshold)))
        if not state.name and state.editing_id is None:
            state.short_label_edited = False
        self.cues = {**default_cues(self.model), **state.cues}
        self._revalidate()

    def leave(self):
        self.studio.timeline.thresholds = None
        self.studio.timeline.detected = []
        self.studio.timeline.flagged = set()

    def _revalidate(self):
        state = self.state
        self.report = validate(state.F, self.model, state.marks, state.fps)
        detected = self.report["detected"]
        self.studio.timeline.thresholds = (self.model.peak_threshold, self.model.return_threshold)
        self.studio.timeline.detected = detected

        def hit(m):
            return any(a <= m.peak <= b for a, b in detected)

        self.studio.timeline.flagged = {i for i, m in enumerate(state.marks) if hit(m) != m.valid}
        self._simulate()
        self.studio.timeline.redraw()

    def _simulate(self):
        """Per-frame HUD data from the same counter the live app uses."""
        state, model = self.state, self.model
        analyzer = CustomAnalyzer(model, self.cues)
        for name, text in analyzer.cues.items():
            register_severity(text, "warning" if name == "insufficient_range" else "danger")
        Fs = np.column_stack([fill_and_smooth(state.F[:, d], state.fps, 0.1) for d in range(state.F.shape[1])])
        counter = ProgressCounter(model)
        frames, completions = [], {}
        feedback = "Готов"
        for t in range(len(Fs)):
            result = counter.update(Fs[t], t / state.fps)
            progress = result["progress"]
            errors = []
            if progress is not None and progress >= model.peak_threshold:
                errors = [f"form:{f}:{d}" for f, d in model.check_form(Fs[t])]
            features = {"progress": progress, "frame_errors": errors, "low_confidence": progress is None}
            if result["rep_completed"]:
                mem = result["rep_memory"]
                summary = model.score_rep(mem["max_progress"], mem["peak_features"], mem["end_time"] - mem["start_time"])
                completions[t] = summary
                feedback = build_custom_feedback_from_summary(summary, analyzer)
            elif t not in completions:
                feedback = build_custom_live_feedback(features, counter.state, analyzer)
            cur = counter._cur
            frames.append({"reps": counter.reps, "phase": counter.state, "progress": progress,
                           "best": cur["max_progress"] if cur else None, "feedback": feedback,
                           "visible": bool(state.visible[t].any()) if state.visible is not None else True})
        self.timeline_frames = frames
        self._completions = completions
        self.anim = HudAnim(session_started_at=time.perf_counter() - 60.0, perf_warned_at=float("inf"))

    def on_play(self):
        self.anim = HudAnim(session_started_at=time.perf_counter() - 60.0, perf_warned_at=float("inf"))
        self._last_played = self.studio.playhead
        self.run_button.set_text(S["test.stop"])

    def on_pause(self):
        self._last_played = None
        if hasattr(self, "run_button") and self.run_button.winfo_exists():
            self.run_button.set_text(S["test.run"])

    def render(self, frame_index: int):
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index) if cache else None
        if frame is None or self.model is None or not self.timeline_frames:
            return super().render(frame_index)
        state = self.state
        now = time.perf_counter()
        if self.studio.playing and self._last_played is not None:
            for t in range(self._last_played + 1, frame_index + 1):
                if t in self._completions:
                    summary = self._completions[t]
                    self.anim.on_rep_completed(summary["label"], summary["score"], now)
            self._last_played = frame_index
        info = self.timeline_frames[min(frame_index, len(self.timeline_frames) - 1)]
        label_text = (state.short_label or state.name or S["studio.title"]).upper()[:14]

        def draw(img, k):
            if state.kpts is not None and state.visible[frame_index].any():
                draw_pose(img, state.kpts[frame_index] * cache.scale * k, state.conf[frame_index], "custom",
                          visible=state.visible[frame_index])
            hud_state = HudState(
                exercise="custom:preview", menu_open=False, hovered=None, source_mode="video",
                video_pos_sec=frame_index / state.fps, video_len_sec=state.n_frames / state.fps,
                reps=info["reps"], phase=info["phase"], person_visible=info["visible"],
                feedback_text=info["feedback"], feedback_severity=feedback_severity(info["feedback"]),
                rep_angle=None, rep_min_angle=None, top_threshold=0.0, target_angle=0.0, frame_errors=(),
                hints_mode="off", exercise_label=label_text, progress_mode=True, progress=info["progress"],
                best_progress=info["best"], peak_threshold=self.model.peak_threshold)
            render_hud(img, hud_state, self.anim, now)

        self.studio.view.show(frame, draw)

    # ------------------------------------------------------------ panel
    def build_panel(self, parent):
        self.parent = parent
        if self.saved_exercise is not None:
            self._build_success(parent)
            return
        label(parent, S["test.title"], "title").pack(anchor="w", pady=(0, 12))
        self.run_button = Button(parent, S["test.run"], self.studio.toggle_play, kind="secondary", width=300, height=36)
        self.run_button.pack(anchor="w", pady=(0, 12))
        self.result_card = Card(parent)
        self.result_card.pack(fill="x")
        self.strict_frame = tk.Frame(parent, bg=parent["bg"])
        self.strict_frame.pack(fill="x", pady=(14, 0))
        self.form = tk.Frame(parent, bg=parent["bg"])
        self.form.pack(fill="x", pady=(16, 0))
        self.studio.root.after(10, self._fill_panel)

    def _fill_panel(self):
        if self.model is None:
            label(self.result_card.body, S["fit_error"]["no_clear_motion"], "body", bg=theme.PANEL, wrap=280).pack()
            return
        self._build_result()
        self._build_strictness()
        self._build_form()

    def _build_result(self):
        body = self.result_card.body
        for child in body.winfo_children():
            child.destroy()
        r = self.report
        if r["ok"]:
            row = tk.Frame(body, bg=theme.PANEL)
            row.pack(fill="x")
            StatusIcon(row, "ok", size=26).pack(side="left", anchor="n")
            text = tk.Frame(row, bg=theme.PANEL)
            text.pack(side="left", padx=(10, 0))
            label(text, S["test.ok"].format(m=r["matched"], n=r["marked_valid"]), "subtitle", bg=theme.PANEL).pack(anchor="w")
            if r["marked_invalid"]:
                label(text, S["test.ok_sub"] + " ✓", "body", fg=theme.STUDIO_MUTED, bg=theme.PANEL).pack(anchor="w")
            return
        head = tk.Frame(body, bg=theme.PANEL)
        head.pack(fill="x", pady=(0, 6))
        StatusIcon(head, "warn", size=22).pack(side="left")
        label(head, S["test.problems"], "label_large", bg=theme.PANEL).pack(side="left", padx=(8, 0))
        for text, frame in self._problems():
            row = tk.Frame(body, bg=theme.PANEL)
            row.pack(fill="x", pady=2)
            label(row, text, "body", bg=theme.PANEL, wrap=200).pack(side="left")
            link = tk.Label(row, text=S["test.show"], font=FONTS["label"], fg=theme.STUDIO_ACCENT, bg=theme.PANEL,
                            cursor="hand2")
            link.pack(side="right")
            link.bind("<Button-1>", lambda e, f=frame: self.studio.seek(f))
        Button(body, S["test.back_to_mark"], lambda: self.studio.go_to(4), kind="secondary", bg=theme.PANEL,
               height=34, padx=14).pack(anchor="w", pady=(10, 0))

    def _problems(self):
        state, r = self.state, self.report
        detected = r["detected"]
        problems = []
        for i, m in enumerate(state.marks):
            hit = any(a <= m.peak <= b for a, b in detected)
            if m.valid and not hit:
                problems.append((S["test.missed"].format(i=i + 1), m.peak))
            elif not m.valid and hit:
                problems.append((S["test.counted_invalid"].format(i=i + 1), m.peak))
        for a, b in detected:
            if not any(a <= m.peak <= b for m in state.marks):
                problems.append((S["test.extra"].format(time=format_timecode(a / state.fps)), a))
        return problems

    def _build_strictness(self):
        frame = self.strict_frame
        for child in frame.winfo_children():
            child.destroy()
        label(frame, S["test.strictness"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w")
        Slider(frame, STRICT_MIN, self.strict_max, self.model.peak_threshold, self._on_strictness).pack(
            anchor="w", pady=(4, 0))
        ends = tk.Frame(frame, bg=frame["bg"])
        ends.pack(fill="x")
        label(ends, S["test.lighter"], "body_small", fg=theme.STUDIO_MUTED).pack(side="left")
        label(ends, S["test.stricter"], "body_small", fg=theme.STUDIO_MUTED).pack(side="right", padx=(0, 20))

    def _on_strictness(self, value: float):
        self.state.peak_threshold = value
        self.model.peak_threshold = value
        self._revalidate()
        self._build_result()
        self._update_save()
        self.studio.show_frame()
        self.studio.autosave()

    def _build_form(self):
        form, state = self.form, self.state
        label(form, S["test.name"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w")
        self.name_var = tk.StringVar(value=state.name)
        name_entry = entry_widget(form, self.name_var, width=34)
        name_entry.pack(anchor="w", fill="x", pady=(4, 2))
        self.name_error = label(form, "", "body_small", fg=theme.INVALID)
        self.name_error.pack(anchor="w")
        label(form, S["test.short"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(6, 0))
        self.short_var = tk.StringVar(value=state.short_label)
        short_entry = entry_widget(form, self.short_var, width=34)
        short_entry.pack(anchor="w", fill="x", pady=(4, 8))
        self.name_var.trace_add("write", lambda *a: self._on_name())
        self.short_var.trace_add("write", lambda *a: self._on_short())

        label(form, S["test.view"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(4, 4))
        SegmentedControl(form, [("front", S["rec.view_front"]), ("side", S["rec.view_side"])], state.camera_view,
                         self._set_view).pack(anchor="w")

        self.cues_open = False
        self.cues_toggle = tk.Label(form, text=S["test.cues"] + " ▼", font=FONTS["label"], fg=theme.STUDIO_TEXT,
                                    bg=form["bg"], cursor="hand2")
        self.cues_toggle.pack(anchor="w", pady=(14, 4))
        self.cues_toggle.bind("<Button-1>", lambda e: self._toggle_cues())
        self.cues_frame = tk.Frame(form, bg=form["bg"])
        self.cues_frame.pack(anchor="w", fill="x")

        self.save_warning = label(form, "", "body_small", fg=theme.WARN, wrap=300)
        self.save_warning.pack(anchor="w", pady=(12, 0))
        self.save_button = Button(form, S["test.save"], self.save, kind="primary", width=300, height=44)
        self.save_button.pack(anchor="w", pady=(6, 10))
        self._update_save()

    def _toggle_cues(self):
        self.cues_open = not self.cues_open
        self.cues_toggle.configure(text=S["test.cues"] + (" ▲" if self.cues_open else " ▼"))
        for child in self.cues_frame.winfo_children():
            child.destroy()
        if not self.cues_open:
            return
        for key in self.cues:
            caption = S["test.cue_finish"] if key == "insufficient_range" else \
                driver_joint_name(key.split(":", 1)[1]).capitalize()
            label(self.cues_frame, caption, "body_small", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(4, 0))
            var = tk.StringVar(value=self.cues[key])
            var.trace_add("write", lambda *a, k=key, v=var: self._set_cue(k, v.get()))
            entry_widget(self.cues_frame, var, width=34).pack(anchor="w", fill="x", pady=(2, 0))

    def _set_cue(self, key, text):
        self.cues[key] = text
        self.state.cues[key] = text
        self.studio.autosave()

    def _set_view(self, value):
        self.state.camera_view = value
        self.studio.autosave()

    def _on_name(self):
        state = self.state
        state.name = self.name_var.get()
        if not state.short_label_edited:
            self.short_var.set(state.name.strip().upper()[:14])
        self._update_save()
        self.studio.autosave()

    def _on_short(self):
        state = self.state
        value = self.short_var.get()
        if value != state.name.strip().upper()[:14]:
            state.short_label_edited = True
        state.short_label = value
        self.studio.autosave()

    def _name_problem(self) -> Optional[str]:
        name = self.state.name.strip()
        if not (2 <= len(name) <= 32):
            return S["test.name_len"]
        if self.studio.store.name_taken(name, ignore_id=self.state.editing_id, builtin_names=BUILTIN_NAMES):
            return S["test.name_taken"]
        return None

    def _update_save(self):
        if not hasattr(self, "save_button"):
            return
        problem = self._name_problem()
        typed = bool(self.state.name.strip())
        self.name_error.configure(text=problem if (problem and typed) else "")
        self.save_button.set_enabled(problem is None)
        ok = self.report is not None and self.report["ok"]
        self.save_button.set_text(S["test.save"] if ok else S["test.save_anyway"])
        self.save_warning.configure(text="" if ok else S["test.save_warning"])

    # ------------------------------------------------------------ save
    def _thumbnail(self, path: str):
        state = self.state
        valid = state.valid_marks()
        frame_index = valid[0].peak if valid else 0
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index)
        h, w = frame.shape[:2]
        k = max(THUMB_SIZE[0] / w, THUMB_SIZE[1] / h)
        img = cv2.resize(frame, (int(w * k) + 1, int(h * k) + 1), interpolation=cv2.INTER_AREA)
        if state.kpts is not None:
            draw_pose(img, state.kpts[frame_index] * cache.scale * k, state.conf[frame_index], "custom",
                      visible=state.visible[frame_index])
        y0, x0 = (img.shape[0] - THUMB_SIZE[1]) // 2, (img.shape[1] - THUMB_SIZE[0]) // 2
        cv2.imwrite(path, img[y0:y0 + THUMB_SIZE[1], x0:x0 + THUMB_SIZE[0]], [int(cv2.IMWRITE_JPEG_QUALITY), 88])

    def save(self):
        if self._name_problem() is not None or self.model is None:
            return
        state, store = self.state, self.studio.store
        self.save_button.set_text(S["test.saving"])
        self.save_button.set_enabled(False)
        self.studio.root.update_idletasks()
        name = state.name.strip()
        exercise_id = state.editing_id or store.new_id(name)
        thumb_path = str(state.draft_dir / "thumb.jpg")
        self._thumbnail(thumb_path)
        exercise = CustomExercise(
            id=exercise_id, name=name, short_label=(state.short_label.strip() or name.upper())[:14],
            model=self.model, marks=list(state.marks), camera_view=state.camera_view,
            excluded=sorted(state.excluded), cues=dict(self.cues),
            validation={k: v for k, v in self.report.items() if k != "detected"},
            clip={"file": "clip.mp4", "fps": state.fps, "n_frames": state.n_frames, "source": state.source,
                  "edit": state.edit.to_json() if state.edit else None},
        )
        if state.created_at:
            exercise.created_at = state.created_at
        store.save(exercise, files={"clip.mp4": str(state.clip_path), "keypoints.npz": str(state.keypoints_path),
                                    "thumb.jpg": thumb_path})
        self.studio.registry.refresh()
        self.studio.saved = True
        store.delete_draft(state.draft_dir)
        self.saved_exercise = exercise
        self.studio.pause()
        self.studio.panel.clear()
        self._build_success(self.studio.panel.inner)

    def _build_success(self, parent):
        exercise = self.saved_exercise
        holder = tk.Frame(parent, bg=parent["bg"])
        holder.pack(fill="x", pady=(80, 0))
        StatusIcon(holder, "ok", size=48).pack()
        label(holder, S["test.saved"].format(name=exercise.name), "title").pack(pady=(14, 18))
        Button(holder, S["test.train_now"], lambda: self.studio.finish(("train", exercise.key)), kind="primary",
               width=260, height=44).pack(pady=(0, 8))
        Button(holder, S["test.to_library"], lambda: self.studio.finish(("library", None)), kind="secondary",
               width=260).pack()

    # ------------------------------------------------------------ navigation & keys
    def can_next(self):
        return False, ""

    def on_key(self, event) -> bool:
        if event.state & 0x0004 and (event.keycode == VK["S"] or event.keysym.lower() == "s"):
            self.save()
            return True
        return False
