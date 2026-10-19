"""
CustomAnalyzer: the live-app adapter for a learned ExerciseModel (spec §8.4).
Same interface as SquatAnalyzer / PushupAnalyzer, plus "progress" and "features".
"""
from typing import Dict, Optional

import numpy as np

from core.custom.features import FEATURE_LABELS_BG, FEATURE_NAMES, frame_features
from core.custom.model import ExerciseModel

DEFAULT_FINISH_CUE = "Довърши движението"
DEFAULT_FORM_CUE = "Внимавай с {label}"


def cue_key(feature: str) -> str:
    """knee_lo / knee_hi share one cue ("form:knee"); torso_lean stays "form:torso_lean"."""
    base = feature[:-3] if feature.endswith(("_lo", "_hi")) else feature
    return f"form:{base}"


def default_cues(model: ExerciseModel) -> Dict[str, str]:
    cues = {"insufficient_range": DEFAULT_FINISH_CUE}
    for check in model.form_checks:
        cues.setdefault(cue_key(check.feature), DEFAULT_FORM_CUE.format(label=FEATURE_LABELS_BG[check.feature]))
    return cues


class CustomAnalyzer:
    def __init__(self, model: ExerciseModel, cues: Optional[Dict[str, str]] = None):
        self.model = model
        self.cues = {**default_cues(model), **(cues or {})}

    def form_cue(self, error: str) -> str:
        """"form:knee_lo:more" → the saved cue for that joint."""
        feature = error.split(":")[1]
        return self.cues.get(cue_key(feature), DEFAULT_FORM_CUE.format(label=FEATURE_LABELS_BG.get(feature, feature)))

    def extract_frame_features(self, kpts_xy, kpts_conf, visible=None) -> Dict:
        features = frame_features(kpts_xy, kpts_conf, visible=visible)
        progress = self.model.progress(features)
        low_conf = progress is None

        frame_errors = ["low_confidence"] if low_conf else []
        if progress is not None and progress >= self.model.peak_threshold:
            # form is judged at the peak of the movement, like score_rep does
            frame_errors += [f"form:{feature}:{direction}" for feature, direction in self.model.check_form(features)]

        return {
            "rep_angle": None,
            "rep_joint": None,
            "progress": progress,
            "features": features,
            "secondary_angle": None,
            "low_confidence": low_conf,
            "frame_errors": frame_errors,
        }

    def joints_in_frame(self, frame_features: Dict) -> bool:
        """
        A custom exercise needs only the joints its learned movement uses (a curl needs
        the elbows, not the ankles): every driving angle must be measurable this frame.
        """
        features = frame_features.get("features")
        if features is None:
            return False
        return all(not np.isnan(features[FEATURE_NAMES.index(name)]) for name in self.model.features)

    def score_rep(self, rep_index: int, rep_memory: Dict) -> Dict:
        duration = float(rep_memory.get("end_time", 0.0) - rep_memory.get("start_time", 0.0))
        peak_features = rep_memory.get("peak_features")
        if peak_features is None:
            peak_features = np.full(len(self.model.features), np.nan)
        result = self.model.score_rep(float(rep_memory.get("max_progress", 0.0)), peak_features, duration)
        errors = result["errors"]
        return {
            "rep_index": rep_index,
            "duration_sec": result["duration_sec"],
            "min_rep_angle": None,
            "max_secondary_angle": None,
            "top_rep_angle": None,
            "max_progress": result["max_progress"],
            "depth_ok": "insufficient_range" not in errors,
            "lockout_ok": True,
            "valid_rep": "invalid_rep_timing" not in errors,
            "score": result["score"],
            "label": result["label"],
            "errors": errors,
        }
