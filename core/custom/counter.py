"""
Live rep counting for custom exercises (spec §9.4).

ProgressCounter is the reference state machine on raw feature vectors.
CustomCounter wraps it in core.rep_counter.RepCounter's interface (same state
names, update(frame_features, timestamp_sec), reps, current_rep, abort_rep,
at_start_position) so app.py and the HUD treat it like a built-in exercise.
"""
from typing import Optional

import numpy as np

from core.custom.model import ExerciseModel


class ProgressCounter:
    TOP, DESCENDING, BOTTOM, ASCENDING = "top", "descending", "bottom", "ascending"

    def __init__(self, model: ExerciseModel):
        self.m = model
        self.state = self.TOP
        self.reps = 0
        self._cur: Optional[dict] = None

    def update(self, f: np.ndarray, t_sec: float) -> dict:
        p = self.m.progress(f)
        res = {"rep_completed": False, "rep_memory": None, "progress": p}
        if p is None:
            return res
        m, s = self.m, self.state
        if s == self.TOP and p > m.return_threshold:
            self.state = self.DESCENDING
            self._cur = {"start_time": t_sec, "max_progress": p, "peak_features": f.copy()}
        elif s in (self.DESCENDING, self.BOTTOM, self.ASCENDING):
            if p > self._cur["max_progress"]:
                self._cur["max_progress"], self._cur["peak_features"] = p, f.copy()
            if s == self.DESCENDING:
                if p >= m.peak_threshold:
                    self.state = self.BOTTOM
                elif p <= m.return_threshold * 0.5:   # gave up before the peak → no rep
                    self.state, self._cur = self.TOP, None
            elif s == self.BOTTOM and p < m.peak_threshold - 0.05:
                self.state = self.ASCENDING
            elif s == self.ASCENDING and p <= m.return_threshold:
                self.state = self.TOP
                self._cur["end_time"] = t_sec
                self.reps += 1
                res["rep_completed"], res["rep_memory"] = True, self._cur
                self._cur = None
        return res


class CustomCounter:
    TOP, DESCENDING, BOTTOM, ASCENDING = ProgressCounter.TOP, ProgressCounter.DESCENDING, \
        ProgressCounter.BOTTOM, ProgressCounter.ASCENDING

    def __init__(self, model: ExerciseModel):
        self.model = model
        self._counter = ProgressCounter(model)

    @property
    def state(self) -> str:
        return self._counter.state

    @property
    def reps(self) -> int:
        return self._counter.reps

    @reps.setter
    def reps(self, value: int):
        self._counter.reps = value

    @property
    def current_rep(self) -> Optional[dict]:
        return self._counter._cur

    def update(self, frame_features: dict, timestamp_sec: float = None) -> dict:
        features = frame_features.get("features")
        if features is None:
            return {"rep_completed": False, "rep_memory": None}
        result = self._counter.update(features, timestamp_sec if timestamp_sec is not None else 0.0)
        return {"rep_completed": result["rep_completed"], "rep_memory": result["rep_memory"]}

    def abort_rep(self):
        """Drops a rep in progress without counting it (e.g. the body left the frame)."""
        self._counter.state = self.TOP
        self._counter._cur = None

    def at_start_position(self, frame_features: dict) -> bool:
        progress = frame_features.get("progress")
        return progress is not None and progress <= self.model.return_threshold
