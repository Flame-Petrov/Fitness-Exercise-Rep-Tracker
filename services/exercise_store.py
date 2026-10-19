"""
Custom exercises on disk (spec §8.5): data/exercises/<id>/exercise.json + clip,
keypoints and thumbnail. Writes are atomic; unreadable folders are skipped.
"""
import json
import os
import secrets
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from core.custom import ExerciseModel, RepMark

SCHEMA_VERSION = 1
DRAFTS_DIR = "_drafts"
TRASH_DIR = "_trash"

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht",
    "ъ": "a", "ь": "y", "ю": "yu", "я": "ya",
}

# Default cues saved while the UI was in Bulgarian. They are dropped on load so the
# English defaults apply; cues the user wrote themselves are kept.
_LEGACY_DEFAULT_CUES = {
    "Довърши движението", "Внимавай с лакътя", "Внимавай с рамото", "Внимавай с таза",
    "Внимавай с коляното", "Внимавай с торса", "Внимавай с тялото",
}


def slugify(name: str) -> str:
    out = []
    for ch in name.strip().lower():
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ch.isascii() and ch.isalnum():
            out.append(ch)
        else:
            out.append("-")
    slug = "-".join(part for part in "".join(out).split("-") if part)
    return slug[:24] or "exercise"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def atomic_write_text(path: Path, text: str):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class CustomExercise:
    id: str
    name: str
    short_label: str
    model: ExerciseModel
    marks: List[RepMark]
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    camera_view: str = "side"
    excluded: List[str] = field(default_factory=list)
    cues: Dict[str, str] = field(default_factory=dict)
    validation: Dict = field(default_factory=dict)
    clip: Dict = field(default_factory=dict)
    folder: Optional[Path] = None

    @property
    def key(self) -> str:
        return f"custom:{self.id}"

    @property
    def valid_rep_count(self) -> int:
        return sum(1 for m in self.marks if m.valid)

    def to_json(self) -> Dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "name": self.name,
            "short_label": self.short_label,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "camera_view": self.camera_view,
            "clip": self.clip,
            "marks": [m.__dict__ for m in self.marks],
            "excluded": list(self.excluded),
            "model": self.model.to_dict(),
            "validation": {k: v for k, v in self.validation.items() if k != "detected"},
            "cues": self.cues,
        }

    @staticmethod
    def from_json(data: Dict, folder: Path) -> "CustomExercise":
        return CustomExercise(
            id=data["id"],
            name=data["name"],
            short_label=data.get("short_label") or data["name"].upper()[:14],
            model=ExerciseModel.from_dict(data["model"]),
            marks=[RepMark(**m) for m in data.get("marks", [])],
            created_at=data.get("created_at", now_iso()),
            updated_at=data.get("updated_at", now_iso()),
            camera_view=data.get("camera_view", "side"),
            excluded=list(data.get("excluded", [])),
            cues={k: v for k, v in data.get("cues", {}).items() if v not in _LEGACY_DEFAULT_CUES},
            validation=dict(data.get("validation", {})),
            clip=dict(data.get("clip", {})),
            folder=folder,
        )


class ExerciseStore:
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ reading
    def list(self) -> List[CustomExercise]:
        exercises = []
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir() or folder.name.startswith("_"):
                continue
            exercise = self._read(folder)
            if exercise is not None:
                exercises.append(exercise)
        return sorted(exercises, key=lambda e: e.created_at)

    def load(self, exercise_id: str) -> Optional[CustomExercise]:
        folder = self.root / exercise_id
        return self._read(folder) if folder.is_dir() else None

    def _read(self, folder: Path) -> Optional[CustomExercise]:
        path = folder / "exercise.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"[WARN] Skipping custom exercise {folder.name}: {e}")
            return None
        if int(data.get("schema_version", 0)) > SCHEMA_VERSION:
            print(f"[WARN] Skipping {folder.name}: the exercise was created by a newer version")
            return None
        try:
            return CustomExercise.from_json(data, folder)
        except (KeyError, TypeError, ValueError) as e:
            print(f"[WARN] Skipping custom exercise {folder.name}: {e}")
            return None

    def name_taken(self, name: str, ignore_id: Optional[str] = None, builtin_names=()) -> bool:
        wanted = name.strip().casefold()
        if any(wanted == n.casefold() for n in builtin_names):
            return True
        return any(e.name.strip().casefold() == wanted and e.id != ignore_id for e in self.list())

    # ------------------------------------------------------------ writing
    def new_id(self, name: str) -> str:
        while True:
            candidate = f"{slugify(name)}-{secrets.token_hex(2)}"
            if not (self.root / candidate).exists():
                return candidate

    def save(self, exercise: CustomExercise, files: Optional[Dict[str, str]] = None) -> CustomExercise:
        """
        Writes exercise.json (atomically) and copies `files` ({name in folder: source path})
        into data/exercises/<id>/.
        """
        folder = self.root / exercise.id
        folder.mkdir(parents=True, exist_ok=True)
        for target_name, source in (files or {}).items():
            source_path = Path(source)
            target = folder / target_name
            if source_path.resolve() != target.resolve():
                tmp = target.with_name(target.name + ".tmp")
                shutil.copyfile(source_path, tmp)
                os.replace(tmp, target)
        exercise.updated_at = now_iso()
        exercise.folder = folder
        atomic_write_text(folder / "exercise.json", json.dumps(exercise.to_json(), ensure_ascii=False, indent=2))
        return exercise

    def rename(self, exercise_id: str, name: str, short_label: str) -> Optional[CustomExercise]:
        exercise = self.load(exercise_id)
        if exercise is None:
            return None
        exercise.name, exercise.short_label = name.strip(), short_label.strip()
        return self.save(exercise)

    def delete(self, exercise_id: str) -> bool:
        """Moves the folder to data/exercises/_trash/ (restorable by hand)."""
        folder = self.root / exercise_id
        if not folder.is_dir():
            return False
        trash = self.root / TRASH_DIR
        trash.mkdir(exist_ok=True)
        target = trash / exercise_id
        if target.exists():
            target = trash / f"{exercise_id}-{secrets.token_hex(2)}"
        shutil.move(str(folder), str(target))
        return True

    # ------------------------------------------------------------ drafts
    def drafts_root(self) -> Path:
        path = self.root / DRAFTS_DIR
        path.mkdir(exist_ok=True)
        return path

    def new_draft_dir(self) -> Path:
        draft = self.drafts_root() / datetime.now().strftime("%Y%m%d-%H%M%S")
        draft.mkdir(parents=True, exist_ok=True)
        return draft

    def latest_draft(self) -> Optional[Path]:
        drafts = [d for d in self.drafts_root().iterdir() if d.is_dir() and (d / "draft.json").exists()]
        return max(drafts, key=lambda d: (d / "draft.json").stat().st_mtime) if drafts else None

    def delete_draft(self, draft_dir: Path):
        if draft_dir and draft_dir.is_dir() and draft_dir.parent == self.drafts_root():
            shutil.rmtree(draft_dir, ignore_errors=True)
