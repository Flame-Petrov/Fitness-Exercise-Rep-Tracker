"""Base class for the five Studio steps."""
from typing import Optional, Tuple

import numpy as np

from ui.overlay import draw_pose


class Step:
    number = 0
    dock: Optional[str] = None      # None | "trim" | "mark" | "test": which timeline the step shows
    plays_clip = True               # False for step 1/2, which show the camera / raw recording

    def __init__(self, studio):
        self.studio = studio

    @property
    def state(self):
        return self.studio.state

    # lifecycle
    def enter(self):
        pass

    def leave(self):
        pass

    def build_panel(self, parent):
        pass

    def tick(self):
        """Called every UI poll (~30 ms) while the step is current."""

    # navigation
    def can_next(self) -> Tuple[bool, str]:
        return True, ""

    def next(self):
        self.studio.go_to(self.number + 1)

    # input
    def on_key(self, event) -> bool:
        return False

    # display
    def render(self, frame_index: int):
        """Default: the clip frame with the analysed skeleton."""
        cache = self.studio.timeline_cache()
        frame = cache.get(frame_index) if cache else None
        state = self.state
        if frame is None:
            return
        scale = cache.scale

        def draw(img, k):
            if state.kpts is not None and frame_index < len(state.kpts) and state.visible[frame_index].any():
                draw_pose(img, state.kpts[frame_index] * scale * k, state.conf[frame_index], "custom",
                          visible=state.visible[frame_index])

        self.studio.view.show(frame, draw)

    def on_state_changed(self):
        """Marks / trim / joints changed (or undo / redo)."""
