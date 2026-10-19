import os
import sys
import subprocess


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
from tkinter import filedialog, messagebox
import tkinter.font as tkfont
from typing import Dict, List, Optional, Tuple, Union
import time
import sqlite3

from core.pose_estimator import PoseEstimator, infer_keypoints_fast
from core.smoother import OneEuroSmoother
from core.joint_tracker import JointTracker
from core.rep_counter import RepCounter
from core.exercises import ExerciseRegistry, is_custom
from core.feedback import (
    CUSTOM_RETURN,
    build_custom_feedback_from_summary,
    build_custom_live_feedback,
    build_feedback_from_summary,
    build_live_feedback,
    feedback_severity,
    register_severity,
)
from services.exercise_store import ExerciseStore
from services.video_io import LatestFrameReader, open_camera
from ui.hud import HitTargets, HudAnim, HudState, menu_keys, next_hints_mode, render_hud
from ui.overlay import draw_pose
from ui.strings import PROGRESS, STRINGS, record_text
from ui.tk_common import (LAUNCHER_COLORS, _apply_dark_title_bar, _ellipsize, _icon_font, _make_streak_chip,
                          _rounded_rect, enable_keyboard_nav, make_canvas_focusable)
from ui.strings_studio import S as S_STUDIO
from ui.library import run_library
from ui.progress_view import run_progress
from ui.studio.app import run_studio
from utils.progress_store import ProgressStore


PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
PROGRESS_DB_PATH = os.path.join(PROJECT_DIR, "data", "progress.db")
CSV_LOG_DIR = os.path.join(PROJECT_DIR, "data", "logs")
EXERCISES_DIR = os.path.join(PROJECT_DIR, "data", "exercises")


# Nose + shoulders, elbows, wrists, hips, knees, ankles: the joints the skeleton draws
FULL_BODY_JOINTS = [0] + list(range(5, 17))
# A rep in progress survives the body being partly out of view for this long
FULL_BODY_GRACE_SEC = 0.5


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


# OpenCV's Win32 window stretches its image to fill the window, ignoring the aspect
# ratio, so each frame is letterboxed into a canvas shaped like the window instead.
MAX_CANVAS_W, MAX_CANVAS_H = 1920, 1080
LETTERBOX_COLOR = (14, 14, 14)


def screen_size() -> Tuple[int, int]:
    try:
        import ctypes
        user32 = ctypes.windll.user32
        return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except Exception:
        return 1280, 900


def window_canvas_size(window_name, fallback: Tuple[int, int]) -> Tuple[int, int]:
    """The window's client size (capped for render cost), or `fallback` while minimized."""
    try:
        _, _, w, h = cv2.getWindowImageRect(window_name)
    except cv2.error:
        return fallback
    if w < 2 or h < 2:
        return fallback
    scale = min(1.0, MAX_CANVAS_W / float(w), MAX_CANVAS_H / float(h))
    return max(1, int(w * scale)), max(1, int(h * scale))


def letterbox(image, canvas_w, canvas_h):
    """Fits `image` centered inside a canvas_w × canvas_h canvas.
    Returns (canvas, scale, (offset_x, offset_y)) to map frame coordinates onto it."""
    h, w = image.shape[:2]
    scale = min(canvas_w / float(w), canvas_h / float(h))
    new_w, new_h = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    offset_x, offset_y = (canvas_w - new_w) // 2, (canvas_h - new_h) // 2
    canvas = np.empty((canvas_h, canvas_w, 3), dtype=np.uint8)
    canvas[:] = LETTERBOX_COLOR
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    canvas[offset_y:offset_y + new_h, offset_x:offset_x + new_w] = cv2.resize(
        image, (new_w, new_h), interpolation=interpolation)
    return canvas, scale, (offset_x, offset_y)


def find_window_handle(title: str):
    try:
        import ctypes
        return ctypes.windll.user32.FindWindowW(None, title) or None
    except Exception:
        return None


def set_window_title(window_name, hwnd, title: str):
    # OpenCV's window is an ANSI window, so cv2.setWindowTitle (and even SetWindowTextW)
    # squeeze the text through the ANSI code page and garble Cyrillic. DefWindowProcW
    # stores the Unicode title directly.
    if hwnd:
        try:
            import ctypes
            from ctypes import wintypes
            WM_SETTEXT = 0x000C
            def_proc = ctypes.windll.user32.DefWindowProcW
            def_proc.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_wchar_p)
            def_proc.restype = ctypes.c_ssize_t
            if def_proc(hwnd, WM_SETTEXT, 0, title):
                return
        except Exception:
            pass
    cv2.setWindowTitle(window_name, title)

# Rule that defines "target depth" for the built-in exercises' depth gauge
DEPTH_TARGET_RULE = {
    "squat": "good_depth_knee_angle_max",
    "pushup": "good_depth_elbow_angle_max",
}


