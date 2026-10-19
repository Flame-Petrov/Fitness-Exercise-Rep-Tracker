"""Step 1 — Record: record with the camera or upload a video (spec §6.1)."""
import threading
import time
import tkinter as tk
from tkinter import filedialog

import cv2
import numpy as np

from services.pose_batch import GuideWorker, preload_estimator
from services.video_io import CameraRecorder, Worker, import_video_job
from ui import theme
from ui.hud import text_bitmap
from ui.overlay import draw_pose
from ui.primitives import blit_rgba
from ui.strings_studio import S, format_timecode
from ui.studio.base import Step
from ui.studio.state import EditList
from ui.studio.step_trim import key_is
from ui.studio.widgets import Button, Card, SegmentedControl, StatusIcon, label

COUNTDOWN_SEC = 3
MIN_RECORD_SEC = 3.0
GUIDE_HEIGHT = 0.6     # framing guide: dashed box at 60 % of the frame height


def _beep():
    try:
        import winsound
        threading.Thread(target=winsound.Beep, args=(880, 90), daemon=True).start()
    except (ImportError, RuntimeError):
        pass


def _dashed_rect(img, x0, y0, x1, y1, color, thickness=2, dash=14, gap=10):
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        length = int(np.hypot(bx - ax, by - ay))
        for s in range(0, length, dash + gap):
            e = min(length, s + dash)
            p = (int(ax + (bx - ax) * s / length), int(ay + (by - ay) * s / length))
            q = (int(ax + (bx - ax) * e / length), int(ay + (by - ay) * e / length))
            cv2.line(img, p, q, color, thickness, cv2.LINE_AA)


