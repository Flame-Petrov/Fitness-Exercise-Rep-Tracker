"""Camera access, recording and clip export shared by the live app and the Studio."""
import queue
import shutil
import sys
import threading
import time
from typing import Dict, List, Optional, Sequence

import cv2
import numpy as np


class LatestFrameReader:
    """
    Reads camera frames on a background thread and keeps only the newest one.
    Without this, frames queue up in the camera buffer while a frame is being
    analyzed, and the picture and skeleton drift further behind real movement.
    """

    def __init__(self, cap):
        self.cap = cap
        self.condition = threading.Condition()
        self.frame = None
        self.frame_id = 0
        self.last_read_id = 0
        self.ok = True
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while self.running:
            try:
                ok, frame = self.cap.read()
            except cv2.error:
                ok, frame = False, None
            with self.condition:
                if not ok:
                    self.ok = False
                    self.condition.notify_all()
                    return
                self.frame = frame
                self.frame_id += 1
                self.condition.notify_all()

    def read(self, timeout_sec=2.0):
        with self.condition:
            has_new = self.condition.wait_for(
                lambda: self.frame_id != self.last_read_id or not self.ok,
                timeout=timeout_sec,
            )
            if not has_new or not self.ok:
                return False, None
            self.last_read_id = self.frame_id
            return True, self.frame

    def stop(self):
        self.running = False
        self.thread.join(timeout=1.0)


def open_camera(width: int = 1280, height: int = 720, max_index: int = 3) -> Optional[cv2.VideoCapture]:
    """
    Tries camera indices 0..max_index-1 with the Windows capture backends.
    A camera counts as found only if it actually delivers a frame, because
    a busy or blocked camera can report isOpened() but never return images.
    MSMF goes first: DirectShow often negotiates an uncompressed format that
    limits 720p webcams to ~10 fps, while MSMF delivers 720p at 30 fps.
    The resolution must be set before the first read: MSMF crashes if it is
    changed after streaming has started.
    """
    if sys.platform == "win32":
        backends = [cv2.CAP_MSMF, cv2.CAP_DSHOW]
    else:
        backends = [cv2.CAP_ANY]

    for index in range(max_index):
        for backend in backends:
            try:
                cap = cv2.VideoCapture(index, backend)
            except cv2.error:
                continue

            if not cap.isOpened():
                cap.release()
                continue

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            try:
                ok, _ = cap.read()
            except cv2.error:
                ok = False
            if ok:
                print(f"[INFO] Camera found at index {index} (backend {backend}).")
                return cap

            cap.release()

    return None


# ====================================================================== Studio workers
# Workers never touch Tk: they expose state / queues that the UI polls (spec §8.3).
MAX_RECORD_SEC = 60.0