def resolve_frame_timestamp(cap, source_mode, frame_index, source_fps):
    if source_mode == "video":
        position_msec = cap.get(cv2.CAP_PROP_POS_MSEC)
        if position_msec is not None and position_msec > 0:
            return position_msec / 1000.0
        return max(0.0, (frame_index - 1) / float(source_fps))

    return time.perf_counter()


def build_tracker(rules) -> JointTracker:
    return JointTracker(OneEuroSmoother(
        min_cutoff=rules.get("smoothing_min_cutoff", 1.0),
        beta=rules.get("smoothing_beta", 0.05),
    ))


def skip_late_video_frames(cap, playback_started_at, frame_index, source_fps) -> int:
    """
    When analysis falls behind real time, drop the frames we are late for so the
    next frame shown is current. Every shown frame then gets its own fresh pose,
    instead of reusing a stale skeleton on newer frames. Returns frames skipped.
    """
    elapsed_sec = time.perf_counter() - playback_started_at
    due_frame_index = int(elapsed_sec * source_fps)
    skipped = 0

    while frame_index + skipped + 1 < due_frame_index:
        if not cap.grab():
            break
        skipped += 1

    return skipped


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


ARROW_KEY_CODES = {0x260000: "up", 0x280000: "down", 0x250000: "left", 0x270000: "right"}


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
        return "escape"

    # waitKeyEx on Windows: arrows arrive as virtual-key codes in the high word
    if key_code in ARROW_KEY_CODES:
        return ARROW_KEY_CODES[key_code]
    if key_code in (13, 32):
        return "confirm"

    pressed_chars = decode_key_chars(key_code)

    # 1, 2 = built-ins; 3–9 = custom exercises (resolved through the registry)
    for digit in "123456789":
        if digit in pressed_chars:
            return f"hotkey:{digit}"

    if pressed_chars.intersection({"q", "я", "й", ",", "<"}):
        return "quit"

    if pressed_chars.intersection({"h", "х"}):
        return "toggle_hints"

    # R on the Latin, Bulgarian phonetic and Bulgarian BDS layouts
    if pressed_chars.intersection({"r", "р", "и"}):
        return "reset"

    return None


EXERCISE_SWITCH_FEEDBACK = {
    "squat": "Превключено на клек",
    "pushup": "Превключено на лицеви опори",
}
RESET_FEEDBACK = "Броячът е нулиран"
FULL_BODY_FEEDBACK = "Цялото тяло трябва да е в кадъра"
CUSTOM_JOINTS_FEEDBACK = "Застани така, че движението да се вижда в кадъра"

Rect = Tuple[int, int, int, int]


def point_in_rect(x: float, y: float, rect: Optional[Rect]) -> bool:
    if rect is None:
        return False
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom


CAMERA_NOT_FOUND_MESSAGE = (
    "Не е открита камера.\n\n"
    "Възможни причини:\n"
    "• Камерата не е свързана или е изключена\n"
    "• Друго приложение (Zoom, Teams, Skype, браузър) вече използва камерата\n"
    "• Достъпът до камерата е забранен в Windows:\n"
    "   Settings → Privacy & security → Camera →\n"
    "   включи \"Let desktop apps access your camera\"\n"
    "• Липсва или е повреден драйвер (провери в Device Manager)\n\n"
    "Отстрани проблема и опитай отново."
)

CAMERA_LOST_MESSAGE = (
    "Връзката с камерата беше прекъсната.\n\n"
    "Провери дали камерата е свързана и дали друго приложение не я е заело, "
    "след което опитай отново."
)


def show_error_dialog(title: str, message: str):
    print(f"[ERROR] {title}: {message}")
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showerror(title, message, parent=root)
        root.destroy()
    except tk.TclError:
        pass


def _make_source_card(parent, icon, icon_font, title, subtitle, command):
    colors = LAUNCHER_COLORS
    width, height = 440, 92
    canvas = tk.Canvas(
        parent, width=width, height=height,
        bg=colors["bg"], highlightthickness=0, cursor="hand2",
    )

    body = _rounded_rect(canvas, 2, 2, width - 2, height - 2, 18,
                         fill=colors["card"], outline=colors["border"], width=2)
    canvas.create_oval(22, 22, 70, 70, fill=colors["badge"], outline="")
    canvas.create_text(46, 46, text=icon, font=icon_font, fill=colors["accent"])
    canvas.create_text(92, 35, text=title, anchor="w",
                       font=("Segoe UI Semibold", 14), fill=colors["text"])
    canvas.create_text(92, 60, text=subtitle, anchor="w",
                       font=("Segoe UI", 10), fill=colors["muted"])
    arrow = canvas.create_text(width - 32, 44, text="›",
                               font=("Segoe UI", 24), fill=colors["muted"])

    # hover and keyboard focus share one highlight
    lit = {"hover": False, "focus": False}

    def restyle(**change):
        lit.update(change)
        on = lit["hover"] or lit["focus"]
        canvas.itemconfig(body, fill=colors["card_hover"] if on else colors["card"],
                          outline=colors["accent"] if on else colors["border"])
        canvas.itemconfig(arrow, fill=colors["accent"] if on else colors["muted"])

    canvas.bind("<Enter>", lambda e: restyle(hover=True))
    canvas.bind("<Leave>", lambda e: restyle(hover=False))
    canvas.bind("<ButtonRelease-1>", lambda _event: command())
    make_canvas_focusable(canvas, command, lambda on: restyle(focus=on))
    return canvas


