from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class RuntimeStatus:
    started_at: float = field(default_factory=time.time)
    camera_connected: bool = False
    frames_processed: int = 0
    last_frame_at: float | None = None
    fps: float = 0.0
    inference_ms: float = 0.0
    people_in_view: int = 0
