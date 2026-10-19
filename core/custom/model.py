"""Rep annotations, the learned ExerciseModel and fit() (spec §9.3)."""
import math
import warnings
from dataclasses import asdict, dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

from core.custom.features import FEATURE_NAMES


@dataclass
class RepMark:
    start: int          # frame index of the start pose
    peak: int           # frame index of the peak pose (the "turning point")
    end: int            # frame index where the start pose is reached again
    valid: bool = True  # False = user says "this one does NOT count" (negative example)
    source: str = "user"  # "ai" when proposed by suggest_reps and not yet touched


class FitError(Exception):
    """code is a stable key the UI maps to a user-facing message (spec §9.4)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class FormCheck:
    feature: str
    mean: float
    tol: float


@dataclass
class ExerciseModel:
    schema_version: int
    features: List[str]            # driving features
    weights: List[float]
    start_pose: List[float]        # mean angle per driving feature at start
    peak_pose: List[float]         # mean angle per driving feature at peak
    peak_threshold: float          # progress needed to count as "reached the peak"
    return_threshold: float        # progress below which the user is "back at start"
    min_rep_sec: float
    max_rep_sec: float
    form_checks: List[FormCheck] = field(default_factory=list)

    # -- live use --------------------------------------------------------
    def progress(self, f: np.ndarray) -> Optional[float]:
        """Feature vector of one frame → progress (0 start … 1 peak) or None if not visible enough."""
        num, wsum = 0.0, 0.0
        for name, w, s, p in zip(self.features, self.weights, self.start_pose, self.peak_pose):
            v = f[FEATURE_NAMES.index(name)]
            if math.isnan(v):
                continue
            num += w * (v - s) / (p - s)
            wsum += w
        if wsum < 0.5 * sum(self.weights):
            return None
        return float(np.clip(num / wsum, -0.2, 1.3))

    def check_form(self, f: np.ndarray) -> List[Tuple[str, str]]:
        """At the peak: list of (feature, "more"|"less") for angles outside tolerance."""
        out = []
        for fc in self.form_checks:
            v = f[FEATURE_NAMES.index(fc.feature)]
            if math.isnan(v):
                continue
            if v > fc.mean + fc.tol:
                out.append((fc.feature, "more"))   # angle too open → bend more
            elif v < fc.mean - fc.tol:
                out.append((fc.feature, "less"))   # angle too closed → straighten
        return out

    def score_rep(self, max_progress: float, peak_features: np.ndarray, duration_sec: float) -> dict:
        errors: List[str] = []
        score = 100.0
        if max_progress < 0.95:
            errors.append("insufficient_range")
            score -= min(35.0, (0.95 - max_progress) / 0.3 * 35.0)
        form = self.check_form(peak_features)
        for feat, direction in form:
            errors.append(f"form:{feat}:{direction}")
        score -= min(40.0, 20.0 * len(form))
        if not (self.min_rep_sec <= duration_sec <= self.max_rep_sec):
            errors.append("invalid_rep_timing")
            score -= 15.0
        score = int(max(0, round(score)))
        if score >= 85 and "insufficient_range" not in errors:
            label = "correct"
        elif score >= 60:
            label = "acceptable"
        else:
            label = "incorrect"
        return {"score": score, "label": label, "errors": errors,
                "max_progress": round(max_progress, 3), "duration_sec": round(duration_sec, 2)}

    # -- persistence -----------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "ExerciseModel":
        d = dict(d)
        d["form_checks"] = [FormCheck(**fc) for fc in d.get("form_checks", [])]
        return ExerciseModel(**d)


def _window_mean(F: np.ndarray, frames: Sequence[int], r: int = 2) -> np.ndarray:
    """Per-frame feature vectors averaged over ±r frames (NaN-aware). Returns (len(frames), D)."""
    T = len(F)
    rows = []
    for t in frames:
        a, b = max(0, t - r), min(T, t + r + 1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN column → NaN, handled by callers
            rows.append(np.nanmean(F[a:b], axis=0))
    return np.vstack(rows)


def fit(
    F: np.ndarray,
    marks: Sequence[RepMark],
    fps: float,
    excluded: Sequence[str] = (),
    max_driving: int = 4,
) -> ExerciseModel:
    """Learn an ExerciseModel from the feature sequence and the user's marks."""
    valid = [m for m in marks if m.valid]
    invalid = [m for m in marks if not m.valid]
    if len(valid) < 2:
        raise FitError("too_few_reps", f"{len(valid)} valid reps, need ≥ 2 (3+ recommended)")
    for m in marks:
        if not (m.start < m.peak < m.end):
            raise FitError("bad_mark_order", f"rep {m} must satisfy start < peak < end")

    S = _window_mean(F, [m.start for m in valid] + [m.end for m in valid])
    P = _window_mean(F, [m.peak for m in valid])

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mu_s, mu_p = np.nanmean(S, axis=0), np.nanmean(P, axis=0)
        sd_s, sd_p = np.nanstd(S, axis=0), np.nanstd(P, axis=0)
    delta = mu_p - mu_s
    sep = np.abs(delta) / (sd_s + sd_p + 3.0)

    cand = []
    for d, name in enumerate(FEATURE_NAMES):
        if name in excluded or np.isnan(sep[d]):
            continue
        if np.mean(~np.isnan(P[:, d])) < 0.6 or np.mean(~np.isnan(S[:, d])) < 0.6:
            continue
        if abs(delta[d]) >= 15.0 and sep[d] >= 2.0:
            cand.append(d)
    if not cand:
        raise FitError("no_clear_motion", "no joint angle changes clearly and consistently between start and peak")

    cand.sort(key=lambda d: -sep[d])
    driving = cand[:max_driving]
    w = sep[driving] / sep[driving].sum()

    model = ExerciseModel(
        schema_version=1,
        features=[FEATURE_NAMES[d] for d in driving],
        weights=[float(x) for x in w],
        start_pose=[float(mu_s[d]) for d in driving],
        peak_pose=[float(mu_p[d]) for d in driving],
        peak_threshold=0.0, return_threshold=0.3,
        min_rep_sec=0.0, max_rep_sec=0.0,
    )

    # thresholds from how far each marked rep actually got
    def rep_max(m: RepMark) -> float:
        vals = [model.progress(F[t]) for t in range(m.start, m.end + 1)]
        vals = [v for v in vals if v is not None]
        return max(vals) if vals else 0.0

    valid_max = [rep_max(m) for m in valid]
    min_valid = min(valid_max)
    thr = max(0.55, min(0.85, 0.85 * min_valid))
    inv_max = [rep_max(m) for m in invalid]
    inv_below = [v for v in inv_max if v < min_valid]
    if inv_below:  # the user showed us partial reps that must NOT count
        thr = max(thr, (max(inv_below) + min_valid) / 2.0)
        thr = min(thr, min_valid - 0.03)
    model.peak_threshold = float(round(thr, 3))

    # duration measured the way the live counter measures it: time spent above return_threshold
    def active_sec(m: RepMark) -> float:
        vals = [model.progress(F[t]) for t in range(m.start, m.end + 1)]
        return sum(1 for v in vals if v is not None and v > model.return_threshold) / fps

    durs = [active_sec(m) for m in valid]
    model.min_rep_sec = float(round(max(0.25, 0.5 * min(durs)), 2))
    model.max_rep_sec = float(round(max(2.0 * max(durs), max(durs) + 2.0), 2))

    # form checks: angles that should stay put at the peak
    for d, name in enumerate(FEATURE_NAMES):
        if d in driving or name in excluded:
            continue
        col = P[:, d]
        if np.mean(~np.isnan(col)) < 0.8:
            continue
        m_, s_ = float(np.nanmean(col)), float(np.nanstd(col))
        model.form_checks.append(FormCheck(name, round(m_, 1), round(max(2.5 * s_, 12.0), 1)))
    return model


def valid_progress_range(F: np.ndarray, model: ExerciseModel, marks: Sequence[RepMark]) -> Tuple[float, float]:
    """(lowest, highest) peak progress over the valid marks; the strictness slider's bounds come from it."""
    tops = []
    for m in marks:
        if not m.valid:
            continue
        vals = [model.progress(F[t]) for t in range(m.start, m.end + 1)]
        vals = [v for v in vals if v is not None]
        if vals:
            tops.append(max(vals))
    return (min(tops), max(tops)) if tops else (0.0, 0.0)