STAT_CARD_GAP = 10
STAT_CARD_W, STAT_CARD_H = (440 - STAT_CARD_GAP) // 2, 96


def _stat_card(parent, command=None):
    """Level card background; with `command` the whole card is clickable (hover border = accent)."""
    colors = LAUNCHER_COLORS
    canvas = tk.Canvas(parent, width=STAT_CARD_W, height=STAT_CARD_H, bg=colors["bg"], highlightthickness=0,
                       cursor="hand2" if command else "")
    body = _rounded_rect(canvas, 1, 1, STAT_CARD_W - 1, STAT_CARD_H - 1, 16,
                         fill=colors["card"], outline=colors["border"], width=1)
    if command:
        lit = {"hover": False, "focus": False}

        def restyle(**change):
            lit.update(change)
            on = lit["hover"] or lit["focus"]
            canvas.itemconfig(body, outline=colors["accent"] if on else colors["border"], width=2 if lit["focus"] else 1)

        canvas.bind("<Enter>", lambda e: restyle(hover=True))
        canvas.bind("<Leave>", lambda e: restyle(hover=False))
        canvas.bind("<ButtonRelease-1>", lambda e: command())
        make_canvas_focusable(canvas, command, lambda on: restyle(focus=on))
    return canvas


def _make_level_card(parent, name: str, info: Dict, command=None):
    colors = LAUNCHER_COLORS
    canvas = _stat_card(parent, command)
    x = 16
    name_font = tkfont.Font(family="Segoe UI Semibold", size=10)
    canvas.create_text(x, 20, text=_ellipsize(name_font, name, STAT_CARD_W - 2 * x), anchor="w",
                       font=name_font, fill=colors["muted"])

    level_text = STRINGS["launcher_level"].format(level=info["level"])
    level_font = tkfont.Font(family="Segoe UI Variable Display", size=14, weight="bold")
    canvas.create_text(x, 44, text=level_text, anchor="w", font=level_font, fill=colors["text"])

    rank_text = STRINGS["rank"][info["rank"]]
    rank_font = tkfont.Font(family="Segoe UI Semibold", size=8)
    pill_x0 = x + level_font.measure(level_text) + 8
    pill_x1 = pill_x0 + rank_font.measure(rank_text) + 14
    _rounded_rect(canvas, pill_x0, 35, pill_x1, 54, 9, fill=colors["badge"], outline="")
    canvas.create_text((pill_x0 + pill_x1) / 2, 44, text=rank_text, font=rank_font, fill=colors["accent"])

    bar_x0, bar_x1, bar_y = x, STAT_CARD_W - 16, 64
    _rounded_rect(canvas, bar_x0, bar_y, bar_x1, bar_y + 6, 3, fill=colors["border"], outline="")
    fill_x1 = bar_x0 + (bar_x1 - bar_x0) * max(0.0, min(1.0, info["progress"]))
    if fill_x1 - bar_x0 >= 6:
        _rounded_rect(canvas, bar_x0, bar_y, fill_x1, bar_y + 6, 3, fill=colors["accent"], outline="")

    xp_text = STRINGS["launcher_xp"].format(done=int(info["level_xp"]), total=int(info["level_span"]))
    canvas.create_text(x, 82, text=xp_text, anchor="w", font=("Segoe UI", 8), fill=colors["muted"])
    return canvas


def _make_teach_card(parent, command):
    """Placeholder next to the only trained exercise: "+ Научи ново упражнение"."""
    colors = LAUNCHER_COLORS
    canvas = _stat_card(parent, command)
    canvas.create_text(STAT_CARD_W / 2, STAT_CARD_H / 2, text="+  " + PROGRESS["teach_card"],
                       font=("Segoe UI Semibold", 10), fill=colors["muted"])
    return canvas


def _make_profile_row(parent, profile: Dict, names: Dict[str, str], on_card):
    """The 2 most recently trained exercises; a card click → on_card(key). None when nothing is trained."""
    recent = [(key, info) for key, info in profile["recent"] if key in names]
    if not recent:
        return None
    row = tk.Frame(parent, bg=LAUNCHER_COLORS["bg"])
    cards = [_make_level_card(row, names[key], info, lambda k=key: on_card(k)) for key, info in recent]
    if len(cards) == 1:
        cards.append(_make_teach_card(row, lambda: on_card(None)))
    for i, card in enumerate(cards):
        card.pack(side="left", padx=(0 if i == 0 else STAT_CARD_GAP, 0))
    return row


