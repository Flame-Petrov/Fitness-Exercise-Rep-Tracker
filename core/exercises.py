"""
Exercise registry (spec §8.4): built-in exercises plus the user's custom ones.
Replaces app.build_mode(); everything that lists exercises (HUD menu, hotkeys,
window title) asks the registry.
"""
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from config.pushup_rules import PUSHUP_RULES
from config.squat_rules import SQUAT_RULES
from core.custom.analyzer import CustomAnalyzer
from core.custom.counter import CustomCounter
from core.feedback import register_severity
from core.pushup_analyzer import PushupAnalyzer
from core.rep_counter import RepCounter
from core.squat_analyzer import SquatAnalyzer
from utils.logger import CSVRepLogger

CUSTOM_PREFIX = "custom:"
CUSTOM_HOTKEYS = "3456789"           # the 8th+ custom exercise is menu-only
CUSTOM_RULES = {"smoothing_min_cutoff": 1.0, "smoothing_beta": 0.05}


@dataclass(frozen=True)
class ExerciseDef:
    key: str                 # "squat" | "pushup" | "custom:<id>"
    name: str                # "Клек"
    short_label: str         # "КЛЕК"
    kind: str                # "builtin" | "custom"
    hotkey: Optional[str]    # "1".."9"
    camera_view: Optional[str] = None


BUILTINS: Tuple[ExerciseDef, ...] = (
    ExerciseDef("squat", "Клек", "КЛЕК", "builtin", "1"),
    ExerciseDef("pushup", "Лицеви опори", "ЛИЦЕВИ ОПОРИ", "builtin", "2"),
)
BUILTIN_NAMES = tuple(d.name for d in BUILTINS)


def is_custom(key: str) -> bool:
    return key.startswith(CUSTOM_PREFIX)


class ExerciseRegistry:
    def __init__(self, store, log_dir: str):
        """store: services.exercise_store.ExerciseStore (or None for built-ins only)."""
        self.store = store
        self.log_dir = log_dir
        self.refresh()

    def refresh(self):
        """Re-reads custom exercises from disk (after the Studio saved or deleted one)."""
        customs = self.store.list() if self.store is not None else []
        self._custom = {exercise.key: exercise for exercise in customs}
        defs: List[ExerciseDef] = list(BUILTINS)
        for i, exercise in enumerate(customs):
            hotkey = CUSTOM_HOTKEYS[i] if i < len(CUSTOM_HOTKEYS) else None
            defs.append(ExerciseDef(exercise.key, exercise.name, exercise.short_label, "custom",
                                    hotkey, exercise.camera_view))
        self._defs = defs

    def list(self) -> List[ExerciseDef]:
        return list(self._defs)

    def get(self, key: str) -> Optional[ExerciseDef]:
        return next((d for d in self._defs if d.key == key), None)

    def by_hotkey(self, digit: str) -> Optional[ExerciseDef]:
        return next((d for d in self._defs if d.hotkey == digit), None)

    def custom(self, key: str):
        return self._custom.get(key)

    def build(self, key: str):
        """→ (analyzer, counter, logger, rules) for the live loop."""
        if key == "pushup":
            rules = PUSHUP_RULES
            return (PushupAnalyzer(),
                    RepCounter(top_threshold=rules["top_elbow_angle"], bottom_threshold=rules["bottom_elbow_angle"]),
                    CSVRepLogger(os.path.join(self.log_dir, "pushup_reps.csv")),
                    rules)
        if key == "squat":
            rules = SQUAT_RULES
            return (SquatAnalyzer(),
                    RepCounter(top_threshold=rules["standing_knee_angle"], bottom_threshold=rules["bottom_knee_angle"]),
                    CSVRepLogger(os.path.join(self.log_dir, "squat_reps.csv")),
                    rules)

        exercise = self._custom[key]
        analyzer = CustomAnalyzer(exercise.model, exercise.cues)
        for cue_name, text in analyzer.cues.items():
            register_severity(text, "warning" if cue_name == "insufficient_range" else "danger")
        return (analyzer,
                CustomCounter(exercise.model),
                CSVRepLogger(os.path.join(self.log_dir, f"custom_{exercise.id}.csv")),
                dict(CUSTOM_RULES))

    def menu_items(self) -> Tuple[Tuple[str, str, Optional[str], str], ...]:
        """(key, label, hotkey, kind) rows for the HUD selector menu."""
        return tuple((d.key, d.name, d.hotkey, d.kind) for d in self._defs)

    def custom_count(self) -> int:
        return len(self._custom)
