import numpy as np


class OneEuroSmoother:
    """
    One Euro filter (Casiez et al., 2012) applied to every keypoint coordinate.

    The cutoff frequency adapts to joint speed: a joint that is nearly still is
    smoothed heavily (no jitter), while a fast-moving joint is barely smoothed
    (no trailing lag). A fixed exponential average can only trade one for the other.

    Each row (joint) keeps its own state, so callers can update only some joints
    (`mask`) and hold the rest, or restart individual joints (`restart`).

    min_cutoff: smoothing strength when still (lower = steadier, Hz)
    beta:       how quickly smoothing drops as speed rises (higher = snappier)
    """

    def __init__(self, min_cutoff=1.0, beta=0.05, d_cutoff=1.0, max_gap_sec=0.5):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.max_gap_sec = max_gap_sec
        self.reset()

    def reset(self):
        self.prev = None
        self.prev_velocity = None
        self.prev_time = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2.0 * np.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def update(self, points, timestamp_sec, mask=None, restart=None):
        """
        points:  (N, 2) raw positions
        mask:    (N,) bool, rows to update; the others keep their last smoothed value
        restart: (N,) bool, rows to re-initialize at the raw position
        Returns the smoothed (N, 2) positions.
        """
        points = np.asarray(points, dtype=np.float64)
        n = len(points)
        mask = np.ones(n, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
        restart = np.zeros(n, dtype=bool) if restart is None else np.asarray(restart, dtype=bool)

        if self.prev is None:
            self.prev = points.copy()
            self.prev_velocity = np.zeros_like(points)
            self.prev_time = np.full(n, float(timestamp_sec))
            return self.prev.copy()

        dt = timestamp_sec - self.prev_time
        # Start over after a backwards jump or a long gap for that joint.
        restart = mask & (restart | (dt <= 0) | (dt > self.max_gap_sec))
        step = mask & ~restart

        if restart.any():
            self.prev[restart] = points[restart]
            self.prev_velocity[restart] = 0.0
            self.prev_time[restart] = timestamp_sec

        if step.any():
            d = dt[step][:, None]
            velocity = (points[step] - self.prev[step]) / d
            alpha_d = self._alpha(self.d_cutoff, d)
            velocity = alpha_d * velocity + (1.0 - alpha_d) * self.prev_velocity[step]

            cutoff = self.min_cutoff + self.beta * np.abs(velocity)
            alpha = self._alpha(cutoff, d)
            self.prev[step] = alpha * points[step] + (1.0 - alpha) * self.prev[step]
            self.prev_velocity[step] = velocity
            self.prev_time[step] = timestamp_sec

        return self.prev.copy()
