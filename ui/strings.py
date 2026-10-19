"""All user-facing HUD copy in one place (English)."""

STRINGS = {
    "exercise": {"squat": "Squat", "pushup": "Push-ups"},   # selector shows .upper()
    "exercise_keys": {"squat": "1", "pushup": "2"},
    "phase": {"top": "Top", "descending": "Going down", "bottom": "Bottom", "ascending": "Coming up"},
    "reps_caption": "REPS",
    "depth_caption": "DEPTH",
    "live": "LIVE",
    "video": "VIDEO",
    "hints": [("1", "Squat"), ("2", "Push-ups"), ("Enter", "Menu"), ("R", "Reset"), ("Esc", "Quit")],
    "rep_label": {"correct": "Good", "acceptable": "OK", "incorrect": "Incorrect"},
    "points": "pts",
    "no_person_live": ("Step in front of the camera", "Your whole body must be visible in the frame"),
    "no_person_video": ("No person in view", "Analysis continues when someone appears in the frame"),
    "window_title": "Fitness Coach · {exercise}",
    # Progression
    "rank": {"beginner": "Beginner", "athlete": "Athlete", "pro": "Pro", "legend": "Legend"},
    "level_panel": "LEVEL {level}",
    "xp_gain": "+{xp} XP",
    "new_record": "NEW RECORD!",
    "records": {
        "most_reps": "Most reps: {value}",
        "deepest": {"squat": "Deepest squat: {value}°", "pushup": "Lowest push-up: {value}°"},
        "best_avg": "Best average score: {value} pts",
        "perfect_run": "Longest perfect streak: {value}",
        "best_range": "Widest range: {value} %",
    },
    "menu_custom": "MINE",
    "gauge_custom": "MOTION",
    "camera_hint": {"side": "Camera: side", "front": "Camera: front"},
    "switched_to": "Switched to {name}",
    "launcher_streak": "day streak",
    "launcher_level": "Level {level}",
    "launcher_xp": "{done} / {total} XP",
}


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# "Levels & progress" screen and its launcher entry points
PROGRESS = {
    "button": "Levels & progress",
    "library_button": "My exercises ({n})",
    "footer_hint": "Arrows + Enter: select · P: progress · Esc: quit",
    "teach_card": "Teach a new exercise",
    "window_title": "Fitness Coach · Levels & progress",
    "title": "Levels & progress",
    "back": "‹ Back to menu",
    "sum.xp": "TOTAL XP",
    "sum.valid": "CORRECT REPS",
    "sum.best": "HIGHEST LEVEL",
    "sum.days": "TRAINING DAYS",
    "sum.valid_of": "of {n}",
    "sum.days_ctx": "last 30 days",
    "filter.all": "All {n}",
    "filter.builtin": "Built-in {n}",
    "filter.custom": "Mine {n}",
    "sort": "Sort: {by}",
    "sort.level": "Level",
    "sort.recent": "Recently trained",
    "sort.name": "Name",
    "sort.recent_short": "Recent",   # in the toolbar label, where the full text doesn't fit
    "row.xp": "{done} / {total} XP · {left} XP to go",
    "never": "Not trained yet",
    "kind.builtin": "Built-in · since {date}",
    "kind.custom": "My exercise · since {date}",
    "kind.builtin_new": "Built-in",
    "kind.custom_new": "My exercise",
    "to_next": "{done} / {total} XP to level {next}",
    "perfect_reps": "≈ {k} perfect reps",
    "perfect_rep": "≈ 1 perfect rep",
    "train": "Train",
    "ladder": "RANKS",
    "to_rank": "To {rank}: {levels} more levels · ≈ {xp} XP",
    "to_rank_one": "To {rank}: 1 more level · ≈ {xp} XP",
    "max_rank": "Highest rank reached",
    "rank_level": "level {n}",
    "stat.reps": "REPS",
    "stat.valid": "CORRECT",
    "stat.avg": "AVERAGE SCORE",
    "stat.last": "LAST TRAINED",
    "chart.xp": "XP PER TRAINING DAY",
    "chart.single_day": "Train on more days to see your progress",
    "tooltip.day": "{date} · {xp} XP · {reps} reps · {valid} correct",
    "tooltip.quality": "{label}: {n} ({pct} %)",
    "quality": "REP QUALITY",
    "errors": "MOST COMMON MISTAKES",
    "no_errors": "No common mistakes 👏",
    "records": "RECORDS",
    "no_record": "—",
    "best_avg_hint": "after your first set of {n}+ reps",
    "empty": "You haven't trained this exercise yet",
    "empty_list": "No exercises in this filter",
}

RELATIVE_DAYS = {
    "today": "today", "yesterday": "yesterday", "days": "{n} days ago",
    "month": "1 month ago", "months": "{n} months ago",
}

ERROR_LABELS = {
    "insufficient_depth": "Not deep enough",
    "torso_lean": "Torso leaning",
    "incomplete_lockout": "Incomplete lockout",
    "invalid_rep_timing": "Uneven tempo",
    "low_confidence": "Not clearly visible",
    "body_line_break": "Broken body line",
    "insufficient_range": "Partial range",
}
FORM_ERROR_LABEL = "Form: {joint}"

RECORD_CAPTIONS = {
    "most_reps": "Most reps in a set",
    "perfect_run": "Longest perfect streak",
    "best_avg": "Best average score",
    "deepest": {"squat": "Deepest squat", "pushup": "Lowest push-up"},
    "best_range": "Widest range",
}


def record_text(kind: str, value, exercise: str) -> str:
    template = STRINGS["records"][kind]
    if isinstance(template, dict):
        template = template[exercise]
    return template.format(value=value)


def record_caption(kind: str, exercise: str) -> str:
    caption = RECORD_CAPTIONS[kind]
    return caption[exercise] if isinstance(caption, dict) else caption


def error_label(code: str) -> str:
    """Rep error code → display label; "form:<joint>" uses the custom-exercise joint names."""
    if code.startswith("form:"):
        from core.custom.features import FEATURE_LABELS
        feature = code.split(":")[1]
        joint = FEATURE_LABELS.get(feature) or FEATURE_LABELS.get(f"{feature}_lo") or feature
        return FORM_ERROR_LABEL.format(joint=joint)
    return ERROR_LABELS.get(code, code)


def format_xp(xp: float) -> str:
    return f"{xp:.0f}" if float(xp).is_integer() else f"{xp:.1f}"


def format_int(n: float) -> str:
    """1495 → "1,495"; halves round up (450.5 → 451)."""
    value = int(abs(n) + 0.5) * (-1 if n < 0 else 1)
    return f"{value:,}"


def format_date(day, with_year: bool = True) -> str:
    """date / datetime → "16 Oct 2026" (or "16 Oct"). Not via locale: it's unreliable on Windows."""
    text = f"{day.day} {MONTHS[day.month - 1]}"
    return f"{text} {day.year}" if with_year else text


def relative_day(day, today) -> str:
    days = (today - day).days
    if days <= 0:
        return RELATIVE_DAYS["today"]
    if days == 1:
        return RELATIVE_DAYS["yesterday"]
    if days < 30:
        return RELATIVE_DAYS["days"].format(n=days)
    months = days // 30
    return RELATIVE_DAYS["month"] if months == 1 else RELATIVE_DAYS["months"].format(n=months)
