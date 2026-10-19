"""
Mark-step viewport: zoom / pan the picture and drag the AI skeleton's joints to
correct them. Corrections go to StudioState.kpt_edits (through StudioWindow.change,
so they undo) and blend into the neighbouring frames there.

Coordinates: source px (keypoints) × cache.scale = cache px (the cached frame);
the visible region starts at `origin` (cache px) and is shown k display px per cache px.
"""
import tkinter as tk
from typing import Optional, Tuple

import cv2
import numpy as np

from ui import theme
from ui.overlay import BODY_BONES, BODY_JOINTS, NOSE, draw_pose
from ui.strings_studio import S
from ui.studio.widgets import FONTS

EDITABLE = (NOSE,) + BODY_JOINTS
MAX_ZOOM = 8.0
ZOOM_STEP = 1.25
HIT_PX = 12          # display px around a joint that grab it
MIN_MOVE_PX = 1.0    # smaller drags are clicks, not corrections

# Joint card: a front-view figure (the person's right on the viewer's left), in card px
CARD_W, CARD_H = 260, 156
FIGURE = {0: (30, 26), 6: (16, 46), 5: (44, 46), 8: (9, 70), 7: (51, 70), 10: (6, 94), 9: (54, 94),
          12: (22, 90), 11: (38, 90), 14: (21, 116), 13: (39, 116), 16: (20, 140), 15: (40, 140)}
HEAD_R = 9

EVENTS = ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>", "<ButtonPress-2>", "<B2-Motion>",
          "<ButtonRelease-2>", "<Double-Button-1>", "<Button-3>", "<Motion>", "<MouseWheel>")


