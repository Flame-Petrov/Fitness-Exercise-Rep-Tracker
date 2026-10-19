"""
StudioState: the single source of truth for the Studio (spec §8.2), plus undo
and draft persistence. Views read it and change it through StudioWindow, which
pushes an undo snapshot first; widgets never hold their own copy of the marks.
"""
import copy
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from core.custom import JOINT_GROUPS, RepMark, feature_sequence

UNDO_LEVELS = 100
EDIT_FADE_SEC = 0.25     # a skeleton correction blends out over this long past the outermost corrected frame
EDIT_BRIDGE_SEC = 1.0    # two corrections of a joint this close vouch for its visibility in between
EDIT_CONF = 0.95

KptEdits = Dict[Tuple[int, int], Tuple[float, float]]   # (frame, joint) → corrected (x, y) in source px


def apply_kpt_edits(kpts, conf, visible, edits: KptEdits, fps: float):
    """
    The AI skeleton with the user's corrections. Each correction is an offset from the
    AI point: between two corrected frames of a joint it is interpolated (the AI motion
    is kept, just shifted), past the outermost ones it fades out over EDIT_FADE_SEC.
    Returns corrected copies of (kpts, conf, visible).
    """
    kpts, conf, visible = kpts.copy(), conf.copy(), visible.copy()
    if not edits:
        return kpts, conf, visible
    T = len(kpts)
    fade = max(1, int(round(EDIT_FADE_SEC * (fps or 30.0))))
    bridge = int(round(EDIT_BRIDGE_SEC * (fps or 30.0)))
    by_joint: Dict[int, List[Tuple[int, Tuple[float, float]]]] = {}
    for (frame, joint), xy in edits.items():
        if 0 <= frame < T:
            by_joint.setdefault(joint, []).append((frame, xy))
    t = np.arange(T)
    for joint, items in by_joint.items():
        items.sort()
        frames = np.array([f for f, _ in items])
        offsets = np.array([np.asarray(xy, dtype=np.float64) - kpts[f, joint] for f, xy in items])
        shift = np.zeros((T, 2))
        for axis in (0, 1):
            shift[:, axis] = np.interp(t, frames, offsets[:, axis])   # flat beyond the ends…
        weight = np.ones(T)
        weight[t < frames[0]] = np.clip(1 - (frames[0] - t[t < frames[0]]) / fade, 0, 1)
        weight[t > frames[-1]] = np.clip(1 - (t[t > frames[-1]] - frames[-1]) / fade, 0, 1)   # …then faded
        kpts[:, joint] += (shift * weight[:, None]).astype(kpts.dtype)
        for a, b in zip(frames[:-1], frames[1:]):
            if b - a <= bridge:
                visible[a:b + 1, joint] = True
                conf[a:b + 1, joint] = np.maximum(conf[a:b + 1, joint], EDIT_CONF)
        visible[frames, joint] = True
        conf[frames, joint] = np.maximum(conf[frames, joint], EDIT_CONF)
    return kpts, conf, visible


@dataclass
class EditList:
    in_frame: int
    out_frame: int
    cuts: List[Tuple[int, int]] = field(default_factory=list)

    def is_cut(self, frame: int) -> bool:
        return any(a <= frame <= b for a, b in self.cuts)

    def kept(self) -> List[int]:
        return [i for i in range(self.in_frame, self.out_frame + 1) if not self.is_cut(i)]

    def length(self) -> int:
        return len(self.kept())

    def to_json(self) -> Dict:
        return {"in": self.in_frame, "out": self.out_frame, "cuts": [list(c) for c in self.cuts]}

    @staticmethod
    def from_json(data: Dict) -> "EditList":
        return EditList(int(data["in"]), int(data["out"]), [tuple(c) for c in data.get("cuts", [])])


