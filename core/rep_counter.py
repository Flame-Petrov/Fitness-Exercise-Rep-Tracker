import time


class RepCounter:
    TOP = "top"
    DESCENDING = "descending"
    BOTTOM = "bottom"
    ASCENDING = "ascending"

    def __init__(self, top_threshold=155.0, bottom_threshold=110.0):
        self.state = self.TOP
        self.reps = 0

        self.top_threshold = top_threshold
        self.bottom_threshold = bottom_threshold

        self.current_rep = None

    def _resolve_timestamp(self, timestamp_sec=None):
        if timestamp_sec is None:
            return time.perf_counter()
        return float(timestamp_sec)

    def _start_rep(self, frame_features, timestamp_sec=None):
        now = self._resolve_timestamp(timestamp_sec)
        self.current_rep = {
            "start_time": now,
            "bottom_time": None,
            "end_time": None,
            "min_rep_angle": frame_features.get("rep_angle"),
            "max_secondary_angle": frame_features.get("secondary_angle"),
            "top_rep_angle": None,
            "had_low_confidence": frame_features.get("low_confidence", False),
        }

    def _update_rep_memory(self, frame_features):
        if self.current_rep is None:
            return

        rep_angle = frame_features.get("rep_angle")
        secondary_angle = frame_features.get("secondary_angle")

        if rep_angle is not None:
            if self.current_rep["min_rep_angle"] is None:
                self.current_rep["min_rep_angle"] = rep_angle
            else:
                self.current_rep["min_rep_angle"] = min(self.current_rep["min_rep_angle"], rep_angle)

        if secondary_angle is not None:
            if self.current_rep["max_secondary_angle"] is None:
                self.current_rep["max_secondary_angle"] = secondary_angle
            else:
                self.current_rep["max_secondary_angle"] = max(self.current_rep["max_secondary_angle"], secondary_angle)

        if self.state == self.ASCENDING:
            self.current_rep["top_rep_angle"] = rep_angle

        if frame_features.get("low_confidence", False):
            self.current_rep["had_low_confidence"] = True

    def at_start_position(self, frame_features) -> bool:
        """Standing up / arms extended: where a rep may begin."""
        rep_angle = frame_features.get("rep_angle")
        return rep_angle is not None and rep_angle >= self.top_threshold

    def abort_rep(self):
        """Drops a rep in progress without counting it (e.g. the body left the frame)."""
        self.state = self.TOP
        self.current_rep = None

    def update(self, frame_features, timestamp_sec=None):
        rep_angle = frame_features.get("rep_angle")
        result = {"rep_completed": False, "rep_memory": None}

        if rep_angle is None:
            return result

        now = self._resolve_timestamp(timestamp_sec)

        if self.state == self.TOP:
            if rep_angle < self.top_threshold:
                self.state = self.DESCENDING
                self._start_rep(frame_features, now)

        elif self.state == self.DESCENDING:
            self._update_rep_memory(frame_features)
            if rep_angle <= self.bottom_threshold:
                self.state = self.BOTTOM
                if self.current_rep is not None:
                    self.current_rep["bottom_time"] = now

        elif self.state == self.BOTTOM:
            self._update_rep_memory(frame_features)
            if rep_angle > self.bottom_threshold:
                self.state = self.ASCENDING

        elif self.state == self.ASCENDING:
            self._update_rep_memory(frame_features)
            if rep_angle >= self.top_threshold:
                self.state = self.TOP
                if self.current_rep is not None:
                    self.current_rep["end_time"] = now

                self.reps += 1
                result["rep_completed"] = True
                result["rep_memory"] = self.current_rep
                self.current_rep = None

        return result
