import os
import sys
import subprocess
import math


def ensure_requirements_installed():
    requirements_path = os.path.join(os.path.dirname(__file__), "requirements.txt")
    if not os.path.exists(requirements_path):
        print("[WARN] requirements.txt not found. Skipping auto-install.")
        return

    try:
        import ultralytics  # noqa: F401
        import cv2          # noqa: F401
        import numpy        # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        print("[INFO] Missing dependencies. Installing from requirements.txt ...")
        subprocess.check_call([
            sys.executable,
            "-m",
            "pip",
            "install",
            "-r",
            requirements_path
        ])


ensure_requirements_installed()

import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog
from typing import Any, Dict, List, Optional, Tuple, Union
import time

from config.squat_rules import SQUAT_RULES
from config.pushup_rules import PUSHUP_RULES
from core.pose_estimator import PoseEstimator
from core.smoother import ExponentialSmoother
from core.rep_counter import RepCounter
from core.squat_analyzer import SquatAnalyzer
from core.pushup_analyzer import PushupAnalyzer
from core.feedback import build_live_feedback, build_feedback_from_summary
from ui.overlay import draw_text_block, draw_pose_points, draw_pose_skeleton
from utils.logger import CSVRepLogger


AnalyzerType = Union[SquatAnalyzer, PushupAnalyzer]


def extract_primary_person_keypoints(result):
    if result.keypoints is None:
        return None, None

    xy = result.keypoints.xy
    conf = result.keypoints.conf

    if xy is None or len(xy) == 0:
        return None, None

    selected_idx = 0
    boxes = getattr(result, "boxes", None)

    if boxes is not None and getattr(boxes, "conf", None) is not None and len(boxes.conf) == len(xy):
        box_conf = boxes.conf.detach().cpu().numpy()
        selected_idx = int(np.argmax(box_conf))
    elif conf is not None and len(conf) == len(xy):
        mean_conf = conf.detach().cpu().numpy().mean(axis=1)
        selected_idx = int(np.argmax(mean_conf))

    kpts_xy = xy[selected_idx].cpu().numpy()
    if conf is not None:
        kpts_conf = conf[selected_idx].cpu().numpy()
    else:
        kpts_conf = np.ones((kpts_xy.shape[0],), dtype=np.float32)

    return kpts_xy, kpts_conf

def infer_keypoints_fast(estimator, frame, infer_max_width=960) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    h, w = frame.shape[:2]
    if w <= 0 or h <= 0:
        return None, None

    if w > infer_max_width:
        scale = infer_max_width / float(w)
        infer_w = int(w * scale)
        infer_h = int(h * scale)
        frame_small = cv2.resize(frame, (infer_w, infer_h), interpolation=cv2.INTER_LINEAR)
    else:
        scale = 1.0
        frame_small = frame

    result = estimator.infer(frame_small)
    kpts_xy, kpts_conf = extract_primary_person_keypoints(result)

    if kpts_xy is None:
        return None, None

    if scale != 1.0:
        kpts_xy = kpts_xy / scale

    return kpts_xy, kpts_conf




def resize_to_fit(image, max_width=1280, max_height=900):
    h, w = image.shape[:2]
    if w == 0 or h == 0:
        return image

    scale = min(1.0, max_width / float(w), max_height / float(h))
    if scale == 1.0:
        return image

    new_w = max(1, int(w * scale))
    new_h = max(1, int(h * scale))

    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

def build_mode(exercise: str) -> Tuple[AnalyzerType, RepCounter, CSVRepLogger, Dict[str, float]]:
    if exercise == "pushup":
        rules = PUSHUP_RULES
        analyzer = PushupAnalyzer()
        logger = CSVRepLogger("data/logs/pushup_reps.csv")
        rep_counter = RepCounter(
            top_threshold=rules["top_elbow_angle"],
            bottom_threshold=rules["bottom_elbow_angle"],
        )
    else:
        rules = SQUAT_RULES
        analyzer = SquatAnalyzer()
        logger = CSVRepLogger("data/logs/squat_reps.csv")
        rep_counter = RepCounter(
            top_threshold=rules["standing_knee_angle"],
            bottom_threshold=rules["bottom_knee_angle"],
        )

    return analyzer, rep_counter, logger, rules


