def build_live_feedback(frame_features, rep_state, exercise):
    frame_errors = frame_features.get("frame_errors", [])
    rep_angle = frame_features.get("rep_angle")

    if frame_features.get("low_confidence", False):
        return "Застани по-ясно пред камерата"

    if exercise == "squat":
        if "torso_lean" in frame_errors:
            return "Изправи торса"

        if rep_state in ("descending", "bottom"):
            if rep_angle is not None and rep_angle > 115:
                return "Слез по-дълбоко"
            return "Продължи"

        if rep_state == "ascending":
            return "Изправи се горе"

        if rep_state == "top":
            return "Готов"

    elif exercise == "pushup":
        if "body_line_break" in frame_errors:
            return "Стегни тялото"

        if rep_state in ("descending", "bottom"):
            if rep_angle is not None and rep_angle > 100:
                return "Слез по-долу"
            return "Продължи"

        if rep_state == "ascending":
            return "Разгъни ръцете горе"

        if rep_state == "top":
            return "Готов"

    return "Следи формата"


def build_feedback_from_summary(rep_summary, exercise):
    errors = rep_summary.get("errors", [])

    if not errors:
        return "Добро повторение"

    if exercise == "squat":
        priority = [
            "insufficient_depth",
            "torso_lean",
            "incomplete_lockout",
            "invalid_rep_timing",
            "low_confidence",
        ]
        mapping = {
            "insufficient_depth": "Слез по-дълбоко",
            "torso_lean": "Изправи торса",
            "incomplete_lockout": "Изправи се горе докрай",
            "invalid_rep_timing": "Контролирай темпото",
            "low_confidence": "Застани по-ясно пред камерата",
        }
    else:
        priority = [
            "insufficient_depth",
            "body_line_break",
            "incomplete_lockout",
            "invalid_rep_timing",
            "low_confidence",
        ]
        mapping = {
            "insufficient_depth": "Слез по-долу",
            "body_line_break": "Стегни тялото",
            "incomplete_lockout": "Разгъни ръцете докрай",
            "invalid_rep_timing": "Контролирай темпото",
            "low_confidence": "Застани по-ясно пред камерата",
        }

    for key in priority:
        if key in errors:
            return mapping[key]

    return "Коригирай формата"