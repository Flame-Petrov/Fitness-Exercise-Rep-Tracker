"""
Mirror-invariant joint-angle features for custom exercises (spec §9.1).

Paired joints are stored as (lo, hi) = sorted(left, right). That makes the
model independent of which side faces the camera and of mirroring, and it
still works for one-sided moves (curl with one arm → lo = working arm).
"""
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from core.geometry import angle_deg

PAIRS: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int]]] = {
    "elbow":    ((5, 7, 9),   (6, 8, 10)),
    "shoulder": ((7, 5, 11),  (8, 6, 12)),
    "hip":      ((5, 11, 13), (6, 12, 14)),
    "knee":     ((11, 13, 15), (12, 14, 16)),
}

FEATURE_NAMES: List[str] = (
    [f"{j}_{s}" for j in PAIRS for s in ("lo", "hi")] + ["torso_lean", "body_line"]
)
N_FEATURES = len(FEATURE_NAMES)

# Bulgarian labels used for generated coaching cues
FEATURE_LABELS_BG: Dict[str, str] = {
    "elbow_lo": "лакътя", "elbow_hi": "лакътя",
    "shoulder_lo": "рамото", "shoulder_hi": "рамото",
    "hip_lo": "таза", "hip_hi": "таза",
    "knee_lo": "коляното", "knee_hi": "коляното",
    "torso_lean": "торса", "body_line": "тялото",
}

# "Joints that matter" chips in the Studio → the features they control
JOINT_GROUPS: Dict[str, Tuple[str, ...]] = {
    "elbow": ("elbow_lo", "elbow_hi"),
    "shoulder": ("shoulder_lo", "shoulder_hi"),
    "hip": ("hip_lo", "hip_hi"),
    "knee": ("knee_lo", "knee_hi"),
    "torso": ("torso_lean",),
    "body_line": ("body_line",),
}


def _angle(a, b, c) -> float:
    value = angle_deg(a, b, c)
    return math.nan if value is None else value


def frame_features(
    kpts_xy: np.ndarray,
    kpts_conf: np.ndarray,
    conf_thr: float = 0.3,
    visible: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    One frame → vector of N_FEATURES angles in degrees (NaN = not visible).
    `visible` (e.g. JointTracker's mask) overrides the plain confidence cut so
    the live app and the Studio analysis decide visibility the same way.
    """
    vis = np.asarray(visible, dtype=bool) if visible is not None else np.asarray(kpts_conf) >= conf_thr
    xy = np.asarray(kpts_xy, dtype=np.float64)
    out: List[float] = []

    for left, right in PAIRS.values():
        vals = [_angle(xy[a], xy[b], xy[c]) for a, b, c in (left, right) if vis[a] and vis[b] and vis[c]]
        vals = [v for v in vals if not math.isnan(v)]
        if not vals:
            out += [math.nan, math.nan]
        else:  # one visible side → lo = hi = that side
            out += [min(vals), max(vals)]

    def mid(i, j):
        if vis[i] and vis[j]:
            return (xy[i] + xy[j]) / 2.0
        if vis[i]:
            return xy[i]
        if vis[j]:
            return xy[j]
        return None

    sh, hp, an = mid(5, 6), mid(11, 12), mid(15, 16)
    if sh is not None and hp is not None:
        # angle between hip→shoulder and straight up (image y grows downward): 0 = upright
        out.append(_angle(hp + np.array([0.0, -100.0]), hp, sh))
    else:
        out.append(math.nan)
    out.append(_angle(sh, hp, an) if sh is not None and hp is not None and an is not None else math.nan)
    return np.asarray(out, dtype=np.float64)


def feature_sequence(
    kpts_seq: np.ndarray,
    conf_seq: np.ndarray,
    conf_thr: float = 0.3,
    visible_seq: Optional[np.ndarray] = None,
) -> np.ndarray:
    """(T,17,2), (T,17) → (T, N_FEATURES). Frames with no person → all-NaN row."""
    rows = []
    for t, (xy, cf) in enumerate(zip(kpts_seq, conf_seq)):
        if xy is None or cf is None or np.all(np.asarray(cf) == 0):
            rows.append(np.full(N_FEATURES, np.nan))
        else:
            vis = visible_seq[t] if visible_seq is not None else None
            rows.append(frame_features(xy, cf, conf_thr, vis))
    return np.vstack(rows) if rows else np.zeros((0, N_FEATURES))


def fill_and_smooth(x: np.ndarray, fps: float, window_sec: float = 0.15) -> np.ndarray:
    """Linear-interpolate NaN gaps, then centred moving average. 1-D."""
    x = np.asarray(x, dtype=np.float64).copy()
    idx = np.arange(len(x))
    ok = ~np.isnan(x)
    if ok.sum() < 2:
        return x
    x[~ok] = np.interp(idx[~ok], idx[ok], x[ok])
    w = max(1, int(round(window_sec * fps)) | 1)
    if w > 1:
        pad = w // 2
        xp = np.pad(x, pad, mode="edge")
        x = np.convolve(xp, np.ones(w) / w, mode="valid")
    return x
