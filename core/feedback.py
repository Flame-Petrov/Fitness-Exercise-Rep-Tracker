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

FEEDBACK_SEVERITY = {
    "Готов": "success",
    "Добро повторение": "success",
    "Превключено на клек": "info",
    "Превключено на лицеви опори": "info",
    "Броячът е нулиран": "info",
    "Цялото тяло трябва да е в кадъра": "warning",
    "Застани така, че движението да се вижда в кадъра": "warning",
    "Продължи": "info",
    "Следи формата": "info",
    "Слез по-дълбоко": "warning",
    "Слез по-долу": "warning",
    "Изправи се горе": "warning",
    "Изправи се горе докрай": "warning",
    "Разгъни ръцете горе": "warning",
    "Разгъни ръцете докрай": "warning",
    "Контролирай темпото": "warning",
    "Изправи торса": "danger",
    "Стегни тялото": "danger",
    "Коригирай формата": "danger",
    "Застани по-ясно пред камерата": "danger",
}


def feedback_severity(text: str) -> str:
    return FEEDBACK_SEVERITY.get(text, "info")


def register_severity(text: str, severity: str):
    """Custom exercises bring their own cue texts (form cues are "danger")."""
    FEEDBACK_SEVERITY.setdefault(text, severity)


# ---------------------------------------------------------------- custom exercises
CUSTOM_GO_ON = "Продължи"
CUSTOM_RETURN = "Върни се в начална позиция"
FEEDBACK_SEVERITY.setdefault(CUSTOM_RETURN, "warning")
FEEDBACK_SEVERITY.setdefault("Довърши движението", "warning")


def build_custom_live_feedback(frame_features, rep_state, analyzer):
    if frame_features.get("low_confidence", False):
        return "Застани по-ясно пред камерата"

    form_errors = [e for e in frame_features.get("frame_errors", []) if e.startswith("form:")]
    if form_errors:
        return analyzer.form_cue(form_errors[0])

    if rep_state in ("descending", "bottom"):
        return CUSTOM_GO_ON
    if rep_state == "ascending":
        return CUSTOM_RETURN
    return "Готов"


def build_custom_feedback_from_summary(rep_summary, analyzer):
    errors = rep_summary.get("errors", [])
    if not errors:
        return "Добро повторение"
    if "insufficient_range" in errors:
        return analyzer.cues.get("insufficient_range", "Довърши движението")
    form_errors = [e for e in errors if e.startswith("form:")]
    if form_errors:
        return analyzer.form_cue(form_errors[0])
    if "invalid_rep_timing" in errors:
        return "Контролирай темпото"
    if "low_confidence" in errors:
        return "Застани по-ясно пред камерата"
    return "Коригирай формата"
