from config.pushup_rules import PUSHUP_RULES
from core.geometry import confident_side_angle, visibility_mask


class PushupAnalyzer:
    def __init__(self):
        self.rules = PUSHUP_RULES

    # (a, b, c) joints per side; the angle is measured at b
    ELBOW_SIDES = ((5, 7, 9), (6, 8, 10))       # shoulder – elbow – wrist
    BODY_LINE_SIDES = ((5, 11, 15), (6, 12, 16))  # shoulder – hip – ankle

    def extract_frame_features(self, kpts_xy, kpts_conf, visible=None):
        """
        Angles come only from joints the model actually sees: the most confident
        fully visible side, never an average with a guessed (hidden) side.
        """
        if visible is None:
            visible = visibility_mask(kpts_conf)

        elbow_angle, elbow_side, side_conf = confident_side_angle(kpts_xy, kpts_conf, visible, self.ELBOW_SIDES)
        body_angle, _, _ = confident_side_angle(kpts_xy, kpts_conf, visible, self.BODY_LINE_SIDES)
        # Ideal push-up body line is close to 180 deg; we measure the deviation from it
        body_line_dev = abs(180.0 - body_angle) if body_angle is not None else None

        low_conf = elbow_angle is None or side_conf < self.rules["min_pose_conf"]

        frame_errors = []
        if low_conf:
            frame_errors.append("low_confidence")
        if body_line_dev is not None and body_line_dev > self.rules["max_body_line_deviation_deg"]:
            frame_errors.append("body_line_break")

        return {
            "rep_angle": elbow_angle,          # primary angle for rep counting
            "rep_joint": elbow_side[1] if elbow_side else None,
            "secondary_angle": body_line_dev,  # optional extra metric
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
