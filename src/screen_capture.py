import time
import numpy as np
from dataclasses import dataclass
from typing import Optional


@dataclass
class CaptureRegion:
    x: int
    y: int
    width: int
    height: int


class ScreenCapture:

    def __init__(self, region: Optional[CaptureRegion] = None):
        self.region = region
        self._last_frame: Optional[np.ndarray] = None
        self._last_capture_time: float = 0.0
        self._transition_threshold: float = 0.7
        self._is_transitioning: bool = False
        self._transition_start_time: float = 0.0
        self._min_transition_duration: float = 0.1

    def capture(self) -> Optional[np.ndarray]:
        try:
            import mss
            import mss.tools
        except ImportError:
            return None

        try:
            with mss.mss() as sct:
                if self.region:
                    monitor = {
                        "top": self.region.y,
                        "left": self.region.x,
                        "width": self.region.width,
                        "height": self.region.height
                    }
                else:
                    monitor = sct.monitors[0]

                screenshot = sct.grab(monitor)
                img = np.array(screenshot)
                
                if img.shape[2] == 4:
                    img = img[:, :, :3][:, :, ::-1]
                
                self._last_capture_time = time.perf_counter()
                return img

        except Exception:
            return None

    def detect_transition(self, current_frame: np.ndarray) -> bool:
        if self._last_frame is None:
            self._last_frame = current_frame
            return False

        if current_frame.shape != self._last_frame.shape:
            self._last_frame = current_frame
            return True

        diff = np.abs(current_frame.astype(float) - self._last_frame.astype(float))
        diff_ratio = np.mean(diff) / 255.0

        if diff_ratio > self._transition_threshold:
            if not self._is_transitioning:
                self._is_transitioning = True
                self._transition_start_time = time.perf_counter()
        else:
            if self._is_transitioning:
                if time.perf_counter() - self._transition_start_time > self._min_transition_duration:
                    self._is_transitioning = False

        self._last_frame = current_frame
        return self._is_transitioning

    def is_transitioning(self) -> bool:
        return self._is_transitioning

    def reset(self):
        self._last_frame = None
        self._is_transitioning = False
        self._transition_start_time = 0.0
