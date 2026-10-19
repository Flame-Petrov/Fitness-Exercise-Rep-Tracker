"""
Progression rules: XP per rep, levels, ranks and daily streaks.

Pure functions only; persistence lives in utils/progress_store.py.
"""
import math
from datetime import date, timedelta
from typing import Dict, Iterable, Tuple

# XP
XP_PER_SCORE_POINT = 0.1          # XP = score / 10
CORRECT_REP_BONUS = 1.5           # ×1.5 for a "correct" rep
NO_XP_ERRORS = {"invalid_rep_timing"}

# Levels: reaching level L needs XP_LEVEL_STEP × L × (L − 1) total XP
# (L2 = 50, L5 = 500, L10 = 2 250, L20 = 9 500; a perfect rep is worth 15 XP)
XP_LEVEL_STEP = 25

# Ranks by minimum level
RANKS: Tuple[Tuple[int, str], ...] = (
    (20, "legend"),
    (10, "pro"),
    (5, "athlete"),
    (1, "beginner"),
)

# Streak: a day counts when it has at least this many valid reps (all exercises together)
STREAK_MIN_VALID_REPS = 10

# A session's average score only counts as a record with enough reps behind it
BEST_AVG_MIN_REPS = 5

# Smallest joint angle a real rep can reach. Below it the angle is a pose glitch:
# the rep still counts, but it can't set the "deepest" record.
MIN_PLAUSIBLE_ANGLE = {"squat": 35.0, "pushup": 30.0}   # knee / elbow

# XP of a perfect rep (score 100, "correct"): 15
PERFECT_REP_XP = 100 * XP_PER_SCORE_POINT * CORRECT_REP_BONUS


def xp_for_rep(score: float, label: str, errors: Iterable[str]) -> float:
    if NO_XP_ERRORS.intersection(errors):
        return 0.0
    xp = score * XP_PER_SCORE_POINT
    if label == "correct":
        xp *= CORRECT_REP_BONUS
    return round(xp, 1)


def xp_for_level(level: int) -> float:
    return XP_LEVEL_STEP * level * (level - 1)


def level_from_xp(xp: float) -> int:
    level = int((1 + math.sqrt(1 + 4 * max(0.0, xp) / XP_LEVEL_STEP)) / 2)
    # guard against float rounding at exact thresholds
    while xp_for_level(level + 1) <= xp:
        level += 1
    while level > 1 and xp_for_level(level) > xp:
        level -= 1
    return max(1, level)


def rank_for_level(level: int) -> str:
    for min_level, rank in RANKS:
        if level >= min_level:
            return rank
    return RANKS[-1][1]


def level_info(xp: float) -> Dict[str, object]:
    level = level_from_xp(xp)
    floor_xp, next_xp = xp_for_level(level), xp_for_level(level + 1)
    return {
        "xp": xp,
        "level": level,
        "rank": rank_for_level(level),
        "level_xp": xp - floor_xp,          # XP earned inside the current level
        "level_span": next_xp - floor_xp,   # XP the current level needs in total
        "progress": (xp - floor_xp) / (next_xp - floor_xp),
    }


def current_streak(valid_reps_per_day: Dict[date, int], today: date) -> int:
    """
    Consecutive qualifying days ending today. If today doesn't qualify yet the
    streak is still alive from yesterday (the day isn't over).
    """
    def qualifies(day: date) -> bool:
        return valid_reps_per_day.get(day, 0) >= STREAK_MIN_VALID_REPS

    day = today if qualifies(today) else today - timedelta(days=1)
    streak = 0
    while qualifies(day):
        streak += 1
        day -= timedelta(days=1)
    return streak
