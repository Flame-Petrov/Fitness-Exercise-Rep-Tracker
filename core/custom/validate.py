"""Replays a clip through the counter and compares it with the user's marks (spec §6.5)."""
from typing import List, Sequence, Tuple

import numpy as np

from core.custom.counter import ProgressCounter
from core.custom.features import fill_and_smooth
from core.custom.model import ExerciseModel, RepMark


def validate(F: np.ndarray, model: ExerciseModel, marks: Sequence[RepMark], fps: float) -> dict:
    """Run the counter over the clip and compare with the marks."""
    Fs = np.column_stack([fill_and_smooth(F[:, d], fps, 0.1) for d in range(F.shape[1])])
    c = ProgressCounter(model)
    detected: List[Tuple[int, int]] = []
    start_f = None
    for t in range(len(Fs)):
        prev = c.state
        r = c.update(Fs[t], t / fps)
        if prev == c.TOP and c.state != c.TOP:
            start_f = t
        if r["rep_completed"]:
            detected.append((start_f if start_f is not None else t, t))

    def hits(m: RepMark) -> bool:
        return any(a <= m.peak <= b for a, b in detected)

    valid = [m for m in marks if m.valid]
    invalid = [m for m in marks if not m.valid]
    matched = sum(hits(m) for m in valid)
    counted_invalid = sum(hits(m) for m in invalid)
    extra = sum(1 for a, b in detected if not any(a <= m.peak <= b for m in marks))
    return {
        "marked_valid": len(valid), "matched": matched, "missed": len(valid) - matched,
        "marked_invalid": len(invalid), "counted_invalid": counted_invalid,
        "extra": extra, "detected": detected,
        "ok": matched == len(valid) and counted_invalid == 0 and extra == 0,
    }