SECONDARY_BUTTON_W, SECONDARY_BUTTON_H = (440 - 10) // 2, 48


def _make_secondary_button(parent, icon, icon_font, text, command):
    """Half-width launcher button (secondary style): icon + label, Tab-focusable, Enter/Space activate."""
    colors = LAUNCHER_COLORS
    width, height = SECONDARY_BUTTON_W, SECONDARY_BUTTON_H
    canvas = tk.Canvas(parent, width=width, height=height, bg=colors["bg"], highlightthickness=0,
                       cursor="hand2", takefocus=1)
    body = _rounded_rect(canvas, 2, 2, width - 2, height - 2, 12, fill=colors["card"], outline=colors["border"],
                         width=1)
    ring = _rounded_rect(canvas, 1, 1, width - 1, height - 1, 13, fill="", outline="", width=2)
    label_font = tkfont.Font(family="Segoe UI Semibold", size=11)
    icon_w = tkfont.Font(font=icon_font).measure(icon)
    x = (width - icon_w - 8 - label_font.measure(text)) / 2
    canvas.create_text(x, height / 2, text=icon, anchor="w", font=icon_font, fill=colors["accent"])
    canvas.create_text(x + icon_w + 8, height / 2, text=text, anchor="w", font=label_font, fill=colors["text"])

    def set_hover(on):
        canvas.itemconfig(body, fill=colors["card_hover"] if on else colors["card"],
                          outline=colors["accent"] if on else colors["border"])

    canvas.bind("<Enter>", lambda e: set_hover(True))
    canvas.bind("<Leave>", lambda e: set_hover(False))
    canvas.bind("<FocusIn>", lambda e: canvas.itemconfig(ring, outline=colors["accent"]))
    canvas.bind("<FocusOut>", lambda e: canvas.itemconfig(ring, outline=""))
    canvas.bind("<ButtonRelease-1>", lambda e: command())
    canvas.bind("<Return>", lambda e: command())
    canvas.bind("<space>", lambda e: command())
    return canvas


