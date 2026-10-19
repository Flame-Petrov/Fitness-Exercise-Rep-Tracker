from config.squat_rules import SQUAT_RULES
from core.geometry import confident_side_angle, midpoint, torso_angle_from_vertical, visibility_mask


class SquatAnalyzer:
    def __init__(self):
        self.rules = SQUAT_RULES

    # (a, b, c) joints per side; the angle is measured at b
    KNEE_SIDES = ((11, 13, 15), (12, 14, 16))   # hip – knee – ankle
    HIP_SIDES = ((5, 11, 13), (6, 12, 14))      # shoulder – hip – knee
    TORSO_SIDES = ((5, 11), (6, 12))            # shoulder – hip

    def _torso_angle(self, kpts_xy, kpts_conf, visible):
        if all(visible[i] for i in (5, 6, 11, 12)):
            return torso_angle_from_vertical(midpoint(kpts_xy[5], kpts_xy[6]), midpoint(kpts_xy[11], kpts_xy[12]))
        sides = [(s, h) for s, h in self.TORSO_SIDES if visible[s] and visible[h]]
        if not sides:
            return None
        s, h = max(sides, key=lambda side: kpts_conf[side[0]] + kpts_conf[side[1]])
        return torso_angle_from_vertical(kpts_xy[s], kpts_xy[h])

    def extract_frame_features(self, kpts_xy, kpts_conf, visible=None):
        """
        Angles come only from joints the model actually sees: the most confident
        fully visible side, never an average with a guessed (hidden) side.
        """
        if visible is None:
            visible = visibility_mask(kpts_conf)

        knee_angle, knee_side, side_conf = confident_side_angle(kpts_xy, kpts_conf, visible, self.KNEE_SIDES)
        hip_angle, _, _ = confident_side_angle(kpts_xy, kpts_conf, visible, self.HIP_SIDES)
        torso_angle = self._torso_angle(kpts_xy, kpts_conf, visible)

        low_conf = knee_angle is None or side_conf < self.rules["min_pose_conf"]

        frame_errors = []
        if low_conf:
            frame_errors.append("low_confidence")
        if torso_angle is not None and torso_angle > self.rules["max_torso_lean_deg"]:
            frame_errors.append("torso_lean")

        return {
            "rep_angle": knee_angle,
            "rep_joint": knee_side[1] if knee_side else None,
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