class RecordStep(Step):
    number = 1
    dock = None
    plays_clip = False

    def __init__(self, studio):
        super().__init__(studio)
        self.recorder = None
        self.guide = None
        self.countdown_started = None
        self._last_beep = None
        self.import_worker = None
        self.error_text = ""
        self._last_frame_id = -1
        self.arming = False            # camera switched on by "record": count down once it's ready
        self._preview_shown = False    # the uploaded / recorded clip's first frame is on screen

    # ------------------------------------------------------------ lifecycle
    def enter(self):
        # The camera stays off until the user starts a recording; an uploaded video never needs it.
        preload_estimator()
        self._preview_shown = False
        if not self.state.has_raw:
            self._show_idle()

    def leave(self):
        self.countdown_started = None
        self.arming = False
        if self.recorder is not None and self.recorder.recording:
            self._finish_recording()
        self._stop_camera()
        if self.import_worker is not None:
            self.import_worker.stop()
            self.import_worker = None
        self.studio.view.message("")

    def _start_camera(self):
        if self.recorder is None:
            self.recorder = CameraRecorder()
            self.guide = GuideWorker(self.recorder)
            self.studio.view.message(S["rec.starting"])

    def _stop_camera(self):
        self.arming = False
        if self.guide is not None:
            self.guide.close()
            self.guide = None
        if self.recorder is not None:
            self.recorder.close()
            self.recorder = None
            self._last_frame_id = -1
            self.studio.view.show(None)   # drop the last camera frame

    def _show_idle(self):
        self.studio.view.show(None)
        self.studio.view.message(S["rec.idle"])

    # ------------------------------------------------------------ panel
    def build_panel(self, parent):
        label(parent, S["rec.title"], "title").pack(anchor="w", pady=(0, 14))
        checks = tk.Frame(parent, bg=parent["bg"])
        checks.pack(anchor="w", fill="x")
        self.check_icons = []
        for i, text in enumerate(S["rec.check"]):
            row = tk.Frame(checks, bg=parent["bg"])
            row.pack(anchor="w", fill="x", pady=3)
            icon = StatusIcon(row, "info" if i else "warn", size=16)
            icon.pack(side="left", anchor="n", pady=2)
            label(row, text, "body", fg=theme.STUDIO_TEXT if i == 0 else theme.STUDIO_MUTED,
                  wrap=SIDE_TEXT_W).pack(side="left", padx=(8, 0))
            self.check_icons.append(icon)

        label(parent, S["rec.view"], "label", fg=theme.STUDIO_MUTED).pack(anchor="w", pady=(18, 6))
        self.view_control = SegmentedControl(parent, [("front", S["rec.view_front"]), ("side", S["rec.view_side"])],
                                             self.state.camera_view, self._set_view)
        self.view_control.pack(anchor="w")

        self.record_button = Button(parent, S["rec.start"], self.toggle_record, kind="primary", height=48, width=SIDE_BTN_W)
        self.record_button.pack(anchor="w", pady=(22, 8))
        self.upload_button = Button(parent, S["rec.upload"], self.upload, kind="secondary", width=SIDE_BTN_W)
        self.upload_button.pack(anchor="w")

        self.error_label = label(parent, self.error_text, "body", fg=theme.INVALID, wrap=SIDE_TEXT_W)
        self.error_label.pack(anchor="w", pady=(12, 0))
        self.retry_button = Button(parent, S["rec.retry"], self._retry_camera, kind="secondary")

        self.preview_holder = tk.Frame(parent, bg=parent["bg"])
        self.preview_holder.pack(anchor="w", fill="x", pady=(14, 0))
        self._refresh_preview_card()

    def _refresh_preview_card(self):
        for child in self.preview_holder.winfo_children():
            child.destroy()
        if not self.state.has_raw:
            return
        card = Card(self.preview_holder)
        card.pack(fill="x")
        duration = self.state.raw_n_frames / max(1.0, self.state.raw_fps)
        label(card.body, S["rec.preview"].format(time=format_timecode(duration, False), fps=round(self.state.raw_fps)),
              "label_large", bg=theme.PANEL).pack(anchor="w")
        Button(card.body, S["rec.redo"], self.redo_recording, kind="secondary", bg=theme.PANEL, height=34,
               padx=14).pack(anchor="w", pady=(10, 0))

    def _set_view(self, value):
        self.state.camera_view = value
        self.studio.autosave()

    def _show_error(self, text):
        self.error_text = text
        self.error_label.configure(text=text)

    def _retry_camera(self):
        self.retry_button.pack_forget()
        self._show_error("")
        self._stop_camera()
        self._start_camera()
        self.arming = True
        self._update_record_button()

    def _cancel_record(self):
        self.countdown_started = None
        self._stop_camera()
        self._update_record_button()
        if self.state.has_raw:
            self._preview_shown = False
        else:
            self._show_idle()

    # ------------------------------------------------------------ recording
    def toggle_record(self):
        if self.countdown_started is not None or self.arming:
            self._cancel_record()
            return
        if self.recorder is not None and self.recorder.recording:
            self._finish_recording()
            return
        self._show_error("")
        self.retry_button.pack_forget()
        self._start_camera()
        self.arming = True
        self._update_record_button()

    def _begin_countdown(self):
        self.arming = False
        self.countdown_started = time.perf_counter()
        self._last_beep = None
        self._update_record_button()

    def redo_recording(self):
        self.state.clear_recording()
        if self.studio.raw_cache is not None:
            self.studio.raw_cache.close()     # its reader thread holds raw.mp4 open
            self.studio.raw_cache = None
        if self.state.raw_path.exists():
            self.state.raw_path.unlink()
        self._refresh_preview_card()
        self._show_idle()
        self.studio.update_footer()

    def _begin_capture(self):
        self.countdown_started = None
        self.state.clear_recording()
        self.recorder.start_recording(self.state.raw_path, self.state.raw_timestamps_path)
        self._update_record_button()

    def _finish_recording(self):
        result = self.recorder.stop_recording()
        if not result or result["duration"] < MIN_RECORD_SEC:
            self._cancel_record()
            self._show_error(S["rec.too_short"])
            return
        self._update_record_button()
        self._accept_raw(result, "camera")

    def _accept_raw(self, info, source):
        state = self.state
        state.clear_recording()
        state.source = source
        state.raw_fps = float(info["fps"])
        state.raw_n_frames = int(info["n_frames"])
        state.edit = EditList(0, state.raw_n_frames - 1)
        self.studio.raw_cache = None
        self._stop_camera()
        self._preview_shown = False    # tick() shows the first frame once the cache has it
        self._refresh_preview_card()
        self.studio.update_footer()
        self.studio.autosave()
        self.studio.show_frame()

    def _update_record_button(self):
        busy = self.arming or self.countdown_started is not None or (self.recorder is not None and self.recorder.recording)
        self.record_button.set_text(S["rec.stop"] if busy else S["rec.start"])
        self.upload_button.set_enabled(not busy)

    def upload(self):
        path = filedialog.askopenfilename(parent=self.studio.root, title=S["rec.upload"], filetypes=[
            ("Video files", "*.mp4 *.avi *.mov *.mkv *.wmv *.webm"), ("All files", "*.*")])
        if not path:
            return
        self._stop_camera()
        self.studio.view.message(S["rec.importing"].format(pct=0))
        self.import_worker = Worker(import_video_job, path, str(self.state.raw_path), str(self.state.raw_timestamps_path))

    # ------------------------------------------------------------ per frame
    def tick(self):
        if self.import_worker is not None:
            for kind, payload in self.import_worker.drain():
                if kind == "progress":
                    self.studio.set_footer_progress(S["rec.importing"].format(pct=payload))
                elif kind == "done":
                    self.import_worker = None
                    self.studio.view.message("")
                    self._accept_raw(payload, "file")
                    return
                elif kind == "error":
                    self.import_worker = None
                    self.studio.view.message("")
                    self._show_error(S["rec.import_failed"])
                    self.studio.update_footer()
                    return

        recorder = self.recorder
        if recorder is None:
            # the frame cache decodes in the background: show the first frame as soon as it exists
            if self.state.has_raw and not self._preview_shown and self.import_worker is None:
                cache = self.studio.ensure_raw_cache()
                if cache.ready:
                    self._preview_shown = True
                    self.studio.view.message("")
                    self.studio.show_frame()
            return
        if recorder.state == "error" and not self.retry_button.winfo_ismapped():
            self.arming = False
            self._update_record_button()
            self.studio.view.message("")
            self._show_error(S["rec.no_camera"])
            self.retry_button.pack(anchor="w", pady=(8, 0), after=self.error_label)
            return
        if self.arming and recorder.state == "ready":
            self._begin_countdown()

        if self.countdown_started is not None:
            elapsed = time.perf_counter() - self.countdown_started
            second = int(elapsed)
            if second != self._last_beep and second < COUNTDOWN_SEC:
                self._last_beep = second
                _beep()
            if elapsed >= COUNTDOWN_SEC:
                self._begin_capture()

        if recorder.recording is False and self.record_button._text == S["rec.stop"] \
                and self.countdown_started is None and recorder.result is not None:
            self._finish_recording()   # hit the 60 s limit

        if self.guide is not None:
            self.check_icons[0].set("ok" if self.guide.full_body else "warn")

        frame_id, _ = recorder.latest()
        if frame_id != self._last_frame_id:
            self._last_frame_id = frame_id
            self.studio.view.message("")
            self.render(0)

    def render(self, frame_index):
        recorder = self.recorder
        if recorder is not None:
            _, frame = recorder.latest()
            if frame is None:
                return
            self.studio.view.show(cv2.flip(frame, 1), self._draw_camera_overlay)
            return
        if self.state.has_raw:
            cache = self.studio.ensure_raw_cache()
            self.studio.view.show(cache.get(0))
        elif self.import_worker is None:
            self._show_idle()      # re-centres the message when the view is resized

    def _draw_camera_overlay(self, img, k):
        h, w = img.shape[:2]
        u = max(0.75, min(1.5, h / 720))
        guide = self.guide
        ok = guide is not None and guide.full_body
        if guide is not None and guide.kpts is not None:
            kpts = guide.kpts.copy()
            kpts[:, 0] = (w / k) - kpts[:, 0]     # mirrored preview
            draw_pose(img, kpts * k, guide.conf, "custom", visible=guide.conf >= 0.3)

        gh = int(h * GUIDE_HEIGHT)
        gw = int(gh * 0.55)
        x0, y0 = (w - gw) // 2, (h - gh) // 2
        color = theme.bgr(theme.ACCENT) if ok else tuple(int(c * 0.55) for c in theme.bgr(theme.TEXT))
        _dashed_rect(img, x0, y0, x0 + gw, y0 + gh, color, thickness=2)
        caption, baseline = text_bitmap(S["rec.guide_ok"] if ok else S["rec.guide"], ("semibold", 15 * u),
                                        theme.ACCENT if ok else theme.TEXT, shadow=theme.TEXT_SHADOW)
        blit_rgba(img, caption, (w - caption.shape[1]) / 2, y0 + gh + 10 * u)

        if self.countdown_started is not None:
            remaining = COUNTDOWN_SEC - int(time.perf_counter() - self.countdown_started)
            radius = int(100 * u)
            overlay = img.copy()
            cv2.circle(overlay, (w // 2, h // 2), radius, (0, 0, 0), -1, cv2.LINE_AA)
            cv2.addWeighted(overlay, 0.35, img, 0.65, 0, dst=img)
            digit, base = text_bitmap(str(max(1, remaining)), ("bold", 120 * u), theme.TEXT)
            blit_rgba(img, digit, (w - digit.shape[1]) / 2, h / 2 - base + digit.shape[0] * 0.28)

        if self.recorder is not None and self.recorder.recording:
            pulse = 0.5 + 0.5 * np.cos(2 * np.pi * time.perf_counter() / 1.2)
            text, base = text_bitmap(S["rec.badge"].format(time=format_timecode(self.recorder.elapsed, False)),
                                     ("semibold", 14 * u), theme.TEXT)
            pad = int(12 * u)
            bw, bh = text.shape[1] + pad * 3 + int(10 * u), int(32 * u)
            region = img[int(16 * u):int(16 * u) + bh, int(16 * u):int(16 * u) + bw]
            region[:] = (region * 0.28).astype(np.uint8)
            cx, cy = int(16 * u) + pad + int(5 * u), int(16 * u) + bh // 2
            dot = tuple(int(c * (0.4 + 0.6 * pulse)) for c in theme.bgr(theme.DANGER))
            cv2.circle(img, (cx, cy), int(5 * u), dot, -1, cv2.LINE_AA)
            blit_rgba(img, text, cx + int(12 * u), cy - text.shape[0] / 2)

    # ------------------------------------------------------------ navigation & keys
    def can_next(self):
        if self.state.has_raw:
            return True, ""
        return False, S["rec.hint_record"]

    def on_key(self, event):
        if key_is(event, "R"):
            self.toggle_record()
            return True
        if event.keysym == "space" and self.recorder is not None and (
                self.recorder.recording or self.countdown_started or self.arming):
            self.toggle_record()
            return True
        return False


SIDE_TEXT_W = 290
SIDE_BTN_W = 300