def choose_input_source(profile: Optional[Dict] = None, custom_count: int = 0,
                        names: Optional[Dict[str, str]] = None):
    """
    names: exercise key → display name (the registry), for the level cards.
    Returns:
        ("live", 0), ("video", "path/to/file.mp4"), ("studio", None), ("library", None),
        ("progress", key or None) or (None, None)
    """
    selection: Dict[str, Optional[Union[str, int]]] = {"mode": None, "path": None}
    colors = LAUNCHER_COLORS

    root = tk.Tk()
    root.withdraw()
    root.title("Fitness Coach")
    root.configure(bg=colors["bg"])
    root.resizable(False, False)

    icon_family, has_fluent = _icon_font(root)
    if has_fluent:
        icon_font = (icon_family, 18)
        small_icon_font = (icon_family, 16)
        teach_icon = "\uE710"
        camera_icon, upload_icon = "\uE722", "\uE898"
        chart_icon, library_icon = "\uE9D2", "\uE8F1"
    else:
        icon_font = ("Segoe UI Emoji", 16)
        small_icon_font = ("Segoe UI Emoji", 14)
        camera_icon, upload_icon = "📷", "📂"
        teach_icon = "＋"
        chart_icon, library_icon = "📊", "🗂"

    def on_live():
        selection["mode"] = "live"
        selection["path"] = 0
        root.destroy()

    def on_upload():
        file_path = filedialog.askopenfilename(
            parent=root,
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

    def on_choice(mode, value=None):
        selection["mode"] = mode
        selection["path"] = value
        root.destroy()

    def on_level_card(key):
        # the placeholder card next to a single trained exercise opens the Studio
        on_choice("progress", key) if key else on_choice("studio")

    def on_key(event):
        if event.char and event.char.lower() in ("p", "п") and not isinstance(event.widget, tk.Entry):
            on_choice("progress")

    def on_close(_event=None):
        root.destroy()

    content = tk.Frame(root, bg=colors["bg"], padx=40, pady=28)
    content.pack(fill="both", expand=True)

    header = tk.Frame(content, bg=colors["bg"])
    header.pack(fill="x")
    tk.Label(
        header, text="FITNESS COACH", bg=colors["bg"], fg=colors["accent"],
        font=("Segoe UI Semibold", 10),
    ).pack(side="left", anchor="n")
    if profile is not None:
        _make_streak_chip(header, profile["streak"]).pack(side="right")
    tk.Label(
        content, text="Избери входен източник", bg=colors["bg"], fg=colors["text"],
        font=("Segoe UI Variable Display", 22, "bold"),
    ).pack(anchor="w", pady=(2, 4))
    tk.Label(
        content, text="Live камера или качване на видео файл", bg=colors["bg"], fg=colors["muted"],
        font=("Segoe UI", 11),
    ).pack(anchor="w", pady=(0, 16))

    if profile is not None:
        profile_row = _make_profile_row(content, profile, names or {}, on_level_card)
        if profile_row is not None:
            profile_row.pack(anchor="w", pady=(0, 16))

    live_card = _make_source_card(
        content, camera_icon, icon_font,
        "Live Video Stream", "Анализ в реално време от камерата", on_live,
    )
    live_card.pack(pady=(0, 10))
    _make_source_card(
        content, upload_icon, icon_font,
        "Upload Video", "Избери видео файл от компютъра", on_upload,
    ).pack(pady=(0, 10))
    _make_source_card(
        content, teach_icon, icon_font,
        S_STUDIO["launcher.teach"], S_STUDIO["launcher.teach_sub"], lambda: on_choice("studio"),
    ).pack()

    buttons = tk.Frame(content, bg=colors["bg"])
    buttons.pack(fill="x", pady=(14, 0))
    _make_secondary_button(buttons, chart_icon, small_icon_font, PROGRESS["button"],
                           lambda: on_choice("progress")).pack(side="left")
    _make_secondary_button(buttons, library_icon, small_icon_font,
                           PROGRESS["library_button"].format(n=custom_count),
                           lambda: on_choice("library")).pack(side="right")

    footer = tk.Frame(content, bg=colors["bg"])
    footer.pack(fill="x", pady=(12, 0))
    tk.Label(
        footer, text=PROGRESS["footer_hint"], bg=colors["bg"], fg=colors["muted"],
        font=("Segoe UI", 9),
    ).pack(side="right")

    root.bind("<Escape>", on_close)
    root.bind("<Key>", on_key)
    enable_keyboard_nav(root)
    root.protocol("WM_DELETE_WINDOW", on_close)

    root.update_idletasks()
    width, height = root.winfo_reqwidth(), root.winfo_reqheight()
    x = (root.winfo_screenwidth() - width) // 2
    y = (root.winfo_screenheight() - height) // 3
    root.geometry(f"{width}x{height}+{x}+{y}")
    _apply_dark_title_bar(root)
    root.deiconify()
    root.focus_force()
    live_card.focus_set()   # Enter starts the camera; arrows move between the cards
    root.mainloop()

    return selection["mode"], selection["path"]


def run_analysis(source_mode, source_value, store: ProgressStore, registry: ExerciseRegistry,
                 initial_exercise: str = "squat"):
    os.makedirs(CSV_LOG_DIR, exist_ok=True)

    if source_mode == "live":
        cap = open_camera()
        if cap is None:
            show_error_dialog("Камерата не е намерена", CAMERA_NOT_FOUND_MESSAGE)
            return
    else:
        cap = cv2.VideoCapture(source_value)
        try:
            cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
        except Exception:
            pass

        if not cap.isOpened():
            cap.release()
            show_error_dialog(
                "Видеото не може да се отвори",
                f"Файлът не може да бъде отворен:\n{source_value}\n\n"
                "Провери дали файлът съществува и е във поддържан формат.",
            )
            return

    source_fps = cap.get(cv2.CAP_PROP_FPS)
    if source_fps is None or source_fps <= 1 or source_fps > 240:
        source_fps = 30.0

    window_name = "YOLO Pose Fitness Coach"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    window_hwnd = find_window_handle(window_name)   # found by its initial title, before it changes
    canvas_size: Optional[Tuple[int, int]] = None   # None until the window is sized to the first frame

    # Mouse events arrive in display coordinates while waitKey runs. Clicks are
    # handled once per frame and hit-tested against the targets the HUD returned.
    pending_clicks: List[Tuple[int, int]] = []
    mouse_pos: List[Optional[Tuple[int, int]]] = [None]

    mouse_moved = [False]

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_MOUSEMOVE:
            mouse_pos[0] = (x, y)
            mouse_moved[0] = True
        elif event == cv2.EVENT_LBUTTONDOWN:
            mouse_pos[0] = (x, y)
            pending_clicks.append((x, y))

    cv2.setMouseCallback(window_name, on_mouse)
    menu_open = False
    menu_cursor: Optional[str] = None   # highlighted menu row: arrows move it, Enter/Space picks it
    hints_mode = "auto"
    hit_targets: HitTargets = {}

    estimator = PoseEstimator("yolo11s-pose.pt")
    frame_index = 0

    video_len_sec: Optional[float] = None
    if source_mode == "video":
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if frame_count and frame_count > 0:
            video_len_sec = frame_count / source_fps

    exercise = initial_exercise if registry.get(initial_exercise) else "squat"
    analyzer, rep_counter, logger, active_rules = registry.build(exercise)
    tracker = build_tracker(active_rules)

    current_feedback = "Готов"
    cached_pose_xy: Optional[np.ndarray] = None
    cached_pose_conf: Optional[np.ndarray] = None
    last_frame_features: Optional[Dict] = None
    missed_pose_analyses = 0
    pose_hold_analyses = 3
    # Reps count only while the whole skeleton is in frame; after it wasn't,
    # counting re-arms once the start (top) position is seen again.
    counter_armed = False
    body_out_since: Optional[float] = None   # when the full skeleton was last lost
    cached_visible: Optional[np.ndarray] = None
    hud_anim = HudAnim(session_started_at=time.perf_counter())
    session = None
    level_info = store.level(exercise)
    camera_hint_until = 0.0   # custom exercises show their recording angle in the source chip

    def live_feedback(features, state):
        if is_custom(exercise):
            return build_custom_live_feedback(features, state, analyzer)
        return build_live_feedback(features, state, exercise)

    def summary_feedback(summary):
        if is_custom(exercise):
            return build_custom_feedback_from_summary(summary, analyzer)
        return build_feedback_from_summary(summary, exercise)

    def switch_feedback(key):
        if key in EXERCISE_SWITCH_FEEDBACK:
            return EXERCISE_SWITCH_FEEDBACK[key]
        text = STRINGS["switched_to"].format(name=registry.get(key).name)
        register_severity(text, "info")
        return text

    def reset_runtime(next_exercise, feedback_text=None):
        nonlocal exercise
        nonlocal analyzer
        nonlocal rep_counter
        nonlocal logger
        nonlocal active_rules
        nonlocal tracker
        nonlocal current_feedback
        nonlocal cached_pose_xy
        nonlocal cached_pose_conf
        nonlocal last_frame_features
        nonlocal missed_pose_analyses
        nonlocal counter_armed
        nonlocal body_out_since
        nonlocal cached_visible
        nonlocal session
        nonlocal level_info
        nonlocal camera_hint_until

        switched = next_exercise != exercise
        exercise = next_exercise
        analyzer, rep_counter, logger, active_rules = registry.build(exercise)
        tracker = build_tracker(active_rules)
        current_feedback = feedback_text or "Готов"
        cached_pose_xy = None
        cached_pose_conf = None
        last_frame_features = None
        missed_pose_analyses = 0
        counter_armed = False
        body_out_since = None
        cached_visible = None
        hud_anim.reset_exercise()
        # Each exercise block (start, switch, reset) is its own session for the records
        store.end_session(session)
        session = store.start_session(exercise, source_mode)
        level_info = store.level(exercise)
        exercise_def = registry.get(exercise)
        set_window_title(window_name, window_hwnd, STRINGS["window_title"].format(exercise=exercise_def.name))
        if is_custom(exercise) and exercise_def.camera_view and (switched or camera_hint_until == 0.0):
            camera_hint_until = time.perf_counter() + 5.0

    reset_runtime(exercise)

    frame_reader = LatestFrameReader(cap) if source_mode == "live" else None
    playback_started_at = time.perf_counter()

    try:
        while True:
            if frame_reader is not None:
                ok, frame = frame_reader.read()
            else:
                frame_index += skip_late_video_frames(cap, playback_started_at, frame_index, source_fps)
                ok, frame = cap.read()

            if not ok:
                if source_mode == "video":
                    print("[INFO] Video playback finished.")
                else:
                    show_error_dialog("Камерата спря", CAMERA_LOST_MESSAGE)
                break

            frame_index += 1

            frame_timestamp = resolve_frame_timestamp(cap, source_mode, frame_index, source_fps)

            try:
                kpts_xy, kpts_conf = infer_keypoints_fast(estimator, frame, infer_max_width=960)
            except KeyboardInterrupt:
                print("\n[INFO] Program interrupted by user. Exiting cleanly...")
                break
            except Exception as e:
                print(f"[ERROR] Inference failed: {e}")
                kpts_xy, kpts_conf = None, None

            if kpts_xy is not None:
                assert kpts_conf is not None
                missed_pose_analyses = 0
                smoothed_xy, visible = tracker.update(
                    kpts_xy, kpts_conf, frame.shape[1], frame.shape[0], frame_timestamp
                )
                frame_features = analyzer.extract_frame_features(smoothed_xy, kpts_conf, visible)

                # Reps count only with the whole skeleton visible. A brief drop (an ankle
                # flickering out) is tolerated; only a longer one cancels the rep.
                # Built-ins need the whole skeleton; custom exercises only the joints they learned
                in_frame_check = getattr(analyzer, "joints_in_frame", None)
                full_body = in_frame_check(frame_features) if in_frame_check else bool(visible[FULL_BODY_JOINTS].all())
                if full_body:
                    body_out_since = None
                elif body_out_since is None:
                    body_out_since = frame_timestamp
                body_out = body_out_since is not None and frame_timestamp - body_out_since >= FULL_BODY_GRACE_SEC

                if body_out:
                    rep_counter.abort_rep()
                    counter_armed = False
                elif full_body and not counter_armed and rep_counter.at_start_position(frame_features):
                    counter_armed = True

                counter_result = {"rep_completed": False, "rep_memory": None}
                if counter_armed:
                    counter_result = rep_counter.update(frame_features, timestamp_sec=frame_timestamp)

                if counter_result["rep_completed"]:
                    rep_summary = analyzer.score_rep(
                        rep_index=rep_counter.reps,
                        rep_memory=counter_result["rep_memory"]
                    )
                    logger.log_rep(rep_summary)

                    current_feedback = summary_feedback(rep_summary)
                    try:
                        outcome = store.record_rep(session, rep_summary)
                    except sqlite3.Error as e:
                        print(f"[WARN] Could not save progress: {e}")
                        outcome = None
                    now = time.perf_counter()
                    hud_anim.on_rep_completed(rep_summary["label"], rep_summary["score"], now,
                                              outcome.xp if outcome else None)
                    if outcome:
                        level_info = outcome.level
                        hud_anim.on_records(
                            [record_text(kind, value, exercise) for kind, value in outcome.records], now
                        )
                elif body_out or (not full_body and not counter_armed):
                    current_feedback = CUSTOM_JOINTS_FEEDBACK if is_custom(exercise) else FULL_BODY_FEEDBACK
                elif not counter_armed:
                    # Whole body in view but not in the start position yet: "stand up" / "extend arms"
                    current_feedback = (CUSTOM_RETURN if is_custom(exercise)
                                        else build_live_feedback(frame_features, RepCounter.ASCENDING, exercise))
                else:
                    current_feedback = live_feedback(frame_features, rep_counter.state)

                cached_pose_xy = smoothed_xy.copy()
                cached_pose_conf = kpts_conf.copy()
                cached_visible = visible
                last_frame_features = frame_features
            else:
                missed_pose_analyses += 1
                if missed_pose_analyses >= pose_hold_analyses:
                    tracker.reset()
                    cached_pose_xy = None
                    cached_pose_conf = None
                    cached_visible = None
                    last_frame_features = None
                    current_feedback = live_feedback({"low_confidence": True}, rep_counter.state)

            # The HUD is drawn at window resolution so text stays sharp and unstretched
            # for any source size or window shape; the frame is letterboxed inside it.
            if canvas_size is None:
                screen_w, screen_h = screen_size()
                fitted = resize_to_fit(frame, max_width=min(1280, int(screen_w * 0.9)),
                                       max_height=min(900, int(screen_h * 0.85)))
                canvas_size = (fitted.shape[1], fitted.shape[0])
                cv2.resizeWindow(window_name, *canvas_size)
            else:
                canvas_size = window_canvas_size(window_name, canvas_size)
            display, display_scale, (offset_x, offset_y) = letterbox(frame, *canvas_size)

            frame_errors = tuple(last_frame_features.get("frame_errors", ())) if last_frame_features else ()
            rep_angle = last_frame_features.get("rep_angle") if last_frame_features else None
            rep_joint = last_frame_features.get("rep_joint") if last_frame_features else None

            if cached_pose_xy is not None and cached_pose_conf is not None:
                draw_pose(display, cached_pose_xy * display_scale + (offset_x, offset_y), cached_pose_conf, exercise, frame_errors,
                          rep_angle, visible=cached_visible, rep_joint=rep_joint)

            hovered = None
            if mouse_pos[0] is not None:
                hovered = next(
                    (name for name, rect in hit_targets.items() if point_in_rect(*mouse_pos[0], rect)),
                    None,
                )
            # the mouse and the arrow keys share one highlight: the last one used wins
            if menu_open and mouse_moved[0] and hovered and hovered.startswith("menu:"):
                menu_cursor = hovered[5:]
            mouse_moved[0] = False
            if hovered is None or hovered.startswith("menu:"):
                hovered = f"menu:{menu_cursor}" if menu_open and menu_cursor else None
            current_rep = rep_counter.current_rep
            exercise_def = registry.get(exercise)
            custom_mode = is_custom(exercise)
            hud_state = HudState(
                exercise=exercise,
                menu_open=menu_open,
                hovered=hovered,
                source_mode=source_mode,
                video_pos_sec=frame_timestamp if source_mode == "video" else None,
                video_len_sec=video_len_sec,
                reps=rep_counter.reps,
                phase=rep_counter.state,
                person_visible=cached_pose_xy is not None,
                feedback_text=current_feedback,
                feedback_severity=feedback_severity(current_feedback),
                rep_angle=rep_angle,
                rep_min_angle=current_rep.get("min_rep_angle") if current_rep else None,
                top_threshold=getattr(rep_counter, "top_threshold", 0.0),
                target_angle=active_rules.get(DEPTH_TARGET_RULE.get(exercise, ""), 0.0),
                frame_errors=frame_errors,
                hints_mode=hints_mode,
                level=level_info["level"],
                rank=level_info["rank"],
                level_progress=level_info["progress"],
                level_xp=level_info["level_xp"],
                level_span=level_info["level_span"],
                exercise_label=exercise_def.short_label,
                menu_items=registry.menu_items(),
                progress_mode=custom_mode,
                progress=last_frame_features.get("progress") if last_frame_features else None,
                best_progress=current_rep.get("max_progress") if custom_mode and current_rep else None,
                peak_threshold=analyzer.model.peak_threshold if custom_mode else None,
                chip_hint=(STRINGS["camera_hint"].get(exercise_def.camera_view)
                           if custom_mode and time.perf_counter() < camera_hint_until else None),
            )
            hit_targets = render_hud(display, hud_state, hud_anim, time.perf_counter())
            cv2.imshow(window_name, display)

            wait_ms = 1
            if source_mode == "video":
                wait_ms = compute_video_wait_ms(playback_started_at, frame_index, source_fps)

            action = read_window_action(window_name, wait_ms)

            was_open = menu_open
            for click_x, click_y in pending_clicks:
                if point_in_rect(click_x, click_y, hit_targets.get("selector")):
                    menu_open = not menu_open
                elif menu_open:
                    for item in registry.list():
                        clicked = point_in_rect(click_x, click_y, hit_targets.get(f"menu:{item.key}"))
                        if clicked and item.key != exercise:
                            action = action or item.key
                    menu_open = False
            pending_clicks.clear()

            if action in ("up", "down", "left", "right", "confirm"):
                order = menu_keys(registry.menu_items())
                if not menu_open:
                    if action in ("down", "confirm"):
                        menu_open = True
                    action = None
                elif action in ("up", "down"):
                    index = order.index(menu_cursor) if menu_cursor in order else 0
                    menu_cursor = order[(index + (1 if action == "down" else -1)) % len(order)]
                    action = None
                elif action == "confirm":
                    action = menu_cursor if menu_cursor in order else None
                    menu_open = False
                else:
                    action = "escape" if action == "left" else None
            if menu_open and not was_open:
                menu_cursor = exercise   # the menu opens with the active exercise highlighted

            if action and action.startswith("hotkey:"):
                target = registry.by_hotkey(action.split(":", 1)[1])
                action = target.key if target else None
                menu_open = False if target else menu_open

            if action and registry.get(action) is not None:
                menu_open = False
                if action != exercise:
                    reset_runtime(action, feedback_text=switch_feedback(action))
            elif action == "reset":
                reset_runtime(exercise, feedback_text=RESET_FEEDBACK)
            elif action == "toggle_hints":
                hints_mode = next_hints_mode(hints_mode, hud_anim, time.perf_counter())
            elif action == "escape" and menu_open:
                menu_open = False
            elif action in ("escape", "quit"):
                print("[INFO] Exit requested from keyboard.")
                break

    except KeyboardInterrupt:
        print("\n[INFO] Program interrupted by user. Exiting cleanly...")
    finally:
        if frame_reader is not None:
            frame_reader.stop()
        store.end_session(session)
        cap.release()
        cv2.destroyAllWindows()
        print("[INFO] Source released and windows closed.")


def main():
    store = ProgressStore(PROGRESS_DB_PATH, csv_log_dir=CSV_LOG_DIR)
    exercise_store = ExerciseStore(EXERCISES_DIR)
    registry = ExerciseRegistry(exercise_store, CSV_LOG_DIR)
    # Windows hand over to each other: launcher → Studio / library → live training → launcher.
    # Each returns the next action, (mode, value), or None to go back to the launcher.
    next_action = None
    try:
        while True:
            registry.refresh()
            if next_action is None:
                exercises = registry.list()
                next_action = choose_input_source(store.profile([d.key for d in exercises]), registry.custom_count(),
                                                  {d.key: d.name for d in exercises})
            mode, value = next_action
            next_action = None

            if mode is None:
                print("[INFO] No source selected. Program closed.")
                return
            if mode == "studio":
                next_action = run_studio(exercise_store, registry)
            elif mode == "edit":
                exercise = exercise_store.load(value)
                next_action = run_studio(exercise_store, registry, exercise) if exercise else ("library", None)
            elif mode == "library":
                next_action = run_library(exercise_store)
            elif mode == "progress":
                # → ("train", key) starts live training with that exercise, None goes back
                next_action = run_progress(store, registry, selected=value)
            elif mode == "train":
                registry.refresh()
                run_analysis("live", 0, store, registry, initial_exercise=value)
            else:
                run_analysis(mode, value, store, registry)
    finally:
        store.close()


if __name__ == "__main__":
    main()
