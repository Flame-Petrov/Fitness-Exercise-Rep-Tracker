"""
Tests for the progress-screen queries in utils.progress_store (in-memory DB).
Run from the project folder:  python -m tests.test_progress_store   (or: pytest tests)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import progression  # noqa: E402
from utils.progress_store import ProgressStore  # noqa: E402


def _rep(store, exercise, ts, score=80, label="acceptable", valid=1, errors="", min_angle=None,
         max_progress=None, imported=0, session_id=None):
    with store.conn:
        store.conn.execute(
            """INSERT INTO reps(session_id, exercise, ts, score, label, valid, errors, min_angle, xp,
                                imported, max_progress)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session_id, exercise, ts, score, label, valid, errors, min_angle,
             progression.xp_for_rep(score, label, errors.split("|")), imported, max_progress),
        )


def _session(store, exercise, started_at, rep_count, score_sum, max_perfect_run=0):
    with store.conn:
        return store.conn.execute(
            """INSERT INTO sessions(exercise, source, started_at, rep_count, valid_reps, score_sum, max_perfect_run)
               VALUES (?, 'live', ?, ?, ?, ?, ?)""",
            (exercise, started_at, rep_count, rep_count, score_sum, max_perfect_run),
        ).lastrowid


def test_overview_zero_fills_untrained_keys():
    store = ProgressStore(":memory:")
    _rep(store, "squat", "2026-03-18T10:00:00", score=100, label="correct")
    _rep(store, "squat", "2026-10-16T10:00:00", score=60, valid=0)
    result = store.overview(["squat", "custom:never"])

    squat = result["squat"]
    assert squat["xp"] == 15 + 6
    assert (squat["reps"], squat["valid"], squat["avg_score"]) == (2, 1, 80)
    assert (squat["first_ts"], squat["last_ts"]) == ("2026-03-18T10:00:00", "2026-10-16T10:00:00")
    never = result["custom:never"]
    assert (never["xp"], never["reps"], never["valid"], never["last_ts"]) == (0.0, 0, 0, None)
    assert never["level_info"]["level"] == 1


def test_profile_lists_two_most_recent_known_exercises():
    store = ProgressStore(":memory:")
    _rep(store, "squat", "2026-10-01T10:00:00")
    _rep(store, "custom:a", "2026-10-03T10:00:00")
    _rep(store, "custom:deleted", "2026-10-04T10:00:00")
    _rep(store, "pushup", "2026-10-02T10:00:00")
    recent = store.profile(["squat", "pushup", "custom:a"])["recent"]
    assert [key for key, _ in recent] == ["custom:a", "pushup"]


def test_top_errors_merges_form_sides_and_counts_each_rep_once():
    store = ProgressStore(":memory:")
    _rep(store, "custom:a", "2026-10-16T10:00:00", errors="form:knee_lo:more|form:knee_hi:more")
    _rep(store, "custom:a", "2026-10-16T10:00:01", errors="form:knee_hi:less|invalid_rep_timing")
    _rep(store, "custom:a", "2026-10-16T10:00:02", errors="")
    _rep(store, "custom:a", "2026-10-16T10:00:03", errors="form:torso_lean:more")
    top = store.top_errors("custom:a", n=3)
    assert top[0] == ("form:knee", 2, 0.5)
    assert {code for code, _, _ in top[1:]} == {"form:torso_lean", "invalid_rep_timing"}
    assert store.top_errors("squat") == []


def test_records_use_the_same_filters_as_live_records():
    store = ProgressStore(":memory:")
    # deepest: imported, invalid and implausible (< 35° knee) reps don't count
    _rep(store, "squat", "2026-03-18T10:00:00", min_angle=40, imported=1)
    _rep(store, "squat", "2026-10-16T10:00:00", min_angle=50, valid=0)
    _rep(store, "squat", "2026-10-16T10:00:01", min_angle=26)
    _rep(store, "squat", "2026-10-16T10:00:02", min_angle=62)
    # best_avg: only sessions with BEST_AVG_MIN_REPS+ reps
    _session(store, "squat", "2026-10-15T09:00:00", rep_count=2, score_sum=200)
    _session(store, "squat", "2026-10-16T09:00:00", rep_count=5, score_sum=400, max_perfect_run=3)
    records = store.records("squat")

    assert records["deepest"] == (62.0, "2026-10-16T10:00:02")
    assert records["best_avg"] == (80.0, "2026-10-16T09:00:00")
    assert records["most_reps"] == (5.0, "2026-10-16T09:00:00")
    assert records["perfect_run"] == (3.0, "2026-10-16T09:00:00")
    assert records["best_range"] is None
    assert all(value is None for value in store.records("pushup").values())


def test_implausible_angle_does_not_break_the_deepest_record():
    store = ProgressStore(":memory:")
    session = store.start_session("squat", "live")
    store.record_rep(session, {"score": 90, "label": "correct", "valid_rep": True, "min_rep_angle": 70})
    glitch = store.record_rep(session, {"score": 90, "label": "correct", "valid_rep": True, "min_rep_angle": 26})
    deeper = store.record_rep(session, {"score": 90, "label": "correct", "valid_rep": True, "min_rep_angle": 60})
    assert "deepest" not in [kind for kind, _ in glitch.records]
    assert ("deepest", 60) in deeper.records
    assert store.records("squat")["deepest"][0] == 60


def test_xp_by_training_day_is_oldest_first_and_limited():
    store = ProgressStore(":memory:")
    for day in ("2026-03-18", "2026-10-16", "2026-05-01"):
        _rep(store, "squat", f"{day}T10:00:00", score=100, label="correct")
        _rep(store, "squat", f"{day}T11:00:00", score=50, valid=0)
    days = store.xp_by_training_day("squat", limit=2)
    assert days == [("2026-05-01", 20.0, 2, 1), ("2026-10-16", 20.0, 2, 1)]
    assert store.xp_by_training_day("pushup") == []


def test_quality_split_and_totals():
    store = ProgressStore(":memory:")
    _rep(store, "squat", "2000-01-01T10:00:00", label="correct")
    _rep(store, "squat", "2000-01-01T10:00:01", label="incorrect", valid=0)
    _rep(store, "custom:deleted", "2000-01-02T10:00:00", label="correct")
    assert store.quality_split("squat") == {"correct": 1, "incorrect": 1}
    totals = store.totals()
    assert (totals["reps"], totals["valid"], totals["training_days"]) == (3, 2, 0)
    assert totals["total_xp"] == 12 + 8 + 12


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} passed")
