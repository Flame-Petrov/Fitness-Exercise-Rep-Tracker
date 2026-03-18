import numpy as np

from config.squat_rules import SQUAT_RULES
from core.geometry import angle_deg, midpoint, torso_angle_from_vertical
from utils.constants import COCO_KEYPOINTS


class SquatAnalyzer:
    def __init__(self):
        self.rules = SQUAT_RULES

    def _get_point(self, kpts, name):
        idx = COCO_KEYPOINTS[name]
        return kpts[idx]

    def extract_frame_features(self, kpts_xy, kpts_conf):
        try:
            ls = self._get_point(kpts_xy, "left_shoulder")
            rs = self._get_point(kpts_xy, "right_shoulder")
            lh = self._get_point(kpts_xy, "left_hip")
            rh = self._get_point(kpts_xy, "right_hip")
            lk = self._get_point(kpts_xy, "left_knee")
            rk = self._get_point(kpts_xy, "right_knee")
            la = self._get_point(kpts_xy, "left_ankle")
            ra = self._get_point(kpts_xy, "right_ankle")
        except Exception:
            return {
                "rep_angle": None,
                "secondary_angle": None,
                "hip_angle": None,
                "low_confidence": True,
                "frame_errors": ["low_confidence"],
            }

        conf_indices = [
            COCO_KEYPOINTS["left_shoulder"],
            COCO_KEYPOINTS["right_shoulder"],
            COCO_KEYPOINTS["left_hip"],
            COCO_KEYPOINTS["right_hip"],
            COCO_KEYPOINTS["left_knee"],
            COCO_KEYPOINTS["right_knee"],
            COCO_KEYPOINTS["left_ankle"],
            COCO_KEYPOINTS["right_ankle"],
        ]

        mean_conf = float(np.mean(kpts_conf[conf_indices]))
        low_conf = mean_conf < self.rules["min_pose_conf"]

        left_knee_angle = angle_deg(lh, lk, la)
        right_knee_angle = angle_deg(rh, rk, ra)
        valid_knees = [a for a in [left_knee_angle, right_knee_angle] if a is not None]
        knee_angle = float(np.mean(valid_knees)) if valid_knees else None

        left_hip_angle = angle_deg(ls, lh, lk)
        right_hip_angle = angle_deg(rs, rh, rk)
        valid_hips = [a for a in [left_hip_angle, right_hip_angle] if a is not None]
        hip_angle = float(np.mean(valid_hips)) if valid_hips else None

        shoulder_mid = midpoint(ls, rs)
        hip_mid = midpoint(lh, rh)
        torso_angle = torso_angle_from_vertical(shoulder_mid, hip_mid)

        frame_errors = []
        if low_conf:
            frame_errors.append("low_confidence")
        if torso_angle is not None and torso_angle > self.rules["max_torso_lean_deg"]:
            frame_errors.append("torso_lean")

        return {
            "rep_angle": knee_angle,
            "secondary_angle": torso_angle,
            "hip_angle": hip_angle,
            "low_confidence": low_conf,
            "frame_errors": frame_errors,
        }

    def score_rep(self, rep_index, rep_memory):
        errors = []

        start_time = rep_memory.get("start_time")
        end_time = rep_memory.get("end_time")
        duration_sec = None
        if start_time is not None and end_time is not None:
            duration_sec = float(end_time - start_time)

        min_rep_angle = rep_memory.get("min_rep_angle")
        max_secondary_angle = rep_memory.get("max_secondary_angle")
        top_rep_angle = rep_memory.get("top_rep_angle")
        had_low_confidence = rep_memory.get("had_low_confidence", False)

        depth_ok = (
            min_rep_angle is not None and
            min_rep_angle <= self.rules["good_depth_knee_angle_max"]
        )

        torso_ok = (
            max_secondary_angle is not None and
            max_secondary_angle <= self.rules["max_torso_lean_deg"]
        )

        lockout_ok = (
            top_rep_angle is not None and
            top_rep_angle >= self.rules["lockout_knee_angle_min"]
        )

        valid_timing = (
            duration_sec is not None and
            self.rules["min_rep_duration_sec"] <= duration_sec <= self.rules["max_rep_duration_sec"]
        )

        if not depth_ok:
            errors.append("insufficient_depth")
        if not torso_ok:
            errors.append("torso_lean")
        if not lockout_ok:
            errors.append("incomplete_lockout")
        if not valid_timing:
            errors.append("invalid_rep_timing")
        if had_low_confidence:
            errors.append("low_confidence")

        valid_rep = valid_timing and (not had_low_confidence)

        score = 100
        penalties = {
            "insufficient_depth": 35,
            "torso_lean": 25,
            "incomplete_lockout": 20,
            "invalid_rep_timing": 15,
            "low_confidence": 10,
        }

        for err in errors:
            score -= penalties.get(err, 0)

        score = max(0, score)

        if score >= 85 and "insufficient_depth" not in errors and "incomplete_lockout" not in errors:
            label = "correct"
        elif score >= 60:
            label = "acceptable"
        else:
            label = "incorrect"

        return {
            "rep_index": rep_index,
            "duration_sec": round(duration_sec, 3) if duration_sec is not None else None,
            "min_rep_angle": round(min_rep_angle, 2) if min_rep_angle is not None else None,
            "max_secondary_angle": round(max_secondary_angle, 2) if max_secondary_angle is not None else None,
            "top_rep_angle": round(top_rep_angle, 2) if top_rep_angle is not None else None,
            "depth_ok": depth_ok,
            "torso_ok": torso_ok,
            "lockout_ok": lockout_ok,
            "valid_rep": valid_rep,
            "score": score,
            "label": label,
            "errors": errors,
        }