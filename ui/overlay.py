"""Pose skeleton drawing (spec §7.9). Draw on the display-resolution frame."""
from typing import Iterable, Optional

import cv2
import numpy as np

from ui import theme
from ui.hud import angle_tag_bitmap
from ui.primitives import blit_rgba

NOSE = 0
BODY_JOINTS = tuple(range(5, 17))  # face keypoints 1–4 (eyes, ears) are skipped

BODY_BONES = (
    (5, 6),
    (5, 7), (7, 9),
    (6, 8), (8, 10),
    (5, 11), (6, 12),
    (11, 12),
    (11, 13), (13, 15),
    (12, 14), (14, 16),
)

ERROR_BONES = {
    "torso_lean": ((5, 11), (6, 12)),
    "body_line_break": ((5, 11), (6, 12), (11, 13), (12, 14), (13, 15), (14, 16)),
}

MEASURED_JOINTS = {
    "squat": (13, 14),   # knees
    "pushup": (7, 8),    # elbows
}

BONE_OPACITY = 0.7


def draw_pose(
    frame: np.ndarray,
    kpts_xy: np.ndarray,
    confs: np.ndarray,
    exercise: str,
    frame_errors: Iterable[str] = (),
    rep_angle: Optional[float] = None,
    visible: Optional[np.ndarray] = None,
    rep_joint: Optional[int] = None,
):
    """
    visible:   which joints to draw (JointTracker's hysteresis mask); defaults to conf ≥ 0.3
    rep_joint: the joint the rep angle was measured at; it gets the angle tag
    """
    H, W = frame.shape[:2]
    u = theme.unit_scale(W, H)
    if visible is None:
        visible = confs >= 0.3
    points = [(int(round(x)), int(round(y))) for x, y in kpts_xy]

    drawn = [i for i in (NOSE,) + BODY_JOINTS if visible[i]]
    if not drawn:
        return

    error_bones = set()
    for error in frame_errors:
        error_bones.update(ERROR_BONES.get(error, ()))

    # Neutral bones: translucent, blended only inside the person's bounding box
    pad = theme.px(20, u)
    xs = [points[i][0] for i in drawn]
    ys = [points[i][1] for i in drawn]
    x0, y0 = max(0, min(xs) - pad), max(0, min(ys) - pad)
    x1, y1 = min(W, max(xs) + pad), min(H, max(ys) + pad)
    if x1 > x0 and y1 > y0:
        roi = frame[y0:y1, x0:x1]
        overlay = roi.copy()
        for a, b in BODY_BONES:
            if visible[a] and visible[b] and (a, b) not in error_bones:
                cv2.line(overlay, (points[a][0] - x0, points[a][1] - y0), (points[b][0] - x0, points[b][1] - y0),
                         theme.bgr(theme.TEXT), theme.px(3, u), cv2.LINE_AA)
        cv2.addWeighted(overlay, BONE_OPACITY, roi, 1.0 - BONE_OPACITY, 0, dst=roi)

    for a, b in error_bones:
        if visible[a] and visible[b]:
            cv2.line(frame, points[a], points[b], theme.bgr(theme.DANGER), theme.px(4, u), cv2.LINE_AA)

    measured = [i for i in MEASURED_JOINTS.get(exercise, ()) if visible[i]]
    for i in drawn:
        if i in measured:
            cv2.circle(frame, points[i], theme.px(9, u), theme.bgr(theme.ACCENT), theme.px(2.5, u), cv2.LINE_AA)
        radius = theme.px(3 if i == NOSE else 5, u)
        outline_w = 1 if i == NOSE else theme.px(1.5, u)  # a 2 px outline would swallow the small nose dot
        cv2.circle(frame, points[i], radius, theme.bgr(theme.TEXT), -1, cv2.LINE_AA)
        cv2.circle(frame, points[i], radius, theme.bgr(theme.INK), outline_w, cv2.LINE_AA)

    if rep_angle is not None and measured:
        joint = rep_joint if rep_joint in measured else max(measured, key=lambda i: confs[i])
        tag = angle_tag_bitmap(f"{round(rep_angle)}°", u)
        th, tw = tag.shape[:2]
        jx, jy = points[joint]
        tx = jx + theme.px(14, u)
        if tx + tw > W:
            tx = jx - theme.px(14, u) - tw
        blit_rgba(frame, tag, tx, jy - theme.px(12, u) - th / 2)
