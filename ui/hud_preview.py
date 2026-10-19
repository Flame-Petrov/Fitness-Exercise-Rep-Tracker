"""
Renders every HUD state to PNG for design review (spec §11).

    python -m ui.hud_preview [sample_frame.jpg]

Output: data/hud_preview/NN_name.png
"""
import os
import sys
import time
from dataclasses import replace

import cv2
import numpy as np

from ui import theme
from ui.hud import HudAnim, HudState, render_hud
from ui.overlay import draw_pose
from ui.strings import record_text

OUT_DIR = os.path.join("data", "hud_preview")

# Keypoints from the mockup, in 1280×720 reference coordinates
SQUAT_POSE = {0: (640, 214), 5: (588, 270), 6: (692, 270), 7: (566, 340), 8: (714, 340), 9: (612, 356),
              10: (668, 356), 11: (602, 420), 12: (678, 420), 13: (548, 498), 14: (732, 498),
              15: (574, 618), 16: (706, 618)}
STAND_POSE = {0: (640, 150), 5: (592, 210), 6: (688, 210), 7: (574, 298), 8: (706, 298), 9: (566, 378),
              10: (714, 378), 11: (608, 386), 12: (672, 386), 13: (602, 500), 14: (678, 500),
              15: (598, 616), 16: (682, 616)}
PUSH_POSE = {0: (452, 402), 5: (512, 432), 6: (522, 428), 7: (534, 500), 8: (546, 496), 9: (512, 566),
             10: (524, 566), 11: (768, 494), 12: (776, 490), 13: (908, 520), 14: (916, 516),
             15: (1040, 556), 16: (1048, 552)}

SQUAT_TOP, SQUAT_TARGET = 155.0, 105.0
PUSHUP_TOP, PUSHUP_TARGET = 150.0, 95.0


def angle_for_progress(top: float, target: float, p: float) -> float:
    return top - p * (top - target)


def gradient_frame(width: int, height: int) -> np.ndarray:
    """A dark room-like placeholder when no sample frame is given."""
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.sqrt(((xs - 0.55 * width) / (0.6 * width)) ** 2 + ((ys - 0.45 * height) / (0.7 * height)) ** 2)
    value = np.clip(70 - 45 * dist, 18, 70)
    frame = np.dstack([value, value * 0.96, value * 0.9]).astype(np.uint8)
    floor = int(height * 0.64)
    frame[floor:] = (frame[floor:] * np.array([0.62, 0.72, 0.8])).astype(np.uint8)
    return frame


def pose_arrays(pose, width, height):
    xy = np.zeros((17, 2), dtype=np.float32)
    conf = np.zeros((17,), dtype=np.float32)
    for index, (x, y) in pose.items():
        xy[index] = (x * width / 1280.0, y * height / 720.0)
        conf[index] = 0.9
    return xy, conf


def fit_display(frame: np.ndarray, max_w=1280, max_h=900) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = min(1.0, max_w / w, max_h / h)
    if scale == 1.0:
        return frame.copy()
    return cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


BASE = HudState(
    exercise="squat", menu_open=False, hovered=None, source_mode="live",
    video_pos_sec=None, video_len_sec=None, reps=0, phase="top", person_visible=True,
    feedback_text="Готов", feedback_severity="success", rep_angle=171.0, rep_min_angle=None,
    top_threshold=SQUAT_TOP, target_angle=SQUAT_TARGET, frame_errors=(), hints_mode="auto",
    level=6, rank="athlete", level_progress=0.62, level_xp=310.0, level_span=500.0,
)

DESCENDING = replace(
    BASE, reps=7, phase="bottom", feedback_text="Слез по-дълбоко", feedback_severity="warning",
    rep_angle=angle_for_progress(SQUAT_TOP, SQUAT_TARGET, 0.8),
    rep_min_angle=angle_for_progress(SQUAT_TOP, SQUAT_TARGET, 0.85),
)


CUSTOM_MENU = (
    ("squat", "Клек", "1", "builtin"),
    ("pushup", "Лицеви опори", "2", "builtin"),
    ("custom:napad-3f9a", "Напад", "3", "custom"),
    ("custom:kofichka-91c2", "Бицепсово сгъване", "4", "custom"),
)


