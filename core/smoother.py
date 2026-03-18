class ExponentialSmoother:
    def __init__(self, alpha=0.4):
        self.alpha = alpha
        self.prev = None

    def reset(self):
        self.prev = None

    def update(self, points):
        if self.prev is None:
            self.prev = points.copy()
            return points

        smoothed = self.alpha * points + (1.0 - self.alpha) * self.prev
        self.prev = smoothed.copy()
        return smoothed