@dataclass
class StudioState:
    draft_dir: Path
    step: int = 1
    max_reached: int = 1
    source: str = "camera"                # camera | file
    raw_fps: float = 30.0
    raw_n_frames: int = 0
    edit: Optional[EditList] = None
    exported_edit: Optional[Dict] = None  # edit list clip.mp4 was made from
    fps: float = 30.0
    n_frames: int = 0
    frame_size: Tuple[int, int] = (0, 0)
    kpts: Optional[np.ndarray] = None     # (T,17,2) tracked, with the user's corrections applied
    conf: Optional[np.ndarray] = None     # (T,17)
    visible: Optional[np.ndarray] = None  # (T,17) JointTracker visibility
    kpts_ai: Optional[np.ndarray] = None  # the same three as the AI tracked them
    conf_ai: Optional[np.ndarray] = None
    visible_ai: Optional[np.ndarray] = None
    kpt_edits: KptEdits = field(default_factory=dict)
    timestamps: Optional[np.ndarray] = None
    F: Optional[np.ndarray] = None        # (T, N_FEATURES)
    driver: Optional[str] = None
    marks: List[RepMark] = field(default_factory=list)
    excluded: Set[str] = field(default_factory=set)     # joint groups (JOINT_GROUPS keys)
    quality: Optional[Dict] = None
    peak_threshold: Optional[float] = None   # strictness slider override
    name: str = ""
    short_label: str = ""
    short_label_edited: bool = False
    camera_view: str = "side"
    cues: Dict[str, str] = field(default_factory=dict)
    editing_id: Optional[str] = None         # set when re-marking a saved exercise
    created_at: Optional[str] = None
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    undo_stack: List = field(default_factory=list)
    redo_stack: List = field(default_factory=list)

    # ------------------------------------------------------------ files
    @property
    def raw_path(self) -> Path:
        return self.draft_dir / "raw.mp4"

    @property
    def raw_timestamps_path(self) -> Path:
        return self.draft_dir / "raw_timestamps.npy"

    @property
    def clip_path(self) -> Path:
        return self.draft_dir / "clip.mp4"

    @property
    def clip_timestamps_path(self) -> Path:
        return self.draft_dir / "timestamps.npy"

    @property
    def keypoints_path(self) -> Path:
        return self.draft_dir / "keypoints.npz"

    @property
    def has_raw(self) -> bool:
        return self.raw_path.exists() and self.raw_n_frames > 0

    @property
    def has_clip(self) -> bool:
        return self.clip_path.exists() and self.n_frames > 0

    @property
    def analyzed(self) -> bool:
        return self.F is not None

    def excluded_features(self) -> List[str]:
        return [f for group in self.excluded for f in JOINT_GROUPS.get(group, ())]

    def valid_marks(self) -> List[RepMark]:
        return [m for m in self.marks if m.valid]

    # ------------------------------------------------------------ invalidation
    def clear_analysis(self):
        self.kpts = self.conf = self.visible = self.timestamps = self.F = None
        self.kpts_ai = self.conf_ai = self.visible_ai = None
        self.kpt_edits = {}
        self.driver, self.quality = None, None
        self.marks, self.peak_threshold = [], None
        self.undo_stack.clear()
        self.redo_stack.clear()
        if self.keypoints_path.exists():
            self.keypoints_path.unlink()

    def clear_recording(self):
        self.clear_analysis()
        self.edit, self.exported_edit = None, None
        self.n_frames, self.raw_n_frames = 0, 0
        for path in (self.clip_path, self.clip_timestamps_path):
            if path.exists():
                path.unlink()
        self.max_reached = 1

    def set_analysis(self, kpts, conf, visible, timestamps, edits: Optional[KptEdits] = None):
        """The AI skeleton (+ saved corrections); derives the corrected skeleton and features."""
        self.kpts_ai, self.conf_ai, self.visible_ai = kpts, conf, visible
        self.timestamps = timestamps
        self.kpt_edits = dict(edits or {})
        self.refresh_kpts()

    def refresh_kpts(self):
        """Re-applies kpt_edits to the AI skeleton, recomputes the features and saves keypoints.npz."""
        self.kpts, self.conf, self.visible = apply_kpt_edits(self.kpts_ai, self.conf_ai, self.visible_ai,
                                                             self.kpt_edits, self.fps)
        self.F = feature_sequence(self.kpts, self.conf, visible_seq=self.visible)
        edits = np.array([[f, j, x, y] for (f, j), (x, y) in sorted(self.kpt_edits.items())],
                         dtype=np.float64).reshape(-1, 4)
        # "kpts"/"conf"/"visible" are the corrected skeleton every reader uses; "*_ai" + "edits"
        # let the Studio restore the corrections when the exercise is edited again.
        np.savez_compressed(self.keypoints_path, kpts=self.kpts.astype(np.float32),
                            conf=self.conf.astype(np.float32), visible=self.visible,
                            timestamps=np.asarray(self.timestamps, dtype=np.float64),
                            kpts_ai=self.kpts_ai.astype(np.float32), conf_ai=self.conf_ai.astype(np.float32),
                            visible_ai=self.visible_ai, edits=edits)

    def load_keypoints(self) -> bool:
        """Loads keypoints.npz (with or without saved corrections). False if there is none."""
        if not self.keypoints_path.exists():
            return False
        arrays = np.load(self.keypoints_path)
        if "kpts_ai" in arrays:
            kpts, conf, visible = arrays["kpts_ai"], arrays["conf_ai"], arrays["visible_ai"]
            edits = {(int(f), int(j)): (float(x), float(y)) for f, j, x, y in arrays["edits"]}
        else:
            kpts, conf = arrays["kpts"], arrays["conf"]
            visible = arrays["visible"] if "visible" in arrays else conf >= 0.3
            edits = {}
        self.set_analysis(kpts, conf, visible, arrays["timestamps"], edits)
        return True

    def set_kpt_edit(self, frame: int, joint: int, xy: Tuple[float, float]):
        self.kpt_edits[(int(frame), int(joint))] = (float(xy[0]), float(xy[1]))
        self.refresh_kpts()

    def remove_kpt_edits(self, joint: int, frame: Optional[int] = None):
        """Drops the correction of `joint` at `frame`, or all of its corrections."""
        self.kpt_edits = {key: xy for key, xy in self.kpt_edits.items()
                          if not (key[1] == joint and (frame is None or key[0] == frame))}
        self.refresh_kpts()

    # ------------------------------------------------------------ undo
    def _snapshot(self):
        return copy.deepcopy(self.edit), copy.deepcopy(self.marks), set(self.excluded), dict(self.kpt_edits)

    def _restore(self, snapshot):
        self.edit, self.marks, self.excluded, edits = snapshot
        if edits != self.kpt_edits:
            self.kpt_edits = edits
            if self.kpts_ai is not None:
                self.refresh_kpts()

    def push_undo(self):
        self.undo_stack.append(self._snapshot())
        del self.undo_stack[:-UNDO_LEVELS]
        self.redo_stack.clear()

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(self._snapshot())
        self._restore(self.undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(self._snapshot())
        self._restore(self.redo_stack.pop())
        return True

    # ------------------------------------------------------------ drafts
    def to_draft_json(self) -> Dict:
        return {
            "step": self.step, "max_reached": self.max_reached, "source": self.source,
            "raw_fps": self.raw_fps, "raw_n_frames": self.raw_n_frames,
            "edit": self.edit.to_json() if self.edit else None,
            "exported_edit": self.exported_edit,
            "fps": self.fps, "n_frames": self.n_frames, "frame_size": list(self.frame_size),
            "driver": self.driver, "marks": [m.__dict__ for m in self.marks],
            "excluded": sorted(self.excluded), "quality": self.quality,
            "peak_threshold": self.peak_threshold, "name": self.name, "short_label": self.short_label,
            "short_label_edited": self.short_label_edited, "camera_view": self.camera_view,
            "cues": self.cues, "editing_id": self.editing_id, "created_at": self.created_at,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }

    def save_draft(self):
        self.draft_dir.mkdir(parents=True, exist_ok=True)
        path = self.draft_dir / "draft.json"
        tmp = path.with_name("draft.json.tmp")
        tmp.write_text(json.dumps(self.to_draft_json(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def load_draft(draft_dir: Path) -> "StudioState":
        data = json.loads((draft_dir / "draft.json").read_text(encoding="utf-8"))
        state = StudioState(draft_dir=draft_dir)
        for key in ("step", "max_reached", "source", "raw_fps", "raw_n_frames", "exported_edit", "fps",
                    "n_frames", "driver", "quality", "peak_threshold", "name", "short_label",
                    "short_label_edited", "camera_view", "cues", "editing_id", "created_at", "updated_at"):
            if key in data:
                setattr(state, key, data[key])
        state.frame_size = tuple(data.get("frame_size") or (0, 0))
        state.edit = EditList.from_json(data["edit"]) if data.get("edit") else None
        state.marks = [RepMark(**m) for m in data.get("marks", [])]
        state.excluded = set(data.get("excluded", []))
        state.load_keypoints()
        return state

    @staticmethod
    def draft_time(draft_dir: Path) -> str:
        try:
            data = json.loads((draft_dir / "draft.json").read_text(encoding="utf-8"))
            return datetime.fromisoformat(data["updated_at"]).strftime("%H:%M")
        except (OSError, ValueError, KeyError):
            return "?"
