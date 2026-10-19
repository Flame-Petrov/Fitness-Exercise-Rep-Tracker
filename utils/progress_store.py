"""
Persistent progression data (XP, levels, streaks, personal records) in SQLite.

The database file lives in the project's data/ folder. On first use the
existing CSV rep logs are imported once, so earlier workouts count toward XP
and the streak.
"""
import csv
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional, Set, Tuple

from core import progression

EXERCISES = ("squat", "pushup")
SCHEMA_VERSION = "1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise        TEXT    NOT NULL,
    source          TEXT    NOT NULL,
    started_at      TEXT    NOT NULL,
    ended_at        TEXT,
    rep_count       INTEGER NOT NULL DEFAULT 0,
    valid_reps      INTEGER NOT NULL DEFAULT 0,
    score_sum       INTEGER NOT NULL DEFAULT 0,
    max_perfect_run INTEGER NOT NULL DEFAULT 0,
    xp              REAL    NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reps (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER REFERENCES sessions(id),   -- NULL for reps imported from CSV
    exercise     TEXT    NOT NULL,
    ts           TEXT    NOT NULL,                  -- local time, ISO 8601
    rep_index    INTEGER,
    score        INTEGER NOT NULL,
    label        TEXT    NOT NULL,
    valid        INTEGER NOT NULL,
    errors       TEXT    NOT NULL DEFAULT '',
    min_angle    REAL,
    duration_sec REAL,
    xp           REAL    NOT NULL,
    imported     INTEGER NOT NULL DEFAULT 0,
    max_progress REAL                               -- custom exercises: how far the rep got (1 = peak)
);
CREATE INDEX IF NOT EXISTS reps_by_exercise ON reps(exercise);
CREATE INDEX IF NOT EXISTS reps_by_ts ON reps(ts);
CREATE INDEX IF NOT EXISTS sessions_by_exercise ON sessions(exercise);
"""

RECORD_KINDS = ("most_reps", "deepest", "best_range", "best_avg", "perfect_run")


def _error_group(code: str) -> str:
    """"form:shoulder_hi:more" → "form:shoulder"; other codes stay as they are."""
    if not code.startswith("form:"):
        return code
    feature = code.split(":")[1]
    if feature.endswith(("_lo", "_hi")):
        feature = feature[:-3]
    return f"form:{feature}"


@dataclass
class Session:
    """One exercise block: from start (or exercise switch / reset) until it ends."""
    exercise: str
    source: str
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    id: Optional[int] = None          # the DB row is created on the first rep
    rep_count: int = 0
    valid_reps: int = 0
    score_sum: int = 0
    perfect_run: int = 0
    max_perfect_run: int = 0
    xp: float = 0.0
    announced: Set[str] = field(default_factory=set)   # record kinds already toasted


@dataclass
class RepOutcome:
    xp: float
    records: List[Tuple[str, float]]   # (kind, new value) broken by this rep
    level: Dict[str, object]           # progression.level_info() after the rep
    leveled_up: bool


class ProgressStore:
    def __init__(self, db_path: str, csv_log_dir: Optional[str] = None):
        if os.path.dirname(db_path):   # ":memory:" (tests) has no folder
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(SCHEMA)
        self._migrate()
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        if csv_log_dir:
            self._import_csv_logs(csv_log_dir)

    def close(self):
        self.conn.close()

    def _migrate(self):
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(reps)")}
        if "max_progress" not in columns:   # databases created before custom exercises
            with self.conn:
                self.conn.execute("ALTER TABLE reps ADD COLUMN max_progress REAL")

    # ------------------------------------------------------------ queries
    def _scalar(self, sql: str, params=()):
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    def exercise_xp(self, exercise: str) -> float:
        return float(self._scalar("SELECT COALESCE(SUM(xp), 0) FROM reps WHERE exercise = ?", (exercise,)))

    def level(self, exercise: str) -> Dict[str, object]:
        return progression.level_info(self.exercise_xp(exercise))

    def streak(self, today: Optional[date] = None) -> int:
        rows = self.conn.execute(
            "SELECT substr(ts, 1, 10), COUNT(*) FROM reps WHERE valid = 1 GROUP BY substr(ts, 1, 10)"
        ).fetchall()
        per_day = {}
        for day_text, count in rows:
            try:
                per_day[date.fromisoformat(day_text)] = count
            except ValueError:
                continue
        return progression.current_streak(per_day, today or date.today())

    def profile(self, keys: Optional[List[str]] = None) -> Dict[str, object]:
        """
        Everything the launcher shows: the streak and the 2 most recently trained
        exercises as [(key, level_info)]. `keys` limits them to registered exercises.
        """
        rows = self.conn.execute(
            "SELECT exercise, COALESCE(SUM(xp), 0) FROM reps GROUP BY exercise ORDER BY MAX(ts) DESC"
        ).fetchall()
        recent = [(key, progression.level_info(xp)) for key, xp in rows if keys is None or key in keys]
        return {"streak": self.streak(), "recent": recent[:2]}

    # ------------------------------------------------------------ progress screen
    def overview(self, keys: List[str]) -> Dict[str, Dict]:
        """Per exercise key: xp, level_info, reps, valid, avg_score, first_ts, last_ts. Keys with no reps get zeros."""
        rows = self.conn.execute(
            """SELECT exercise, COALESCE(SUM(xp), 0), COUNT(*), COALESCE(SUM(valid), 0), AVG(score), MIN(ts), MAX(ts)
               FROM reps GROUP BY exercise"""
        ).fetchall()
        by_key = {row[0]: row[1:] for row in rows}
        result = {}
        for key in keys:
            xp, reps, valid, avg, first_ts, last_ts = by_key.get(key, (0.0, 0, 0, None, None, None))
            result[key] = {
                "xp": float(xp), "level_info": progression.level_info(float(xp)), "reps": reps, "valid": valid,
                "avg_score": avg, "first_ts": first_ts, "last_ts": last_ts,
            }
        return result

    def totals(self, days: int = 30) -> Dict[str, object]:
        """total_xp, reps and valid over every rep (deleted exercises too); training_days in the last `days`."""
        total_xp, reps, valid = self.conn.execute(
            "SELECT COALESCE(SUM(xp), 0), COUNT(*), COALESCE(SUM(valid), 0) FROM reps"
        ).fetchone()
        training_days = self._scalar(
            "SELECT COUNT(DISTINCT substr(ts, 1, 10)) FROM reps WHERE substr(ts, 1, 10) > date('now', 'localtime', ?)",
            (f"-{int(days)} days",),
        )
        return {"total_xp": float(total_xp), "reps": reps, "valid": valid, "training_days": training_days or 0}

    def xp_by_training_day(self, exercise: str, limit: int = 12) -> List[Tuple[str, float, int, int]]:
        """(day, xp, reps, valid) for the last `limit` days that have reps, oldest first."""
        rows = self.conn.execute(
            """SELECT substr(ts, 1, 10) AS d, SUM(xp), COUNT(*), SUM(valid) FROM reps
               WHERE exercise = ? GROUP BY d ORDER BY d DESC LIMIT ?""",
            (exercise, limit),
        ).fetchall()
        return [(d, float(xp), reps, valid) for d, xp, reps, valid in reversed(rows)]

    def quality_split(self, exercise: str) -> Dict[str, int]:
        """label ("correct" / "acceptable" / "incorrect") → rep count."""
        rows = self.conn.execute("SELECT label, COUNT(*) FROM reps WHERE exercise = ? GROUP BY label", (exercise,))
        return dict(rows.fetchall())

    def top_errors(self, exercise: str, n: int = 3) -> List[Tuple[str, int, float]]:
        """
        (code, count, share of this exercise's reps), most common first. A rep counts
        once per code; "form:<joint>_lo/_hi:<dir>" merge into "form:<joint>".
        """
        rows = self.conn.execute("SELECT errors FROM reps WHERE exercise = ?", (exercise,)).fetchall()
        counts: Dict[str, int] = {}
        for (errors,) in rows:
            for code in {_error_group(e) for e in (errors or "").split("|") if e}:
                counts[code] = counts.get(code, 0) + 1
        top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:n]
        return [(code, count, count / len(rows)) for code, count in top]

    def records(self, exercise: str) -> Dict[str, Optional[Tuple[float, str]]]:
        """
        kind → (value, ISO timestamp) or None, with the same filters as _new_records.
        best_range is a fraction (1 = learned peak); best_avg is in points.
        """
        def best(sql, params):
            row = self.conn.execute(sql, params).fetchone()
            return (float(row[0]), row[1]) if row and row[0] is not None else None

        return {
            "most_reps": best("""SELECT rep_count, started_at FROM sessions WHERE exercise = ? AND rep_count > 0
                                 ORDER BY rep_count DESC, started_at LIMIT 1""", (exercise,)),
            "deepest": best("""SELECT min_angle, ts FROM reps WHERE exercise = ? AND valid = 1 AND imported = 0
                               AND min_angle >= ? ORDER BY min_angle, ts LIMIT 1""",
                            (exercise, progression.MIN_PLAUSIBLE_ANGLE.get(exercise, 0.0))),
            "best_range": best("""SELECT max_progress, ts FROM reps WHERE exercise = ? AND valid = 1
                                  AND max_progress IS NOT NULL ORDER BY max_progress DESC, ts LIMIT 1""", (exercise,)),
            "best_avg": best("""SELECT CAST(score_sum AS REAL) / rep_count AS a, started_at FROM sessions
                                WHERE exercise = ? AND rep_count >= ? ORDER BY a DESC, started_at LIMIT 1""",
                             (exercise, progression.BEST_AVG_MIN_REPS)),
            "perfect_run": best("""SELECT max_perfect_run, started_at FROM sessions WHERE exercise = ?
                                   AND max_perfect_run > 0 ORDER BY max_perfect_run DESC, started_at LIMIT 1""",
                                (exercise,)),
        }

    # ------------------------------------------------------------ sessions
    def start_session(self, exercise: str, source: str) -> Session:
        return Session(exercise=exercise, source=source)

    def end_session(self, session: Optional[Session]):
        if session is None or session.id is None:
            return
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET ended_at = ? WHERE id = ?",
                (datetime.now().isoformat(timespec="seconds"), session.id),
            )

    def record_rep(self, session: Session, rep_summary: Dict) -> RepOutcome:
        errors = [e for e in rep_summary.get("errors", []) if e]
        score = int(rep_summary.get("score") or 0)
        label = str(rep_summary.get("label") or "")
        valid = bool(rep_summary.get("valid_rep"))
        min_angle = rep_summary.get("min_rep_angle")
        max_progress = rep_summary.get("max_progress")
        xp = progression.xp_for_rep(score, label, errors)
        before = self.level(session.exercise)

        session.rep_count += 1
        session.valid_reps += int(valid)
        session.score_sum += score
        session.perfect_run = session.perfect_run + 1 if label == "correct" else 0
        session.max_perfect_run = max(session.max_perfect_run, session.perfect_run)
        session.xp += xp

        with self.conn:
            if session.id is None:
                session.id = self.conn.execute(
                    "INSERT INTO sessions(exercise, source, started_at) VALUES (?, ?, ?)",
                    (session.exercise, session.source, session.started_at),
                ).lastrowid
            rep_id = self.conn.execute(
                """INSERT INTO reps(session_id, exercise, ts, rep_index, score, label, valid,
                                    errors, min_angle, duration_sec, xp, max_progress)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (session.id, session.exercise, datetime.now().isoformat(timespec="seconds"),
                 rep_summary.get("rep_index"), score, label, int(valid), "|".join(errors),
                 min_angle, rep_summary.get("duration_sec"), xp, max_progress),
            ).lastrowid
            self.conn.execute(
                """UPDATE sessions SET rep_count = ?, valid_reps = ?, score_sum = ?,
                                       max_perfect_run = ?, xp = ? WHERE id = ?""",
                (session.rep_count, session.valid_reps, session.score_sum,
                 session.max_perfect_run, session.xp, session.id),
            )

        records = self._new_records(session, rep_id, min_angle if valid else None,
                                    max_progress if valid else None)
        after = self.level(session.exercise)
        return RepOutcome(xp=xp, records=records, level=after, leveled_up=after["level"] > before["level"])

    # ------------------------------------------------------------ records
    def _new_records(self, session: Session, rep_id: int, valid_min_angle: Optional[float],
                     valid_max_progress: Optional[float] = None):
        """
        Records this rep just broke. A record needs an earlier value to beat (so a
        first-ever session doesn't toast everything), and each kind is announced
        at most once per session. Session-based records only see sessions recorded
        in the app, never the imported CSV history.
        """
        exercise, sid = session.exercise, session.id
        broken: List[Tuple[str, float]] = []

        def check(kind, value, previous, is_better):
            if kind in session.announced or previous is None or not is_better(value, previous):
                return
            session.announced.add(kind)
            broken.append((kind, value))

        check("most_reps", session.rep_count,
              self._scalar("SELECT MAX(rep_count) FROM sessions WHERE exercise = ? AND id != ?", (exercise, sid)),
              lambda new, old: new > old)

        # Imported CSV reps count for XP and the streak, but not for records: they were
        # logged before the full-body check and include implausible glitch angles.
        # Live reps below the plausible angle are glitches too and can't set the record.
        floor = progression.MIN_PLAUSIBLE_ANGLE.get(exercise, 0.0)
        if valid_min_angle is not None and valid_min_angle >= floor:
            check("deepest", round(valid_min_angle),
                  self._scalar("""SELECT MIN(min_angle) FROM reps WHERE exercise = ? AND valid = 1
                                  AND imported = 0 AND min_angle >= ? AND id != ?""", (exercise, floor, rep_id)),
                  lambda new, old: valid_min_angle < old)

        # Custom exercises have no single angle: their "deepest" is the biggest range of motion
        if valid_max_progress is not None:
            check("best_range", round(valid_max_progress * 100),
                  self._scalar("""SELECT MAX(max_progress) FROM reps WHERE exercise = ? AND valid = 1
                                  AND max_progress IS NOT NULL AND id != ?""", (exercise, rep_id)),
                  lambda new, old: valid_max_progress > old)

        if session.rep_count >= progression.BEST_AVG_MIN_REPS:
            average = session.score_sum / session.rep_count
            check("best_avg", round(average),
                  self._scalar("""SELECT MAX(CAST(score_sum AS REAL) / rep_count) FROM sessions
                                  WHERE exercise = ? AND id != ? AND rep_count >= ?""",
                               (exercise, sid, progression.BEST_AVG_MIN_REPS)),
                  lambda new, old: average > old)

        if session.max_perfect_run > 0:
            check("perfect_run", session.max_perfect_run,
                  self._scalar("""SELECT MAX(max_perfect_run) FROM sessions
                                  WHERE exercise = ? AND id != ? AND max_perfect_run > 0""", (exercise, sid)),
                  lambda new, old: new > old)
        return broken

    # ------------------------------------------------------------ CSV import
    def _import_csv_logs(self, csv_log_dir: str):
        if self._scalar("SELECT value FROM meta WHERE key = 'csv_imported'"):
            return

        rows = []
        for exercise in EXERCISES:
            path = os.path.join(csv_log_dir, f"{exercise}_reps.csv")
            if not os.path.exists(path):
                continue
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    try:
                        score = int(float(row["score"]))
                        label = row["label"]
                        errors = [e for e in (row.get("errors") or "").split("|") if e]
                        # the logger writes every exercise's min angle into this column
                        min_angle = float(row["min_knee_angle"]) if row.get("min_knee_angle") else None
                        duration = float(row["duration_sec"]) if row.get("duration_sec") else None
                        rows.append((
                            exercise, row["timestamp"], int(row.get("rep_index") or 0), score, label,
                            1 if row.get("valid_rep") == "True" else 0, "|".join(errors), min_angle,
                            duration, progression.xp_for_rep(score, label, errors),
                        ))
                    except (KeyError, ValueError):
                        continue

        with self.conn:
            self.conn.executemany(
                """INSERT INTO reps(exercise, ts, rep_index, score, label, valid, errors,
                                    min_angle, duration_sec, xp, imported)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                rows,
            )
            self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('csv_imported', ?)", (str(len(rows)),))
        if rows:
            print(f"[INFO] Imported {len(rows)} reps from the CSV logs into the progress database.")