def resolve_frame_timestamp(cap, source_mode, frame_index, source_fps):
    if source_mode == "video":
        position_msec = cap.get(cv2.CAP_PROP_POS_MSEC)
        if position_msec is not None and position_msec > 0:
            return position_msec / 1000.0
        return max(0.0, (frame_index - 1) / float(source_fps))

    return time.perf_counter()


def compute_video_analysis_interval(avg_infer_ms, source_fps):
    frame_budget_ms = 1000.0 / max(source_fps, 1.0)
    required_frames = int(math.ceil(max(avg_infer_ms, 1.0) / frame_budget_ms))
    return max(1, min(6, required_frames))


def compute_video_wait_ms(playback_started_at, frame_index, source_fps):
    target_elapsed_sec = frame_index / float(source_fps)
    current_elapsed_sec = time.perf_counter() - playback_started_at
    remaining_ms = int(round((target_elapsed_sec - current_elapsed_sec) * 1000.0))
    return max(1, remaining_ms)


def decode_key_chars(key_code: int) -> set[str]:
    chars: set[str] = set()
    for candidate in (key_code, key_code & 0xFF):
        if 0 <= candidate <= 0x10FFFF:
            try:
                chars.add(chr(candidate).lower())
            except ValueError:
                continue
    return chars


def read_window_action(window_name: str, wait_ms: int) -> Optional[str]:
    key_code = cv2.waitKeyEx(wait_ms)

    try:
        if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
            return "quit"
    except cv2.error:
        return "quit"

    if key_code < 0:
        return None

    if key_code == 27:
        return "quit"

    pressed_chars = decode_key_chars(key_code)

    if "1" in pressed_chars:
        return "squat"

    if "2" in pressed_chars:
        return "pushup"

    if pressed_chars.intersection({"q", "я", "й", ",", "<"}):
        return "quit"

    return None


def build_overlay_lines(
    source_mode: str,
    exercise: str,
    rep_counter: RepCounter,
    current_feedback: str,
    last_rep_label: Union[str, int],
    last_rep_score: Union[str, int],
    frame_features: Optional[Dict[str, Any]] = None,
) -> List[str]:
    lines: List[str] = [
        f"Source: {source_mode}",
        f"Exercise: {exercise}",
        f"Reps: {rep_counter.reps}",
        f"State: {rep_counter.state}",
    ]

    if frame_features is None:
        lines.append("No person detected")
    else:
        rep_angle = frame_features.get("rep_angle")
        secondary_angle = frame_features.get("secondary_angle")

        lines.append(
            f"Primary angle: {rep_angle:.1f}" if rep_angle is not None else "Primary angle: N/A"
        )
        lines.append(
            f"Secondary metric: {secondary_angle:.1f}" if secondary_angle is not None else "Secondary metric: N/A"
        )

        if rep_counter.current_rep is not None:
            mem = rep_counter.current_rep
            min_rep = mem.get("min_rep_angle")
            max_secondary = mem.get("max_secondary_angle")
            lines.append(
                f"Rep memory min angle: {min_rep:.1f}" if min_rep is not None else "Rep memory min angle: N/A"
            )
            lines.append(
                f"Rep memory max metric: {max_secondary:.1f}" if max_secondary is not None else "Rep memory max metric: N/A"
            )

    lines.extend([
        f"Last rep label: {last_rep_label}",
        f"Last rep score: {last_rep_score}",
        f"Feedback: {current_feedback}",
        "Keys: 1=squat, 2=pushup, q/esc=quit",
    ])

    return lines