def scenarios(now: float):
    """(name, state, pose, anim tweaks, frame size)"""
    def anim(**kw):
        a = HudAnim(session_started_at=now - 60.0)
        for key, value in kw.items():
            setattr(a, key, value)
        return a

    return [
        ("01_live_idle", BASE, STAND_POSE,
         anim(session_started_at=now, gauge_opacity=0.6), (1280, 720)),
        ("02_live_descending", DESCENDING, SQUAT_POSE, anim(), (1280, 720)),
        ("03_rep_completed",
         replace(BASE, reps=8, feedback_text="Добро повторение", rep_angle=168.0),
         STAND_POSE,
         anim(rep_completed_at=now - theme.DUR_PULSE / 2, last_rep_label="correct", last_rep_score=100,
              last_rep_xp=15.0, record_text=record_text("most_reps", 8, "squat"),
              record_started_at=now - 1.0),
         (1280, 720)),
        ("04_form_error",
         replace(BASE, exercise="pushup", reps=4, phase="descending", feedback_text="Стегни тялото",
                 feedback_severity="danger", rep_angle=102.0, rep_min_angle=100.0,
                 top_threshold=PUSHUP_TOP, target_angle=PUSHUP_TARGET, frame_errors=("body_line_break",)),
         PUSH_POSE, anim(), (1280, 720)),
        ("05_menu_open", replace(BASE, menu_open=True, hovered="menu:pushup"), STAND_POSE,
         anim(menu_was_open=True, menu_opened_at=now - 1.0, gauge_opacity=0.6), (1280, 720)),
        ("06_no_person", replace(BASE, reps=8, person_visible=False, rep_angle=None), None,
         anim(person_ever_seen=True, person_lost_at=now - 2.0), (1280, 720)),
        ("07_video_mode",
         replace(DESCENDING, source_mode="video", video_pos_sec=42.0, video_len_sec=130.0),
         SQUAT_POSE, anim(), (1280, 720)),
        ("08_small_window", DESCENDING, SQUAT_POSE, anim(), (960, 540)),
        ("10_custom_menu",
         replace(BASE, exercise="custom:napad-3f9a", exercise_label="НАПАД", menu_open=True,
                 hovered="menu:custom:kofichka-91c2", progress_mode=True, progress=0.42, best_progress=0.55,
                 peak_threshold=0.78, rep_angle=None, phase="descending", reps=3,
                 feedback_text="Продължи", feedback_severity="info",
                 menu_items=CUSTOM_MENU),
         SQUAT_POSE, anim(menu_was_open=True, menu_opened_at=now - 1.0), (1280, 720)),
        ("11_xp_flying", replace(BASE, reps=8, feedback_text="Добро повторение", rep_angle=168.0), STAND_POSE,
         anim(rep_completed_at=now - 0.55, xp_fly_at=now - 0.55, xp_from=(6, 0.59), last_rep_label="correct",
              last_rep_score=100, last_rep_xp=15.0), (1280, 720)),
        ("12_xp_landed", replace(BASE, reps=8, feedback_text="Добро повторение", rep_angle=168.0), STAND_POSE,
         anim(rep_completed_at=now - 1.0, xp_fly_at=now - 1.0, xp_from=(6, 0.59), last_rep_label="correct",
              last_rep_score=100, last_rep_xp=15.0), (1280, 720)),
        ("09_portrait_video", replace(DESCENDING, source_mode="video", video_pos_sec=42.0, video_len_sec=130.0),
         SQUAT_POSE, anim(), (720, 1280)),
    ]


def render_state(sample, state, pose, anim, size, now):
    frame = cv2.resize(sample, size, interpolation=cv2.INTER_AREA) if sample is not None else gradient_frame(*size)
    display = fit_display(frame)
    h, w = display.shape[:2]
    if pose is not None:
        xy, conf = pose_arrays(pose, w, h)
        draw_pose(display, xy, conf, state.exercise, state.frame_errors, state.rep_angle)
    render_hud(display, state, anim, now)
    return display


def main():
    sample = None
    if len(sys.argv) > 1:
        sample = cv2.imread(sys.argv[1])
        if sample is None:
            print(f"[WARN] Could not read {sys.argv[1]}; using a generated frame.")

    os.makedirs(OUT_DIR, exist_ok=True)
    now = time.perf_counter()
    for name, state, pose, anim, size in scenarios(now):
        path = os.path.join(OUT_DIR, f"{name}.png")
        cv2.imwrite(path, render_state(sample, state, pose, anim, size, now))
        print(f"[INFO] {path}")

    # Steady-state HUD cost at 1280×720 (bitmaps cached, as in the live loop)
    base = gradient_frame(1280, 720)
    timing_anim = HudAnim(session_started_at=now - 60.0)
    samples = []
    for i in range(120):
        display = base.copy()
        state = replace(DESCENDING, rep_angle=DESCENDING.rep_angle + (i % 7) * 0.5)
        started = time.perf_counter()
        render_hud(display, state, timing_anim, time.perf_counter())
        samples.append((time.perf_counter() - started) * 1000.0)
    steady = samples[20:]
    print(f"[INFO] HUD render: {np.mean(steady):.2f} ms average, {np.max(steady):.2f} ms max (budget 4 ms)")


if __name__ == "__main__":
    main()
