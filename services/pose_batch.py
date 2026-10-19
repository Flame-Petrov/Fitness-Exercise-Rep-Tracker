"""Pose detection for the Studio: a shared model, the batch runner and the framing guide."""
import os
import threading
import time
from typing import Optional

import cv2
import numpy as np

from core.joint_tracker import JointTracker
from core.pose_estimator import PoseEstimator, infer_keypoints_fast
from core.smoother import OneEuroSmoother

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.path.join(PROJECT_DIR, "yolo11s-pose.pt")
FULL_BODY_JOINTS = [0] + list(range(5, 17))

_estimator: Optional[PoseEstimator] = None
_estimator_lock = threading.Lock()
# One GPU, one model: inference calls from different workers take turns.
_inference_lock = threading.Lock()


def get_estimator() -> PoseEstimator:
    global _estimator
    with _estimator_lock:
        if _estimator is None:
            _estimator = PoseEstimator(MODEL_PATH)
        return _estimator


def preload_estimator():
    threading.Thread(target=get_estimator, daemon=True).start()


def infer(frame):
    estimator = get_estimator()
    with _inference_lock:
        return infer_keypoints_fast(estimator, frame, infer_max_width=960)


def pose_batch_job(worker, clip_path: str):
    """Runs pose on every frame of clip.mp4 → ("frame", (i, kpts, conf, w, h)) events, then ("done", n)."""
    get_estimator()
    worker.emit("model_ready")
    cap = cv2.VideoCapture(clip_path)
    i = 0
    while not worker.cancel.is_set():
        ok, frame = cap.read()
        if not ok:
            break
        kpts, conf = infer(frame)
        worker.emit("frame", (i, kpts, conf, frame.shape[1], frame.shape[0]))
        i += 1
    cap.release()
    if not worker.cancel.is_set():
        worker.emit("done", i)


def track_sequence(kpts_list, conf_list, timestamps, frame_w: int, frame_h: int):
    """
    Same post-processing as the live app (JointTracker: hysteresis, edge check,
    confidence-aware smoothing), so training features match live features.
    Returns kpts (T,17,2), conf (T,17), visible (T,17) bool. No person → zeros.
    """
    tracker = JointTracker(OneEuroSmoother())
    T = len(kpts_list)
    kpts = np.zeros((T, 17, 2), dtype=np.float32)
    conf = np.zeros((T, 17), dtype=np.float32)
    visible = np.zeros((T, 17), dtype=bool)
    misses = 0
    for t in range(T):
        if kpts_list[t] is None:
            misses += 1
            if misses >= 3:
                tracker.reset()
            continue
        misses = 0
        smoothed, vis = tracker.update(kpts_list[t], conf_list[t], frame_w, frame_h, float(timestamps[t]))
        kpts[t], conf[t], visible[t] = smoothed, conf_list[t], vis
    return kpts, conf, visible


class GuideWorker:
    """Framing guide for step 1: is the whole body in the frame? (~6 checks per second)."""

    def __init__(self, recorder, period: float = 0.15):
        self.recorder = recorder
        self.period = period
        self.full_body = False
        self.kpts = None
        self.conf = None
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        get_estimator()
        last_id = -1
        while not self._stop.is_set():
            frame_id, frame = self.recorder.latest()
            if frame is None or frame_id == last_id:
                time.sleep(0.03)
                continue
            last_id = frame_id
            kpts, conf = infer(frame)
            if kpts is None:
                self.full_body, self.kpts, self.conf = False, None, None
            else:
                self.kpts, self.conf = kpts, conf
                self.full_body = bool(np.all(conf[FULL_BODY_JOINTS] >= 0.3))
            self._stop.wait(self.period)

    def close(self):
        self._stop.set()
        self.thread.join(timeout=2.0)