def choose_input_source():
    """
    Returns:
        ("live", 0) or ("video", "path/to/file.mp4") or (None, None)
    """
    selection: Dict[str, Optional[Union[str, int]]] = {"mode": None, "path": None}

    root = tk.Tk()
    root.title("Fitness Coach - Input Selection")
    root.geometry("420x320")
    root.resizable(False, False)

    title_label = tk.Label(
        root,
        text="Избери входен източник",
        font=("Segoe UI", 16, "bold")
    )
    title_label.pack(pady=(25, 10))

    subtitle_label = tk.Label(
        root,
        text="Live камера или качване на видео файл",
        font=("Segoe UI", 11)
    )
    subtitle_label.pack(pady=(0, 20))

    def on_live():
        selection["mode"] = "live"
        selection["path"] = 0
        root.destroy()

    def on_upload():
        file_path = filedialog.askopenfilename(
            title="Избери видео файл",
            filetypes=[
                ("Video files", "*.mp4 *.avi *.mov *.mkv *.wmv *.webm"),
                ("All files", "*.*"),
            ]
        )

        if not file_path:
            return

        selection["mode"] = "video"
        selection["path"] = file_path
        root.destroy()

    def on_close():
        root.destroy()

    btn_live = tk.Button(
        root,
        text="Live Video Stream",
        font=("Segoe UI", 12, "bold"),
        width=22,
        height=2,
        command=on_live
    )
    btn_live.pack(pady=8)

    btn_upload = tk.Button(
        root,
        text="Upload Video",
        font=("Segoe UI", 12, "bold"),
        width=22,
        height=2,
        command=on_upload
    )
    btn_upload.pack(pady=8)

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()

    return selection["mode"], selection["path"]


