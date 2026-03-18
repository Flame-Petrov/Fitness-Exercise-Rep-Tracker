import cv2
import numpy as np
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont


POSE_CONNECTIONS = [
    # Head
    (0, 1), (0, 2),
    (1, 3), (2, 4),

    # Upper body
    (5, 6),
    (5, 7), (7, 9),
    (6, 8), (8, 10),

    # Torso
    (5, 11), (6, 12),
    (11, 12),

    # Legs
    (11, 13), (13, 15),
    (12, 14), (14, 16),
]


@lru_cache(maxsize=8)
def _get_font(font_size=20):
    possible_fonts = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
    ]

    for font_path in possible_fonts:
        try:
            return ImageFont.truetype(font_path, font_size)
        except Exception:
            continue

    return ImageFont.load_default()


@lru_cache(maxsize=64)
def _render_text_panel(
    lines,
    line_height,
    font_size,
    color,
    bg_color,
    padding_x,
    padding_y,
    block_alpha,
):
    if not lines:
        empty_panel = np.zeros((1, 1, 3), dtype=np.uint8)
        empty_alpha = np.zeros((1, 1), dtype=np.float32)
        return empty_panel, empty_alpha

    font = _get_font(font_size)
    dummy_img = Image.new("RGB", (1, 1), (0, 0, 0))
    dummy_draw = ImageDraw.Draw(dummy_img)

    text_color = (color[2], color[1], color[0], 255)
    panel_color = (bg_color[2], bg_color[1], bg_color[0], int(255 * block_alpha))

    max_width = 0
    total_height = 0
    text_lines = tuple(str(line) for line in lines)

    for line in text_lines:
        bbox = dummy_draw.textbbox((0, 0), line, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        max_width = max(max_width, text_w)
        total_height += max(text_h, line_height)

    panel_w = max_width + (padding_x * 2)
    panel_h = total_height + (padding_y * 2)

    panel = Image.new("RGBA", (panel_w, panel_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(panel)
    draw.rounded_rectangle(
        [0, 0, panel_w - 1, panel_h - 1],
        radius=10,
        fill=panel_color,
    )

    current_y = padding_y
    for line in text_lines:
        draw.text((padding_x, current_y), line, font=font, fill=text_color)
        current_y += line_height

    panel_rgba = np.array(panel, dtype=np.uint8)
    panel_bgr = cv2.cvtColor(panel_rgba[:, :, :3], cv2.COLOR_RGB2BGR)
    panel_alpha = panel_rgba[:, :, 3].astype(np.float32) / 255.0
    return panel_bgr, panel_alpha


def draw_text_block(
    frame,
    lines,
    x=20,
    y=20,
    line_height=28,
    font_size=20,
    color=(0, 255, 0),
    bg_color=(0, 0, 0),
    padding_x=10,
    padding_y=8,
    block_alpha=0.65,
):
    if not lines:
        return

    panel_bgr, panel_alpha = _render_text_panel(
        tuple(str(line) for line in lines),
        line_height,
        font_size,
        tuple(color),
        tuple(bg_color),
        padding_x,
        padding_y,
        block_alpha,
    )

    panel_h, panel_w = panel_bgr.shape[:2]
    top = max(0, y - padding_y)
    left = max(0, x - padding_x)
    bottom = min(frame.shape[0], top + panel_h)
    right = min(frame.shape[1], left + panel_w)

    if bottom <= top or right <= left:
        return

    panel_crop = panel_bgr[: bottom - top, : right - left]
    alpha_crop = panel_alpha[: bottom - top, : right - left][..., None]
    roi = frame[top:bottom, left:right].astype(np.float32)

    blended = (panel_crop.astype(np.float32) * alpha_crop) + (roi * (1.0 - alpha_crop))
    frame[top:bottom, left:right] = blended.astype(np.uint8)


def draw_pose_skeleton(frame, kpts_xy, confs=None, conf_thr=0.3):
    for a, b in POSE_CONNECTIONS:
        if a >= len(kpts_xy) or b >= len(kpts_xy):
            continue

        if confs is not None:
            if confs[a] < conf_thr or confs[b] < conf_thr:
                continue

        x1, y1 = int(kpts_xy[a][0]), int(kpts_xy[a][1])
        x2, y2 = int(kpts_xy[b][0]), int(kpts_xy[b][1])

        cv2.line(frame, (x1, y1), (x2, y2), (255, 200, 0), 2, cv2.LINE_AA)


def draw_pose_points(frame, kpts_xy, confs=None, conf_thr=0.3):
    for i, pt in enumerate(kpts_xy):
        x_pt, y_pt = int(pt[0]), int(pt[1])
        if confs is not None and confs[i] < conf_thr:
            continue
        cv2.circle(frame, (x_pt, y_pt), 4, (0, 255, 255), -1)