class SkeletonEditor:
    def __init__(self, step):
        self.step = step
        self.studio = step.studio
        self.zoom = 1.0
        self.origin = (0.0, 0.0)              # top-left of the visible region, cache px
        self._crop: Optional[Tuple[int, int, int, int]] = None
        self._scale = 1.0                     # cache px per source px
        self._frame_index = 0
        self._drag = None                     # ("joint", joint, frame, start xy) | ("pan", x, y, origin)
        self._drag_xy: Optional[np.ndarray] = None
        self._hover: Optional[int] = None
        self._selected: Optional[int] = None  # last joint hovered or dragged: the card keeps showing it

    @property
    def state(self):
        return self.studio.state

    def _active(self) -> Optional[int]:
        """The joint under the pointer or being dragged."""
        if self._drag and self._drag[0] == "joint":
            return self._drag[1]
        return self._hover

    # ------------------------------------------------------------ lifecycle
    def attach(self):
        self.reset_zoom(redraw=False)
        view = self.studio.view
        handlers = (self._on_press, self._on_drag, self._on_release, self._on_pan_start, self._on_drag,
                    self._on_release, self._on_double, self._on_right, self._on_motion, self._on_wheel)
        for sequence, handler in zip(EVENTS, handlers):
            view.bind(sequence, handler)

    def detach(self):
        view = self.studio.view
        for sequence in EVENTS:
            view.unbind(sequence)
        view.delete("zoomhint")
        view.delete("jointcard")
        view.configure(cursor="")
        self._drag = self._drag_xy = self._hover = None

    def reset_zoom(self, redraw: bool = True):
        self.zoom, self.origin, self._crop = 1.0, (0.0, 0.0), None
        if redraw:
            self.studio.show_frame()

    # ------------------------------------------------------------ drawing
    def _crop_rect(self, w: int, h: int) -> Optional[Tuple[int, int, int, int]]:
        if self.zoom <= 1.0:
            self.origin = (0.0, 0.0)
            return None
        vw, vh = max(8, int(round(w / self.zoom))), max(8, int(round(h / self.zoom)))
        x0 = int(round(min(max(0.0, self.origin[0]), w - vw)))
        y0 = int(round(min(max(0.0, self.origin[1]), h - vh)))
        self.origin = (float(x0), float(y0))
        return x0, y0, x0 + vw, y0 + vh

    def _points(self, frame_index: int):
        state = self.state
        kpts, conf, visible = state.kpts[frame_index].copy(), state.conf[frame_index].copy(), state.visible[frame_index].copy()
        if self._drag and self._drag[0] == "joint" and self._drag[2] == frame_index and self._drag_xy is not None:
            joint = self._drag[1]
            kpts[joint], visible[joint], conf[joint] = self._drag_xy, True, max(conf[joint], 0.95)
        return kpts, conf, visible

    def render(self, frame_index: int, reserve_bottom: int = 0):
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index) if cache else None
        if frame is None:
            return
        state = self.state
        self._frame_index = frame_index
        self._scale = cache.scale
        h, w = frame.shape[:2]
        self._crop = self._crop_rect(w, h)
        has_pose = state.kpts is not None and frame_index < len(state.kpts)

        def draw(img, k):
            if not has_pose:
                return
            kpts, conf, visible = self._points(frame_index)
            ox, oy = self._crop[:2] if self._crop else (0, 0)
            pts = (kpts * self._scale - (ox, oy)) * k
            if visible.any():
                draw_pose(img, pts, conf, "custom", visible=visible)
            u = theme.unit_scale(img.shape[1], img.shape[0])
            active = self._active()
            for a, b in BODY_BONES:      # the bones the handled joint moves, as on the joint card
                if active in (a, b):
                    cv2.line(img, tuple(int(round(v)) for v in pts[a]), tuple(int(round(v)) for v in pts[b]),
                             theme.bgr(theme.STUDIO_ACCENT), max(2, theme.px(4, u)), cv2.LINE_AA)
            edited = {j for (f, j) in state.kpt_edits if f == frame_index}
            for j in EDITABLE:
                p = (int(round(pts[j][0])), int(round(pts[j][1])))
                if not visible[j]:     # unseen by the AI: a hollow dot that can still be placed
                    cv2.circle(img, p, theme.px(5, u), theme.bgr(theme.STUDIO_MUTED), max(1, theme.px(1.5, u)), cv2.LINE_AA)
                if j in edited:
                    cv2.circle(img, p, theme.px(9, u), theme.bgr(theme.STUDIO_ACCENT), max(1, theme.px(2, u)), cv2.LINE_AA)
                if j == self._hover or (self._drag and self._drag[0] == "joint" and self._drag[1] == j):
                    cv2.circle(img, p, theme.px(12, u), theme.bgr(theme.TEXT), max(1, theme.px(1.5, u)), cv2.LINE_AA)

        self.studio.view.show(frame, draw, self._crop, reserve_bottom)
        self._draw_hint()
        if has_pose:
            self._draw_joint_card(frame_index)

    def _draw_hint(self):
        view = self.studio.view
        view.delete("zoomhint")
        text = S["mark.zoom_on"].format(pct=int(round(self.zoom * 100))) if self.zoom > 1.0 else S["mark.zoom_off"]
        item = view.create_text(14, 12, text=text, anchor="nw", font=FONTS["body_small"], fill=theme.STUDIO_TEXT,
                                tags="zoomhint")
        x0, y0, x1, y1 = view.bbox(item)
        view.create_rectangle(x0 - 8, y0 - 4, x1 + 8, y1 + 4, fill=theme.APP_BG, outline=theme.LINE, tags="zoomhint")
        view.tag_raise(item)

    def _card_origin(self, frame_index: int) -> Tuple[int, int]:
        """Top-right, unless the skeleton is under it there: then top-left, below the hint."""
        view = self.studio.view
        kpts, _, visible = self._points(frame_index)
        points = [self._to_display(kpts[j]) for j in EDITABLE if visible[j]]
        _, hint_top, _, hint_bottom = view.bbox("zoomhint") or (0, 0, 0, 12)
        for x0, y0 in ((view.winfo_width() - CARD_W - 12, 12), (12, hint_bottom + 8)):
            if not any(x0 - HIT_PX <= x <= x0 + CARD_W + HIT_PX and y0 - HIT_PX <= y <= y0 + CARD_H + HIT_PX
                       for x, y in points):
                return x0, y0
        return view.winfo_width() - CARD_W - 12, 12

    def _draw_joint_card(self, frame_index: int):
        """Top-right card: which joint is being handled, on a figure, with the body part it moves."""
        view, tag = self.studio.view, "jointcard"
        view.delete(tag)
        joint = self._active()
        if joint is None:
            joint = self._selected
        x0, y0 = self._card_origin(frame_index)
        view.create_rectangle(x0, y0, x0 + CARD_W, y0 + CARD_H, fill=theme.APP_BG, outline=theme.LINE, tags=tag)

        fx, fy = x0 + 16, y0 + 4
        on, off, dot = theme.STUDIO_ACCENT, theme.LINE, theme.STUDIO_MUTED

        def at(j):
            return fx + FIGURE[j][0], fy + FIGURE[j][1]
        right, left = S["joint.side"]
        view.create_text(fx + 2, fy + 10, text=right, font=FONTS["body_small"], fill=dot, tags=tag)
        view.create_text(fx + 58, fy + 10, text=left, font=FONTS["body_small"], fill=dot, tags=tag)
        hx, hy = at(0)
        head = on if joint == 0 else off
        view.create_oval(hx - HEAD_R, hy - HEAD_R, hx + HEAD_R, hy + HEAD_R, outline=head, width=2, tags=tag)
        neck = ((at(5)[0] + at(6)[0]) / 2, at(5)[1])
        view.create_line(hx, hy + HEAD_R, *neck, fill=head, width=2, tags=tag)
        for a, b in sorted(BODY_BONES, key=lambda bone: joint in bone):      # highlighted bones on top
            lit = joint in (a, b)
            view.create_line(*at(a), *at(b), fill=on if lit else off, width=5 if lit else 3, capstyle="round", tags=tag)
        for j in FIGURE:
            r = 5 if j == joint else 3
            x, y = at(j)
            view.create_oval(x - r, y - r, x + r, y + r, fill=on if j == joint else dot, outline="", tags=tag)

        tx, width = x0 + 92, CARD_W - 104
        if joint is None:
            view.create_text(tx, y0 + CARD_H / 2, text=S["joint.pick"], anchor="w", width=width,
                             font=FONTS["body"], fill=theme.STUDIO_MUTED, tags=tag)
            return
        name = view.create_text(tx, y0 + 16, text=S["joint.names"][joint], anchor="nw", width=width,
                                font=FONTS["label_large"], fill=theme.STUDIO_TEXT, tags=tag)
        view.create_text(tx, view.bbox(name)[3] + 6, text=S["joint.parts"][joint], anchor="nw", width=width,
                         font=FONTS["body_small"], fill=theme.STUDIO_MUTED, tags=tag)
        state = self.state
        if (frame_index, joint) in state.kpt_edits:
            status, color = S["joint.state_edited"], theme.STUDIO_ACCENT
        elif not state.visible[frame_index][joint]:
            status, color = S["joint.state_hidden"], theme.WARN
        else:
            status, color = S["joint.state_ai"], theme.STUDIO_MUTED
        sy = y0 + CARD_H - 30
        view.create_oval(tx, sy + 3, tx + 8, sy + 11, fill=color, outline="", tags=tag)
        view.create_text(tx + 14, sy, text=status, anchor="nw", width=width - 14, font=FONTS["body_small"],
                         fill=color, tags=tag)

    # ------------------------------------------------------------ coordinates
    def _to_source(self, x: float, y: float) -> np.ndarray:
        vx, vy, k = self.studio.view.geometry
        ox, oy = self._crop[:2] if self._crop else (0, 0)
        return np.array([((x - vx) / k + ox) / self._scale, ((y - vy) / k + oy) / self._scale])

    def _to_display(self, p) -> np.ndarray:
        vx, vy, k = self.studio.view.geometry
        ox, oy = self._crop[:2] if self._crop else (0, 0)
        return np.array([(p[0] * self._scale - ox) * k + vx, (p[1] * self._scale - oy) * k + vy])

    def joint_at(self, x: float, y: float) -> Optional[int]:
        state = self.state
        if state.kpts is None or self._frame_index >= len(state.kpts):
            return None
        kpts, _, visible = self._points(self._frame_index)
        best, best_d = None, HIT_PX
        for j in sorted(EDITABLE, key=lambda j: not visible[j]):      # seen joints win ties
            d = float(np.hypot(*(self._to_display(kpts[j]) - (x, y))))
            if d < best_d:
                best, best_d = j, d
        return best

    def _on_thumb(self) -> bool:
        """The pointer is on an overlay (thumbnail strip, joint card, hint) rather than the picture."""
        view = self.studio.view
        return any(tag in ("thumbs", "jointcard", "zoomhint")
                   for item in view.find_withtag("current") for tag in view.gettags(item))

    # ------------------------------------------------------------ mouse
    def _on_motion(self, event):
        if self._drag:
            return
        joint = None if self._on_thumb() else self.joint_at(event.x, event.y)
        self.studio.view.configure(cursor="hand2" if joint is not None else ("fleur" if self.zoom > 1.0 else ""))
        if joint != self._hover:
            self._hover = joint
            if joint is not None:
                self._selected = joint
            self.studio.show_frame()

    def _on_press(self, event):
        if self._on_thumb():
            return
        joint = self.joint_at(event.x, event.y)
        if joint is not None:
            self.studio.pause()
            self._selected = joint
            start = self.state.kpts[self._frame_index][joint].copy()
            self._drag = ("joint", joint, self._frame_index, start)
            self._drag_xy = start
        elif self.zoom > 1.0:
            self._on_pan_start(event)

    def _on_pan_start(self, event):
        self._drag = ("pan", event.x, event.y, self.origin)

    def _on_drag(self, event):
        if not self._drag:
            return
        if self._drag[0] == "joint":
            xy = self._to_source(event.x, event.y)
            fw, fh = self.state.frame_size if all(self.state.frame_size) else (np.inf, np.inf)
            self._drag_xy = np.array([min(max(0.0, xy[0]), fw), min(max(0.0, xy[1]), fh)])
        else:
            _, x, y, (ox, oy) = self._drag
            k = self.studio.view.geometry[2]
            self.origin = (ox - (event.x - x) / k, oy - (event.y - y) / k)
        self.studio.show_frame()

    def _on_release(self, _event):
        drag, xy = self._drag, self._drag_xy
        self._drag = self._drag_xy = None
        if not drag or drag[0] != "joint" or xy is None:
            return
        _, joint, frame, start = drag
        k = self.studio.view.geometry[2] * self._scale
        if np.hypot(*(xy - start)) * k < MIN_MOVE_PX:
            self.studio.show_frame()
            return
        self.studio.change(lambda: self.state.set_kpt_edit(frame, joint, (xy[0], xy[1])))

    def _on_double(self, event):
        if self.zoom > 1.0 and self.joint_at(event.x, event.y) is None and not self._on_thumb():
            self.reset_zoom()

    def _on_wheel(self, event):
        if self._crop is None and self.zoom > 1.0:
            return
        old = self.zoom
        new = min(MAX_ZOOM, max(1.0, old * (ZOOM_STEP if event.delta > 0 else 1 / ZOOM_STEP)))
        if abs(new - old) < 1e-6:
            return
        vx, vy, k = self.studio.view.geometry
        ox, oy = self._crop[:2] if self._crop else (0, 0)
        px, py = ox + (event.x - vx) / k, oy + (event.y - vy) / k      # cache px under the cursor stays put
        self.zoom = 1.0 if new < 1.0 + 1e-6 else new
        self.studio.show_frame()
        # The layout can change with the zoom (the thumbnail strip hides), so anchor with the new geometry
        vx, vy, k = self.studio.view.geometry
        self.origin = (px - (event.x - vx) / k, py - (event.y - vy) / k)
        self.studio.show_frame()

    def _on_right(self, event):
        joint = self.joint_at(event.x, event.y)
        state, frame = self.state, self._frame_index
        if joint is None and not state.kpt_edits:
            return
        menu = tk.Menu(self.studio.root, tearoff=0, bg=theme.PANEL, fg=theme.STUDIO_TEXT,
                       activebackground=theme.PANEL_HOVER, activeforeground=theme.STUDIO_TEXT)
        if joint is not None and (frame, joint) in state.kpt_edits:
            menu.add_command(label=S["mark.pt_reset"],
                             command=lambda: self.studio.change(lambda: state.remove_kpt_edits(joint, frame)))
        if joint is not None and any(j == joint for _, j in state.kpt_edits):
            menu.add_command(label=S["mark.pt_clear"],
                             command=lambda: self.studio.change(lambda: state.remove_kpt_edits(joint)))
        if state.kpt_edits:
            menu.add_command(label=S["mark.pt_clear_all"].format(n=len(state.kpt_edits)),
                             command=lambda: self.studio.change(self._clear_all))
        if menu.index("end") is not None:
            menu.tk_popup(event.x_root, event.y_root)

    def _clear_all(self):
        self.state.kpt_edits = {}
        self.state.refresh_kpts()