def run_analysis(source_mode, source_value):
    os.makedirs("data/logs", exist_ok=True)

    cap = cv2.VideoCapture(source_value)

    if source_mode == "video":
        try:
            cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
        except Exception:
            pass

    if not cap.isOpened():
        print("[ERROR] Could not open selected source.")
        return
    
    source_fps = cap.get(cv2.CAP_PROP_FPS)
    if source_fps is None or source_fps <= 1 or source_fps > 240:
        source_fps = 30.0

    if source_mode == "live":
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    window_name = "YOLO Pose Fitness Coach"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

    estimator = PoseEstimator("yolo11n-pose.pt")
    frame_index = 0

    exercise = "squat"
    analyzer, rep_counter, logger, active_rules = build_mode(exercise)
    smoother = ExponentialSmoother(alpha=active_rules.get("smoothing_alpha", 0.4))

    current_feedback = "Готов"
    last_rep_label = "-"
    last_rep_score = "-"
    cached_pose_xy: Optional[np.ndarray] = None
    cached_pose_conf: Optional[np.ndarray] = None
    cached_lines: List[str] = build_overlay_lines(
        source_mode,
        exercise,
        rep_counter,
        current_feedback,
        last_rep_label,
        last_rep_score,
        frame_features=None,
    )
    missed_pose_analyses = 0
    playback_started_at = time.perf_counter()
    avg_infer_ms: Optional[float] = None
    analysis_interval_frames = 1
    pose_hold_analyses = 3

    def reset_runtime(next_exercise, feedback_text=None):
        nonlocal exercise
        nonlocal analyzer
        nonlocal rep_counter
        nonlocal logger
        nonlocal active_rules
        nonlocal smoother
        nonlocal current_feedback
        nonlocal last_rep_label
        nonlocal last_rep_score
        nonlocal cached_pose_xy
        nonlocal cached_pose_conf
        nonlocal cached_lines
        nonlocal missed_pose_analyses
        nonlocal analysis_interval_frames

        exercise = next_exercise
        analyzer, rep_counter, logger, active_rules = build_mode(exercise)
        smoother = ExponentialSmoother(alpha=active_rules.get("smoothing_alpha", 0.4))
        current_feedback = feedback_text or "Готов"
        last_rep_label = "-"
        last_rep_score = "-"
        cached_pose_xy = None
        cached_pose_conf = None
        missed_pose_analyses = 0
        analysis_interval_frames = 1
        cached_lines = build_overlay_lines(
            source_mode,
            exercise,
            rep_counter,
            current_feedback,
            last_rep_label,
            last_rep_score,
            frame_features=None,
        )

    reset_runtime(exercise)

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                if source_mode == "video":
                    print("[INFO] Video playback finished.")
                else:
                    print("[WARN] Failed to read frame from source.")
                break

            display = frame.copy()

            frame_index += 1

            frame_timestamp = resolve_frame_timestamp(cap, source_mode, frame_index, source_fps)
            should_analyze = (
                source_mode == "live"
                or cached_pose_xy is None
                or analysis_interval_frames <= 1
                or frame_index % analysis_interval_frames == 0
            )

            if should_analyze:
                try:
                    infer_started_at = time.perf_counter()
                    kpts_xy, kpts_conf = infer_keypoints_fast(estimator, frame, infer_max_width=960)
                    infer_elapsed_ms = (time.perf_counter() - infer_started_at) * 1000.0

                    if source_mode == "video":
                        if avg_infer_ms is None:
                            avg_infer_ms = infer_elapsed_ms
                        else:
                            avg_infer_ms = (0.8 * avg_infer_ms) + (0.2 * infer_elapsed_ms)

                        analysis_interval_frames = compute_video_analysis_interval(avg_infer_ms, source_fps)
                except KeyboardInterrupt:
                    print("\n[INFO] Program interrupted by user. Exiting cleanly...")
                    break
                except Exception as e:
                    print(f"[ERROR] Inference failed: {e}")
                    kpts_xy, kpts_conf = None, None

                if kpts_xy is not None:
                    assert kpts_conf is not None
                    missed_pose_analyses = 0
                    smoothed_xy = smoother.update(kpts_xy)
                    frame_features = analyzer.extract_frame_features(smoothed_xy, kpts_conf)

                    counter_result = rep_counter.update(frame_features, timestamp_sec=frame_timestamp)

                    if counter_result["rep_completed"]:
                        rep_summary = analyzer.score_rep(
                            rep_index=rep_counter.reps,
                            rep_memory=counter_result["rep_memory"]
                        )
                        logger.log_rep(rep_summary)

                        current_feedback = build_feedback_from_summary(rep_summary, exercise)
                        last_rep_label = rep_summary["label"]
                        last_rep_score = rep_summary["score"]
                    else:
                        current_feedback = build_live_feedback(frame_features, rep_counter.state, exercise)

                    cached_pose_xy = smoothed_xy.copy()
                    cached_pose_conf = kpts_conf.copy()
                    cached_lines = build_overlay_lines(
                        source_mode,
                        exercise,
                        rep_counter,
                        current_feedback,
                        last_rep_label,
                        last_rep_score,
                        frame_features=frame_features,
                    )
                else:
                    missed_pose_analyses += 1
                    if missed_pose_analyses >= pose_hold_analyses:
                        smoother.reset()
                        cached_pose_xy = None
                        cached_pose_conf = None
                        current_feedback = build_live_feedback(
                            {"low_confidence": True},
                            rep_counter.state,
                            exercise,
                        )
                        cached_lines = build_overlay_lines(
                            source_mode,
                            exercise,
                            rep_counter,
                            current_feedback,
                            last_rep_label,
                            last_rep_score,
                            frame_features=None,
                        )

            if cached_pose_xy is not None and cached_pose_conf is not None:
                draw_pose_skeleton(display, cached_pose_xy, cached_pose_conf)
                draw_pose_points(display, cached_pose_xy, cached_pose_conf)

            draw_text_block(display, cached_lines)

            display_resized = resize_to_fit(display, max_width=1280, max_height=900)
            cv2.imshow(window_name, display_resized)

            wait_ms = 1
            if source_mode == "video":
                wait_ms = compute_video_wait_ms(playback_started_at, frame_index, source_fps)

            action = read_window_action(window_name, wait_ms)

            if key == ord("1"):
                reset_runtime("squat", feedback_text="Превключено на клек")
            elif key == ord("2"):
                reset_runtime("pushup", feedback_text="Превключено на лицеви опори")
            elif key == 27 or key == ord("q"):
                print("[INFO] Exit requested from keyboard.")
                break

    except KeyboardInterrupt:
        print("\n[INFO] Program interrupted by user. Exiting cleanly...")
    finally:
        cap.release()
        cv2.destroyAllWindows()
        print("[INFO] Source released and windows closed.")


def main():
    while True:
        source_mode, source_value = choose_input_source()

        if source_mode is None:
            print("[INFO] No source selected. Program closed.")
            return

        run_analysis(source_mode, source_value)


if __name__ == "__main__":
    main()
