"""AI proposal of rep boundaries for the user to edit (spec §9.2)."""
from typing import List, Optional, Tuple

import numpy as np

from core.custom.features import FEATURE_NAMES, N_FEATURES, fill_and_smooth
from core.custom.model import RepMark


def suggest_reps(F: np.ndarray, fps: float, min_valid_ratio: float = 0.6) -> Tuple[List[RepMark], Optional[str]]:
    """
    Propose reps from the feature sequence.

    Picks the feature with the largest robust range, decides which extreme is
    the rest pose (the one the clip starts closest to), and finds peaks of the
    normalised signal. Returns (marks, driving_feature_name) — marks are
    source="ai" so the UI can show them as dashed proposals.
    """
    from scipy.signal import find_peaks

    T = len(F)
    if T < int(fps):
        return [], None

    best, best_range = None, 0.0
    for d in range(N_FEATURES):
        col = F[:, d]
        if np.mean(~np.isnan(col)) < min_valid_ratio:
            continue
        lo, hi = np.nanpercentile(col, [5, 95])
        if hi - lo > best_range:
            best, best_range = d, hi - lo
    if best is None or best_range < 15.0:
        return [], None

    x = fill_and_smooth(F[:, best], fps)
    lo, hi = np.percentile(x, [5, 95])
    head = np.median(x[: max(3, int(0.5 * fps))])
    rest, far = (lo, hi) if abs(head - lo) < abs(head - hi) else (hi, lo)
    n = (x - rest) / (far - rest)  # 0 = rest pose, 1 = typical peak

    peaks, _ = find_peaks(n, prominence=0.5, distance=max(1, int(0.4 * fps)))
    marks: List[RepMark] = []
    prev_end = 0
    for i, p in enumerate(peaks):
        nxt = peaks[i + 1] if i + 1 < len(peaks) else T - 1
        s = p
        while s > prev_end and n[s] > 0.05:   # walk back to the rest pose
            s -= 1
        e = p
        while e < nxt and n[e] > 0.05:
            e += 1
        if e - s < int(0.3 * fps):
            continue
        marks.append(RepMark(int(s), int(p), int(e), True, "ai"))
        prev_end = e
    return marks, FEATURE_NAMES[best]


def driver_curve(F: np.ndarray, fps: float, feature: str) -> np.ndarray:
    """The driving feature normalised to 0 (rest) … 1 (typical peak), for the timeline's motion curve."""
    x = fill_and_smooth(F[:, FEATURE_NAMES.index(feature)], fps)
    if np.all(np.isnan(x)):
        return np.zeros(len(F))
    lo, hi = np.nanpercentile(x, [5, 95])
    head = np.nanmedian(x[: max(3, int(0.5 * fps))])
    rest, far = (lo, hi) if abs(head - lo) < abs(head - hi) else (hi, lo)
    if abs(far - rest) < 1e-6:
        return np.zeros(len(F))
    return np.clip((x - rest) / (far - rest), -0.1, 1.2)
