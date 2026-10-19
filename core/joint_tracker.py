"""
Per-joint visibility and confidence-aware smoothing.

The pose model always outputs all 17 joints, including ones outside the frame:
those are guesses with low confidence that flicker around any fixed threshold,
jump by 100+ px between frames and are often pinned to the image border. Even
confident joints occasionally teleport (e.g. an elbow snapping to the other arm).
JointTracker decides which joints are actually seen and keeps glitches from
moving the skeleton.
"""
import numpy as np

from core.smoother import OneEuroSmoother

# Hysteresis: a hidden joint appears at SHOW_CONF, a shown joint hides below HIDE_CONF,
# and either change must hold for a few consecutive frames (~0.1 s at 25–30 fps)
# so one-frame confidence spikes don't make bones blink.
SHOW_CONF = 0.5
HIDE_CONF = 0.3
SHOW_FRAMES = 3
HIDE_FRAMES = 3

# Joints closer than this to the image border (fraction of the short side) are
# treated as unseen: off-screen guesses tend to get pinned there.
EDGE_MARGIN_FRAC = 0.015

# Fastest plausible joint speed, in frame heights per second. Faster moves are
# glitches: the joint holds its position. Uncertain joints get a tighter limit.
MAX_SPEED_CONFIDENT = 6.0
MAX_SPEED_UNCERTAIN = 3.0
# A jumped-to position is accepted once the model keeps reporting it this many
# frames in a row (within REACQUIRE_RADIUS_FRAC of frame height) — it really moved.
REACQUIRE_FRAMES = 3
REACQUIRE_RADIUS_FRAC = 0.05


class JointTracker:
    def __init__(self, smoother: OneEuroSmoother):
        self.smoother = smoother
        self.reset()

    def reset(self):
        self.smoother.reset()
        self.visible = None
        self.show_streak = None
        self.hide_streak = None
        self.candidate = None        # position a joint jumped to, awaiting confirmation
        self.candidate_frames = None
        self.last_time = None

    def _init_state(self, n: int):
        self.visible = np.zeros(n, dtype=bool)
        self.show_streak = np.zeros(n, dtype=int)
        self.hide_streak = np.zeros(n, dtype=int)
        self.candidate = np.zeros((n, 2))
        self.candidate_frames = np.zeros(n, dtype=int)

    def update(self, kpts_xy, kpts_conf, frame_w, frame_h, timestamp_sec):
        """
        Returns (smoothed_xy, visible) where visible is a (17,) bool mask of the
        joints that can be drawn and measured.
        """
        kpts_xy = np.asarray(kpts_xy, dtype=np.float64)
        kpts_conf = np.asarray(kpts_conf, dtype=np.float64)
        if self.visible is None:
            self._init_state(len(kpts_conf))

        # 1. Effective confidence: joints pinned to the image border count as unseen
        margin = EDGE_MARGIN_FRAC * min(frame_w, frame_h)
        x, y = kpts_xy[:, 0], kpts_xy[:, 1]
        on_edge = (x < margin) | (y < margin) | (x > frame_w - 1 - margin) | (y > frame_h - 1 - margin)
        confidence = np.where(on_edge, 0.0, kpts_conf)

        # 2. Visibility with confidence and time hysteresis
        self.show_streak = np.where(confidence >= SHOW_CONF, self.show_streak + 1, 0)
        self.hide_streak = np.where(confidence < HIDE_CONF, self.hide_streak + 1, 0)
        was_visible = self.visible
        visible = np.where(was_visible, self.hide_streak < HIDE_FRAMES, self.show_streak >= SHOW_FRAMES)

        # 3. Which measurements may move a joint
        trusted = confidence >= HIDE_CONF
        reacquired = np.zeros(len(confidence), dtype=bool)
        if self.smoother.prev is not None and self.last_time is not None:
            dt = max(timestamp_sec - self.last_time, 1.0 / 60.0)
            jump = np.linalg.norm(kpts_xy - self.smoother.prev, axis=1)
            max_speed = np.where(confidence >= SHOW_CONF, MAX_SPEED_CONFIDENT, MAX_SPEED_UNCERTAIN)
            teleport = trusted & (jump > max_speed * frame_h * dt)

            near_candidate = np.linalg.norm(kpts_xy - self.candidate, axis=1) < REACQUIRE_RADIUS_FRAC * frame_h
            self.candidate_frames = np.where(teleport, np.where(near_candidate, self.candidate_frames + 1, 1), 0)
            self.candidate = np.where(teleport[:, None] & ~near_candidate[:, None], kpts_xy, self.candidate)

            reacquired = teleport & (self.candidate_frames >= REACQUIRE_FRAMES)
            trusted &= ~teleport | reacquired
            self.candidate_frames[reacquired] = 0

        # A joint that (re)appears or was re-acquired starts where it is now, not from a stale position
        restart = (visible & ~was_visible) | reacquired
        smoothed = self.smoother.update(kpts_xy, timestamp_sec, mask=trusted | restart, restart=restart)

        self.visible = visible
        self.last_time = timestamp_sec
        return smoothed, visible.copy()
