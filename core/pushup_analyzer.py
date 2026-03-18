import numpy as np

from config.pushup_rules import PUSHUP_RULES
from core.geometry import angle_deg
from utils.constants import COCO_KEYPOINTS


class PushupAnalyzer:
    def __init__(self):
        self.rules = PUSHUP_RULES

    def _get_point(self, kpts, name):
        idx = COCO_KEYPOINTS[name]
        return kpts[idx]

    def _body_line_angle(self, shoulder, hip, ankle):
        """
        Angle shoulder-hip-ankle.
        Ideal push-up body line is close to 180 deg.
        We measure deviation from 180.
        """
        angle = angle_deg(shoulder, hip, ankle)
        if angle is None:
            return None
        return abs(180.0 - angle)

    def extract_frame_features(self, kpts_xy, kpts_conf):
        try:
            ls = self._get_point(kpts_xy, "left_shoulder")
            rs = self._get_point(kpts_xy, "right_shoulder")
            le = self._get_point(kpts_xy, "left_elbow")
            re = self._get_point(kpts_xy, "right_elbow")
            lw = self._get_point(kpts_xy, "left_wrist")
            rw = self._get_point(kpts_xy, "right_wrist")
            lh = self._get_point(kpts_xy, "left_hip")
            rh = self._get_point(kpts_xy, "right_hip")
            la = self._get_point(kpts_xy, "left_ankle")
            ra = self._get_point(kpts_xy, "right_ankle")
        except Exception:
            return {
                "rep_angle": None,
                "secondary_angle": None,
                "body_line_dev": None,
                "low_confidence": True,
                "frame_errors": ["low_confidence"],
            }

        conf_indices = [
            COCO_KEYPOINTS["left_shoulder"],
            COCO_KEYPOINTS["right_shoulder"],
            COCO_KEYPOINTS["left_elbow"],
            COCO_KEYPOINTS["right_elbow"],
            COCO_KEYPOINTS["left_wrist"],
            COCO_KEYPOINTS["right_wrist"],
            COCO_KEYPOINTS["left_hip"],
            COCO_KEYPOINTS["right_hip"],
            COCO_KEYPOINTS["left_ankle"],
            COCO_KEYPOINTS["right_ankle"],
        ]

        mean_conf = float(np.mean(kpts_conf[conf_indices]))
        low_conf = mean_conf < self.rules["min_pose_conf"]

        left_elbow_angle = angle_deg(ls, le, lw)
        right_elbow_angle = angle_deg(rs, re, rw)
        valid_elbows = [a for a in [left_elbow_angle, right_elbow_angle] if a is not None]
        elbow_angle = float(np.mean(valid_elbows)) if valid_elbows else None

        left_body_line_dev = self._body_line_angle(ls, lh, la)
        right_body_line_dev = self._body_line_angle(rs, rh, ra)
        valid_body = [a for a in [left_body_line_dev, right_body_line_dev] if a is not None]
        body_line_dev = float(np.mean(valid_body)) if valid_body else None

        frame_errors = []
        if low_conf:
            frame_errors.append("low_confidence")
        if body_line_dev is not None and body_line_dev > self.rules["max_body_line_deviation_deg"]:
            frame_errors.append("body_line_break")

        return {
            "rep_angle": elbow_angle,          # primary angle for rep counting
            "secondary_angle": body_line_dev, # optional extra metric
            "body_line_dev": body_line_dev,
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
            min_rep_angle <= self.rules["good_depth_elbow_angle_max"]
        )

        body_line_ok = (
            max_secondary_angle is not None and
            max_secondary_angle <= self.rules["max_body_line_deviation_deg"]
        )

        lockout_ok = (
            top_rep_angle is not None and
            top_rep_angle >= self.rules["lockout_elbow_angle_min"]
        )

        valid_timing = (
            duration_sec is not None and
            self.rules["min_rep_duration_sec"] <= duration_sec <= self.rules["max_rep_duration_sec"]
        )

        if not depth_ok:
            errors.append("insufficient_depth")
        if not body_line_ok:
            errors.append("body_line_break")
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
            "body_line_break": 30,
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
            "body_line_ok": body_line_ok,
            "lockout_ok": lockout_ok,
            "valid_rep": valid_rep,
            "score": score,
            "label": label,
            "errors": errors,
        }