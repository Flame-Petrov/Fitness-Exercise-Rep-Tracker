def build_live_feedback(frame_features, rep_state, exercise):
    frame_errors = frame_features.get("frame_errors", [])
    rep_angle = frame_features.get("rep_angle")

    if frame_features.get("low_confidence", False):
        return "Stand clearly in view of the camera"

    if exercise == "squat":
        if "torso_lean" in frame_errors:
            return "Keep your back straight"

        if rep_state in ("descending", "bottom"):
            if rep_angle is not None and rep_angle > 115:
                return "Go deeper"
            return "Keep going"

        if rep_state == "ascending":
            return "Stand up tall"

        if rep_state == "top":
            return "Ready"

    elif exercise == "pushup":
        if "body_line_break" in frame_errors:
            return "Brace your body"

        if rep_state in ("descending", "bottom"):
            if rep_angle is not None and rep_angle > 100:
                return "Go lower"
            return "Keep going"

        if rep_state == "ascending":
            return "Straighten your arms"

        if rep_state == "top":
            return "Ready"

    return "Watch your form"


def build_feedback_from_summary(rep_summary, exercise):
    errors = rep_summary.get("errors", [])

    if not errors:
        return "Good rep"

    if exercise == "squat":
        priority = [
            "insufficient_depth",
            "torso_lean",
            "incomplete_lockout",
            "invalid_rep_timing",
            "low_confidence",
        ]
        mapping = {
            "insufficient_depth": "Go deeper",
            "torso_lean": "Keep your back straight",
            "incomplete_lockout": "Stand all the way up",
            "invalid_rep_timing": "Control the tempo",
            "low_confidence": "Stand clearly in view of the camera",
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
            "insufficient_depth": "Go lower",
            "body_line_break": "Brace your body",
            "incomplete_lockout": "Lock out your arms",
            "invalid_rep_timing": "Control the tempo",
            "low_confidence": "Stand clearly in view of the camera",
        }

    for key in priority:
        if key in errors:
            return mapping[key]

    return "Fix your form"

FEEDBACK_SEVERITY = {
    "Ready": "success",
    "Good rep": "success",
    "Switched to squat": "info",
    "Switched to push-ups": "info",
    "Counter reset": "info",
    "Your whole body must be in frame": "warning",
    "Make sure the movement is in frame": "warning",
    "Keep going": "info",
    "Watch your form": "info",
    "Go deeper": "warning",
    "Go lower": "warning",
    "Stand up tall": "warning",
    "Stand all the way up": "warning",
    "Straighten your arms": "warning",
    "Lock out your arms": "warning",
    "Control the tempo": "warning",
    "Keep your back straight": "danger",
    "Brace your body": "danger",
    "Fix your form": "danger",
    "Stand clearly in view of the camera": "danger",
}


def feedback_severity(text: str) -> str:
    return FEEDBACK_SEVERITY.get(text, "info")


def register_severity(text: str, severity: str):
    """Custom exercises bring their own cue texts (form cues are "danger")."""
    FEEDBACK_SEVERITY.setdefault(text, severity)


# ---------------------------------------------------------------- custom exercises
CUSTOM_GO_ON = "Keep going"
CUSTOM_RETURN = "Return to the start position"
FEEDBACK_SEVERITY.setdefault(CUSTOM_RETURN, "warning")
FEEDBACK_SEVERITY.setdefault("Finish the movement", "warning")


def build_custom_live_feedback(frame_features, rep_state, analyzer):
    if frame_features.get("low_confidence", False):
        return "Stand clearly in view of the camera"

    form_errors = [e for e in frame_features.get("frame_errors", []) if e.startswith("form:")]
    if form_errors:
        return analyzer.form_cue(form_errors[0])

    if rep_state in ("descending", "bottom"):
        return CUSTOM_GO_ON
    if rep_state == "ascending":
        return CUSTOM_RETURN
    return "Ready"


def build_custom_feedback_from_summary(rep_summary, analyzer):
    errors = rep_summary.get("errors", [])
    if not errors:
        return "Good rep"
    if "insufficient_range" in errors:
        return analyzer.cues.get("insufficient_range", "Finish the movement")
    form_errors = [e for e in errors if e.startswith("form:")]
    if form_errors:
        return analyzer.form_cue(form_errors[0])
    if "invalid_rep_timing" in errors:
        return "Control the tempo"
    if "low_confidence" in errors:
        return "Stand clearly in view of the camera"
    return "Fix your form"