def probe_video(path: str):
    """(fps, n_frames, width, height) of a video file, or None if it cannot be opened."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not fps or fps <= 1 or fps > 240:
        fps = 30.0
    return float(fps), n, w, h


class CameraRecorder:
    """
    Camera preview + recording on one worker thread. The preview frame is the
    latest only. Recording measures the real fps over the first second (webcams
    report wrong fps), then writes raw.mp4 with it and per-frame timestamps.
    """

    def __init__(self, width: int = 1280, height: int = 720):
        self.width, self.height = width, height
        self.state = "starting"            # starting | ready | error | closed
        self._lock = threading.Lock()
        self._latest = None
        self._frame_id = 0
        self._stop = threading.Event()
        self._recording = False
        self._stop_recording = False
        self._record_done = threading.Event()
        self._rec_started = None
        self.result: Optional[Dict] = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    # ---------------------------------------------------------------- preview
    def latest(self):
        with self._lock:
            return self._frame_id, self._latest

    def close(self):
        if self._recording:
            self.stop_recording()
        self._stop.set()
        self.thread.join(timeout=2.0)

    # ---------------------------------------------------------------- recording
    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def elapsed(self) -> float:
        return 0.0 if self._rec_started is None else time.perf_counter() - self._rec_started

    def start_recording(self, video_path: str, timestamps_path: str):
        self._rec_path, self._ts_path = str(video_path), str(timestamps_path)
        self._rec_started = None
        self._writer = None
        self._buffer: List = []
        self._timestamps: List[float] = []
        self._stop_recording = False
        self._record_done.clear()
        self.result = None
        self._recording = True

    def stop_recording(self, timeout: float = 5.0) -> Optional[Dict]:
        if not self._recording:
            return self.result
        self._stop_recording = True
        self._record_done.wait(timeout)
        return self.result

    def _write(self, frame, now: float):
        if self._rec_started is None:
            self._rec_started = now
        self._timestamps.append(now)
        if self._writer is None:
            self._buffer.append(frame)
            if now - self._rec_started >= 1.0:
                self._open_writer()
        else:
            self._writer.write(frame)
        if now - self._rec_started >= MAX_RECORD_SEC:
            self._stop_recording = True

    def _open_writer(self):
        span = self._timestamps[-1] - self._timestamps[0] if len(self._timestamps) > 1 else 0.0
        self._fps = (len(self._timestamps) - 1) / span if span > 0 else 30.0
        h, w = self._buffer[0].shape[:2]
        self._writer = cv2.VideoWriter(self._rec_path, cv2.VideoWriter_fourcc(*"mp4v"), self._fps, (w, h))
        for buffered in self._buffer:
            self._writer.write(buffered)
        self._buffer = []

    def _finish_recording(self):
        if self._timestamps and self._writer is None:
            self._open_writer()
        if self._writer is not None:
            self._writer.release()
            ts = np.asarray(self._timestamps, dtype=np.float64)
            np.save(self._ts_path, ts - ts[0])
            duration = self._timestamps[-1] - self._timestamps[0] if len(self._timestamps) > 1 else 0.0
            self.result = {"path": self._rec_path, "fps": round(self._fps, 2),
                           "n_frames": len(self._timestamps), "duration": duration}
        self._recording = False
        self._writer = None
        self._rec_started = None
        self._record_done.set()

    # ---------------------------------------------------------------- worker
    def _run(self):
        cap = open_camera(self.width, self.height)
        if cap is None:
            self.state = "error"
            return
        self.state = "ready"
        try:
            while not self._stop.is_set():
                try:
                    ok, frame = cap.read()
                except cv2.error:
                    ok = False
                if not ok:
                    self.state = "error"
                    break
                now = time.perf_counter()
                with self._lock:
                    self._latest = frame
                    self._frame_id += 1
                if self._recording:
                    self._write(frame, now)
                    if self._stop_recording:
                        self._finish_recording()
        finally:
            if self._recording:
                self._finish_recording()
            cap.release()
            if self.state != "error":
                self.state = "closed"


class Worker:
    """A cancellable background job reporting through a queue of (kind, payload) events."""

    def __init__(self, target, *args):
        self.events: "queue.Queue" = queue.Queue()
        self.cancel = threading.Event()
        self.thread = threading.Thread(target=self._wrap, args=(target, args), daemon=True)
        self.thread.start()

    def _wrap(self, target, args):
        try:
            target(self, *args)
        except Exception as e:  # reported to the UI instead of dying silently
            self.events.put(("error", str(e)))

    def emit(self, kind: str, payload=None):
        self.events.put((kind, payload))

    def stop(self, timeout: float = 3.0):
        self.cancel.set()
        self.thread.join(timeout)

    def drain(self):
        while True:
            try:
                yield self.events.get_nowait()
            except queue.Empty:
                return


def import_video_job(worker: Worker, source: str, target: str, timestamps_path: str):
    """Upload path: copy an mp4, re-encode anything else; writes nominal timestamps."""
    info = probe_video(source)
    if info is None:
        worker.emit("error", "open")
        return
    fps, n, w, h = info
    if source.lower().endswith(".mp4"):
        shutil.copyfile(source, target)
        worker.emit("progress", 100)
    else:
        cap = cv2.VideoCapture(source)
        writer = cv2.VideoWriter(target, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        i = 0
        while not worker.cancel.is_set():
            ok, frame = cap.read()
            if not ok:
                break
            writer.write(frame)
            i += 1
            if n and i % 15 == 0:
                worker.emit("progress", int(100 * i / n))
        writer.release()
        cap.release()
        if worker.cancel.is_set():
            return
    fps, n, w, h = probe_video(target)
    np.save(timestamps_path, np.arange(n, dtype=np.float64) / fps)
    worker.emit("done", {"path": target, "fps": fps, "n_frames": n, "duration": n / fps})


def export_clip_job(worker: Worker, raw_path: str, kept: Sequence[int], out_path: str,
                    raw_timestamps_path: str, out_timestamps_path: str):
    """Edit list → clip.mp4 (frame accurate, cv2 re-encode, mp4v) + its timestamps."""
    kept_sorted = sorted(set(int(k) for k in kept))
    kept_set = set(kept_sorted)
    last = kept_sorted[-1]
    fps, _, w, h = probe_video(raw_path)
    cap = cv2.VideoCapture(raw_path)
    writer = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    written, index = 0, 0
    while index <= last and not worker.cancel.is_set():
        ok, frame = cap.read()
        if not ok:
            break
        if index in kept_set:
            writer.write(frame)
            written += 1
            if written % 10 == 0:
                worker.emit("progress", int(100 * written / len(kept_set)))
        index += 1
    writer.release()
    cap.release()
    if worker.cancel.is_set():
        return
    try:
        raw_ts = np.load(raw_timestamps_path)
        ts = raw_ts[np.asarray(kept_sorted[:written])]
        ts = ts - ts[0]
    except (OSError, IndexError, ValueError):
        ts = np.arange(written, dtype=np.float64) / fps
    np.save(out_timestamps_path, ts)
    worker.emit("done", {"path": out_path, "fps": fps, "n_frames": written})


class FrameCache:
    """
    The whole clip in memory as JPEG frames (≤ 960 px wide, ~40 KB each), decoded
    on demand in ~3 ms. Makes scrubbing instant without holding raw frames.
    """

    def __init__(self, path: str, max_width: int = 960, quality: int = 85):
        self.path = str(path)
        info = probe_video(path)
        self.fps, self.total, self.width, self.height = info if info else (30.0, 0, 0, 0)
        self.max_width, self.quality = max_width, quality
        self.frames: List[Optional[bytes]] = []
        self.done = False
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._fill, daemon=True)
        self.thread.start()

    def _fill(self):
        cap = cv2.VideoCapture(self.path)
        params = [int(cv2.IMWRITE_JPEG_QUALITY), self.quality]
        while not self._stop.is_set():
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            if w > self.max_width:
                frame = cv2.resize(frame, (self.max_width, int(h * self.max_width / w)), interpolation=cv2.INTER_AREA)
            ok, jpg = cv2.imencode(".jpg", frame, params)
            self.frames.append(jpg.tobytes() if ok else None)
        cap.release()
        self.total = len(self.frames)
        self.done = True

    @property
    def ready(self) -> int:
        return len(self.frames)

    @property
    def scale(self) -> float:
        """Cached-frame pixels per source pixel (keypoints are in source pixels)."""
        return min(1.0, self.max_width / self.width) if self.width else 1.0

    def get(self, index: int):
        if not self.frames:
            return None
        index = max(0, min(index, len(self.frames) - 1))
        data = self.frames[index]
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None

    def close(self):
        self._stop.set()
        self.thread.join(timeout=2.0)
