import csv
import os
from datetime import datetime


class CSVRepLogger:
    def __init__(self, output_path="data/logs/squat_reps.csv"):
        self.output_path = output_path
        os.makedirs(os.path.dirname(self.output_path), exist_ok=True)
        self._ensure_header()

    def _ensure_header(self):
        if not os.path.exists(self.output_path) or os.path.getsize(self.output_path) == 0:
            with open(self.output_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "timestamp",
                    "rep_index",
                    "duration_sec",
                    "min_knee_angle",
                    "max_torso_lean",
                    "top_knee_angle",
                    "top_hip_angle",
                    "depth_ok",
                    "torso_ok",
                    "lockout_ok",
                    "valid_rep",
                    "score",
                    "label",
                    "errors"
                ])

    def log_rep(self, rep_summary: dict):
        secondary_ok = rep_summary.get("torso_ok")
        if secondary_ok is None:
            secondary_ok = rep_summary.get("body_line_ok")

        with open(self.output_path, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                datetime.now().isoformat(timespec="seconds"),
                rep_summary.get("rep_index"),
                rep_summary.get("duration_sec"),
                rep_summary.get("min_rep_angle"),
                rep_summary.get("max_secondary_angle"),
                rep_summary.get("top_rep_angle"),
                None,
                rep_summary.get("depth_ok"),
                secondary_ok,
                rep_summary.get("lockout_ok"),
                rep_summary.get("valid_rep"),
                rep_summary.get("score"),
                rep_summary.get("label"),
                "|".join(rep_summary.get("errors", [])),
            ])
