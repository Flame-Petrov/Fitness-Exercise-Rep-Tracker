"""Letterboxed frame display with overlay drawing (spec §5)."""
import tkinter as tk
from typing import Callable, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageTk

from ui import theme
from ui.studio.widgets import FONTS


class VideoView(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, bg="#000000", highlightthickness=1, highlightbackground=theme.LINE)
        self._photo = None
        self.geometry = (0, 0, 1.0)   # x offset, y offset, display px per frame px
        self.bind("<Configure>", lambda e: self.event_generate("<<ViewResized>>"))

    def show(self, frame: Optional[np.ndarray], draw: Optional[Callable[[np.ndarray, float], None]] = None,
             crop: Optional[Tuple[int, int, int, int]] = None, reserve_bottom: int = 0):
        """
        Shows a BGR frame letterboxed into the canvas. `draw(img, k)` may paint on the
        resized image, where k = display pixels per pixel of `frame`. With `crop`
        (x0, y0, x1, y1) only that region is shown (zoom); draw then gets the cropped
        image, so the caller subtracts (x0, y0) from what it draws. `reserve_bottom`
        keeps that many px free below the frame for an overlay strip.
        """
        cw = max(2, self.winfo_width() - 2)
        ch = max(2, self.winfo_height() - 2 - reserve_bottom)
        self.delete("frame")
        if frame is None:
            return
        if crop is not None:
            x0, y0, x1, y1 = crop
            frame = frame[y0:y1, x0:x1]
        h, w = frame.shape[:2]
        k = min(cw / w, ch / h)
        dw, dh = max(1, int(w * k)), max(1, int(h * k))
        img = cv2.resize(frame, (dw, dh), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        if draw is not None:
            draw(img, k)
        self._photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        x, y = (cw - dw) // 2 + 1, (ch - dh) // 2 + 1
        self.create_image(x, y, anchor="nw", image=self._photo, tags="frame")
        self.tag_lower("frame")
        self.geometry = (x, y, k)

    def message(self, text: str, color: str = theme.STUDIO_MUTED):
        self.delete("message")
        if text:
            self.create_text(self.winfo_width() / 2, self.winfo_height() / 2, text=text, fill=color,
                             font=FONTS["subtitle"], width=max(100, self.winfo_width() - 80),
                             justify="center", tags="message")
