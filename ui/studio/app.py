"""
StudioWindow: the Exercise Studio shell (spec §5): header with stepper, video
viewport, side panel, timeline dock and footer; step switching, playback,
undo/redo and draft autosave. Steps live in step_*.py.
"""
import shutil
import time
import tkinter as tk
from pathlib import Path
from typing import Optional

from services.video_io import FrameCache, probe_video
from ui import theme
from ui.strings_studio import S, format_timecode
from ui.studio.state import EditList, StudioState
from ui.studio.timeline import Timeline
from ui.studio.video_view import VideoView
from ui.studio.widgets import FONTS, Button, ScrollPanel, ask_choice, font, label
from ui.tk_common import _apply_dark_title_bar

SIDE_W = 340


class StudioWindow:
    def __init__(self, exercise_store, registry, edit_exercise=None):
        from ui.studio.step_analyze import AnalyzeStep
        from ui.studio.step_mark import MarkStep
        from ui.studio.step_record import RecordStep
        from ui.studio.step_test import TestStep
        from ui.studio.step_trim import TrimStep

        self.store = exercise_store
        self.registry = registry
        self.result = None                    # ("train", key) | ("library", None) | None
        self.saved = False
        self.playhead = 0
        self.playing = False
        self._play_from = (0, 0.0)
        self.selected_rep: Optional[int] = None
        self.raw_cache = None
        self.clip_cache = None
        self._autosave_job = None
        self._toast_job = None
        self._poll_job = None
        self._closed = False
        self._resume_draft: Optional[Path] = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(S["studio.edit_title"] if edit_exercise else S["studio.window_title"])
        self.root.configure(bg=theme.APP_BG)
        self.root.minsize(1100, 720)
        w, h = 1280, 800
        x = max(0, (self.root.winfo_screenwidth() - w) // 2)
        y = max(0, (self.root.winfo_screenheight() - h) // 3)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        if edit_exercise is not None:
            self.state = self._state_from_exercise(edit_exercise)
        else:
            self._resume_draft = self.store.latest_draft()
            self.state = StudioState(draft_dir=self.store.new_draft_dir())

        self._build_chrome()
        self.steps = {1: RecordStep(self), 2: TrimStep(self), 3: AnalyzeStep(self), 4: MarkStep(self), 5: TestStep(self)}
        self.current = None
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Key>", self._on_key)
        self.root.bind("<Control-z>", lambda e: self.undo())
        self.root.bind("<Control-y>", lambda e: self.redo())
        self.root.bind("<Control-s>", lambda e: self._forward("save"))

    # ================================================================ setup
    def _state_from_exercise(self, exercise) -> StudioState:
        draft_dir = self.store.new_draft_dir()
        for name in ("clip.mp4", "keypoints.npz"):
            source = exercise.folder / name
            if source.exists():
                shutil.copyfile(source, draft_dir / name)
        shutil.copyfile(exercise.folder / "clip.mp4", draft_dir / "raw.mp4")
        clip = exercise.clip or {}
        state = StudioState(draft_dir=draft_dir)
        state.fps = state.raw_fps = float(clip.get("fps", 30.0))
        state.n_frames = state.raw_n_frames = int(clip.get("n_frames", 0))
        state.edit = EditList(0, state.n_frames - 1)
        state.exported_edit = state.edit.to_json()
        state.source = clip.get("source", "camera")
        state.marks = list(exercise.marks)
        state.excluded = set(exercise.excluded)
        state.name, state.short_label = exercise.name, exercise.short_label
        state.short_label_edited = True
        state.camera_view, state.cues = exercise.camera_view, dict(exercise.cues)
        state.editing_id, state.created_at = exercise.id, exercise.created_at
        state.step, state.max_reached = 4, 5
        if state.load_keypoints():
            state.n_frames = state.raw_n_frames = len(state.kpts)
            state.edit = EditList(0, state.n_frames - 1)
            state.exported_edit = state.edit.to_json()
        info = probe_video(state.clip_path)
        if info:
            state.frame_size = (info[2], info[3])
        if state.F is not None and exercise.model.features:
            state.driver = exercise.model.features[0]
        return state

    def _build_chrome(self):
        root = self.root
        header = tk.Frame(root, bg=theme.APP_BG, height=64)
        header.pack(side="top", fill="x")
        header.pack_propagate(False)
        Button(header, S["nav.to_menu"], self.close, kind="ghost", height=36, padx=12).pack(side="left", padx=(16, 0))
        self.draft_label = label(header, "", "body_small", fg=theme.STUDIO_MUTED)
        self.draft_label.pack(side="right", padx=24)
        self.stepper = tk.Canvas(header, height=40, width=640, bg=theme.APP_BG, highlightthickness=0)
        self.stepper.place(relx=0.5, rely=0.5, anchor="center")
        self.stepper.bind("<ButtonRelease-1>", self._on_stepper_click)

        self.footer = tk.Frame(root, bg=theme.APP_BG, height=64)
        self.footer.pack(side="bottom", fill="x")
        self.footer.pack_propagate(False)
        tk.Frame(self.footer, bg=theme.LINE, height=1).pack(side="top", fill="x")
        self.next_button = Button(self.footer, S["nav.next"].format(next_step=""), self._on_next, kind="primary")
        self.next_button.pack(side="right", padx=(8, 24), pady=11)
        self.back_button = Button(self.footer, S["nav.back"], self._on_back, kind="secondary")
        self.back_button.pack(side="right", pady=11)
        self.hint_label = label(self.footer, "", "body", fg=theme.STUDIO_MUTED)
        self.hint_label.pack(side="left", padx=24)

        self.dock = tk.Frame(root, bg=theme.PANEL)
        transport = tk.Frame(self.dock, bg=theme.PANEL, height=40)
        transport.pack(side="top", fill="x")
        transport.pack_propagate(False)
        self.play_button = Button(transport, "▶", self.toggle_play, kind="ghost", height=32, padx=10, bg=theme.PANEL)
        self.play_button.pack(side="left", padx=(12, 0))
        Button(transport, "⏮", lambda: self.step_frames(-1), kind="ghost", height=32, padx=8, bg=theme.PANEL).pack(side="left")
        Button(transport, "⏭", lambda: self.step_frames(1), kind="ghost", height=32, padx=8, bg=theme.PANEL).pack(side="left")
        self.timecode = label(transport, "", "timecode", fg=theme.STUDIO_TEXT, bg=theme.PANEL)
        self.timecode.pack(side="left", padx=12)
        Button(transport, "+", lambda: self.timeline.zoom(0.6), kind="ghost", height=32, padx=10, bg=theme.PANEL).pack(side="right", padx=(0, 12))
        label(transport, "zoom", "body_small", fg=theme.STUDIO_MUTED, bg=theme.PANEL).pack(side="right")
        Button(transport, "−", lambda: self.timeline.zoom(1.6), kind="ghost", height=32, padx=10, bg=theme.PANEL).pack(side="right")
        self.timeline = Timeline(self.dock, self)
        self.timeline.pack(side="top", fill="x", pady=(0, 6))

        self.body = tk.Frame(root, bg=theme.APP_BG)
        self.body.pack(side="top", fill="both", expand=True, padx=24, pady=16)
        side = tk.Frame(self.body, bg=theme.APP_BG, width=SIDE_W)
        side.pack(side="right", fill="y", padx=(16, 0))
        side.pack_propagate(False)
        self.panel = ScrollPanel(side, theme.APP_BG)
        self.panel.pack(fill="both", expand=True)
        self.view = VideoView(self.body)
        self.view.pack(side="left", fill="both", expand=True)
        self.view.bind("<<ViewResized>>", lambda e: self.show_frame())

        self.toast = tk.Label(root, text="", font=FONTS["label"], bg=theme.PANEL_HOVER, fg=theme.STUDIO_TEXT,
                              padx=16, pady=8)

    # ================================================================ run
    def run(self):
        self.root.update_idletasks()
        _apply_dark_title_bar(self.root)
        self.root.deiconify()
        if self._resume_draft is not None:
            self.root.after(150, self._offer_resume)
        self.go_to(self.state.step)
        self._poll_job = self.root.after(30, self._poll)
        self.root.mainloop()
        return self.result

    def _offer_resume(self):
        draft = self._resume_draft
        choice = ask_choice(self.root, S["studio.title"], S["draft.resume"].format(time=StudioState.draft_time(draft)),
                            [("delete", S["draft.delete"], "secondary"), ("resume", S["draft.continue"], "primary")])
        if choice == "resume":
            try:
                resumed = StudioState.load_draft(draft)
            except (OSError, ValueError, KeyError) as e:
                print(f"[WARN] Could not resume the draft: {e}")
                return
            if self.current:
                self.current.leave()
                self.current = None
            self.store.delete_draft(self.state.draft_dir)
            self.state = resumed
            self.raw_cache = self.clip_cache = None
            self.go_to(self.state.step)
        elif choice == "delete":
            self.store.delete_draft(draft)

    def close(self):
        if self.current is not None and self.state.has_raw and not self.saved:
            choice = ask_choice(self.root, S["close.title"], S["close.body"],
                                [("cancel", S["close.cancel"], "ghost"), ("discard", S["close.discard"], "destructive"),
                                 ("keep", S["close.keep"], "primary")])
            if choice in (None, "cancel"):
                return
            if choice == "keep":
                self.state.save_draft()
            else:
                self._discard_draft = True
        else:
            self._discard_draft = not self.state.has_raw or self.saved
        self._shutdown()

    def finish(self, result):
        """Closes the Studio after saving (Train now / To library)."""
        self.result = result
        self._discard_draft = True
        self._shutdown()

    def _shutdown(self):
        self._closed = True
        for job in (self._poll_job, self._autosave_job, self._toast_job):
            if job is not None:
                self.root.after_cancel(job)
        if self.current is not None:
            self.current.leave()
            self.current = None
        for cache in (self.raw_cache, self.clip_cache):
            if cache is not None:
                cache.close()
        if getattr(self, "_discard_draft", False):
            self.store.delete_draft(self.state.draft_dir)
        self.root.destroy()

    # ================================================================ steps
    def go_to(self, number: int):
        if self.current is not None:
            self.current.leave()
        self.pause()
        self.state.step = number
        self.state.max_reached = max(self.state.max_reached, number)
        self.current = self.steps[number]
        self.panel.clear()
        self.current.build_panel(self.panel.inner)
        if self.current.dock:
            self.dock.pack(side="bottom", fill="x", before=self.body)
            self.timeline.set_mode(self.current.dock)
        else:
            self.dock.pack_forget()
        self.current.enter()
        self.draw_stepper()
        self.update_footer()
        self.show_frame()
        self.autosave()

    def draw_stepper(self):
        c = self.stepper
        c.delete("all")
        x = 12
        self._stepper_hits = []
        for n in range(1, 6):
            done = n < self.state.step and n <= self.state.max_reached
            current = n == self.state.step
            cy = 20
            if done:
                c.create_oval(x, cy - 12, x + 24, cy + 12, fill=theme.STUDIO_ACCENT, outline="")
                c.create_line(x + 7, cy, x + 11, cy + 4, x + 18, cy - 4, fill=theme.APP_BG, width=2, capstyle="round")
            elif current:
                c.create_oval(x + 1, cy - 11, x + 23, cy + 11, outline=theme.STUDIO_ACCENT, width=2)
                c.create_text(x + 12, cy, text=str(n), font=FONTS["label"], fill=theme.STUDIO_ACCENT)
            else:
                c.create_oval(x, cy - 12, x + 24, cy + 12, outline=theme.LINE, width=1)
                c.create_text(x + 12, cy, text=str(n), font=FONTS["label"], fill=theme.STUDIO_MUTED)
            text = S["step"][n]
            c.create_text(x + 32, cy, text=text, anchor="w", font=FONTS["label_large"],
                          fill=theme.STUDIO_TEXT if (done or current) else theme.STUDIO_MUTED)
            width = 32 + FONTS_MEASURE(text) + 10
            self._stepper_hits.append((x, x + width, n, done))
            x += width
            if n < 5:
                c.create_line(x, cy, x + 24, cy, fill=theme.STUDIO_ACCENT if done else theme.LINE)
                x += 34
        c.configure(width=x + 12)

    def _on_stepper_click(self, event):
        for x0, x1, n, done in getattr(self, "_stepper_hits", []):
            if x0 <= event.x <= x1 and done:
                self.go_to(n)
                return

    def update_footer(self):
        if self.current is None:
            return
        ok, hint = self.current.can_next()
        self.hint_label.configure(text=hint, fg=theme.STUDIO_MUTED)
        if self.state.step < 5:
            self.next_button.set_text(S["nav.next"].format(next_step=S["step"][self.state.step + 1]) + " ›")
            self.next_button.set_enabled(ok)
            if not self.next_button.winfo_ismapped():
                self.next_button.pack(side="right", padx=(8, 24), pady=11)
        else:
            self.next_button.pack_forget()
        # the last step has no "Next": keep Back off the window edge
        self.back_button.pack_configure(padx=(0, 0 if self.state.step < 5 else 24))
        self.back_button.set_enabled(self.state.step > 1)

    def set_footer_progress(self, text: Optional[str]):
        """Worker progress line in the footer (export, import)."""
        if text is None:
            self.update_footer()
        else:
            self.hint_label.configure(text=text, fg=theme.STUDIO_TEXT)
            self.next_button.set_enabled(False)

    def _on_next(self):
        if self.current and self.current.can_next()[0]:
            self.current.next()

    def _on_back(self):
        if self.state.step > 1:
            self.go_to(self.state.step - 1)

    # ================================================================ media
    def timeline_cache(self):
        return self.raw_cache if (self.current and not self.current.plays_clip) else self.clip_cache

    def timeline_frame_count(self) -> int:
        cache = self.timeline_cache()
        if self.current and not self.current.plays_clip:
            return self.state.raw_n_frames or (cache.total if cache else 0)
        return self.state.n_frames or (cache.total if cache else 0)

    def timeline_fps(self) -> float:
        if self.current and not self.current.plays_clip:
            return self.state.raw_fps or 30.0
        return self.state.fps or 30.0

    def timeline_processing_head(self):
        return getattr(self.current, "processing_head", None)

    def ensure_raw_cache(self):
        if self.raw_cache is None or self.raw_cache.path != str(self.state.raw_path):
            if self.raw_cache is not None:
                self.raw_cache.close()
            self.raw_cache = FrameCache(self.state.raw_path)
        return self.raw_cache

    def ensure_clip_cache(self, reload: bool = False):
        if reload and self.clip_cache is not None:
            self.clip_cache.close()
            self.clip_cache = None
        if self.clip_cache is None and self.state.clip_path.exists():
            self.clip_cache = FrameCache(self.state.clip_path)
        return self.clip_cache

    # ================================================================ playback
    def seek(self, frame: int, redraw_timeline: bool = True):
        total = self.timeline_frame_count()
        self.playhead = int(max(0, min(max(0, total - 1), frame)))
        self.timeline.ensure_visible(self.playhead)
        self.show_frame()
        if redraw_timeline and self.current and self.current.dock:
            self.timeline.redraw()

    def show_frame(self):
        if self.current is None:
            return
        self.current.render(self.playhead)
        fps = self.timeline_fps()
        total = self.timeline_frame_count()
        self.timecode.configure(text=f"{format_timecode(self.playhead / fps)} / {format_timecode(max(0, total - 1) / fps)}")

    def toggle_play(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if self.current is None or not self.current.dock:
            return
        total = self.timeline_frame_count()
        if self.playhead >= total - 1:
            self.playhead = 0
        self.playing = True
        self._play_from = (self.playhead, time.perf_counter())
        self.play_button.set_text("❚❚")
        if hasattr(self.current, "on_play"):
            self.current.on_play()

    def pause(self):
        if self.playing:
            self.playing = False
            self.play_button.set_text("▶")
            if hasattr(self.current, "on_pause"):
                self.current.on_pause()

    def step_frames(self, delta: int):
        self.pause()
        self.seek(self.playhead + delta)

    def _advance_playback(self):
        start_frame, started = self._play_from
        fps = self.timeline_fps()
        target = start_frame + int((time.perf_counter() - started) * fps)
        target = getattr(self.current, "playback_frame", lambda f: f)(target)
        total = self.timeline_frame_count()
        if target >= total - 1 or target < 0:
            self.seek(total - 1)
            self.pause()
            return
        if target != self.playhead:
            self.seek(target)

    def _poll(self):
        try:
            if self.current is not None:
                self.current.tick()
                if self.playing:
                    self._advance_playback()
        finally:
            if not self._closed:
                self._poll_job = self.root.after(30, self._poll)

    # ================================================================ changes, undo, autosave
    def begin_change(self):
        self.state.push_undo()

    def end_change(self):
        self.on_state_changed()

    def change(self, fn):
        self.begin_change()
        fn()
        self.end_change()

    def on_state_changed(self):
        if self.selected_rep is not None and self.selected_rep >= len(self.state.marks):
            self.selected_rep = None
        if self.current:
            self.current.on_state_changed()
        self.timeline.redraw()
        self.update_footer()
        self.autosave()

    def undo(self):
        if self.state.undo():
            self.on_state_changed()
            self.show_frame()

    def redo(self):
        if self.state.redo():
            self.on_state_changed()
            self.show_frame()

    def autosave(self):
        if self._autosave_job is not None:
            self.root.after_cancel(self._autosave_job)
        self._autosave_job = self.root.after(1000, self._save_draft_now)

    def _save_draft_now(self):
        self._autosave_job = None
        if self.saved or not self.state.has_raw:
            return
        try:
            self.state.save_draft()
            self.draft_label.configure(text="✓ " + S["draft.saved"])
        except OSError as e:
            print(f"[WARN] Draft autosave failed: {e}")

    def show_toast(self, text: str, action_text: Optional[str] = None, action=None, ms: int = 3500):
        if self._toast_job:
            self.root.after_cancel(self._toast_job)
        for child in self.toast.winfo_children():
            child.destroy()
        self.toast.configure(text=text)
        if action_text and action:
            link = tk.Label(self.toast, text=action_text, font=FONTS["label"], bg=theme.PANEL_HOVER,
                            fg=theme.STUDIO_ACCENT, cursor="hand2")
            link.place(relx=1.0, rely=0.5, anchor="e", x=-12)
            link.bind("<Button-1>", lambda e: (action(), self.toast.place_forget()))
            self.toast.configure(text=text + " " * (len(action_text) + 6))
        self.toast.place(relx=0.5, rely=1.0, anchor="s", y=-80)
        self.toast.lift()
        self._toast_job = self.root.after(ms, self.toast.place_forget)

    # ================================================================ forwarded to steps
    def _forward(self, name, *args):
        handler = getattr(self.current, name, None)
        if handler:
            return handler(*args)

    def drag_trim(self, which, frame):
        self._forward("drag_trim", which, frame)

    def restore_cut(self, index):
        self._forward("restore_cut", index)

    def on_selection_changed(self):
        self._forward("on_selection_changed")

    def select_rep(self, index, seek=True):
        self.selected_rep = index
        if index is not None and seek and index < len(self.state.marks):
            self.seek(self.state.marks[index].peak, redraw_timeline=False)
        self._forward("on_rep_selected")
        self.timeline.redraw()

    def drag_handle(self, index, which, frame):
        self._forward("drag_handle", index, which, frame)

    def add_rep_at(self, frame):
        self._forward("add_rep_at", frame)

    def show_rep_menu(self, index, x, y):
        self._forward("show_rep_menu", index, x, y)

    # ================================================================ keyboard
    def _on_key(self, event):
        if isinstance(event.widget, tk.Entry):
            return
        if self.current and self.current.on_key(event):
            return "break"
        shift = bool(event.state & 0x0001)
        if event.keysym == "space" and self.current and self.current.dock:
            self.toggle_play()
            return "break"
        if event.keysym in ("Left", "Right") and self.current and self.current.dock:
            step = int(round(self.timeline_fps())) if shift else 1
            self.step_frames(step if event.keysym == "Right" else -step)
            return "break"


def FONTS_MEASURE(text: str) -> int:
    return font("label_large").measure(text)


def run_studio(exercise_store, registry, edit_exercise=None):
    return StudioWindow(exercise_store, registry, edit_exercise).run()
