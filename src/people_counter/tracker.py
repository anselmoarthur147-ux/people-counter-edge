from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import supervision as sv
from trackers import ByteTrackTracker

from people_counter.config import TrackerConfig
from people_counter.detector import Detections


@dataclass(frozen=True)
class Track:
    track_id: int
    box: tuple[float, float, float, float]

    @property
    def foot(self) -> tuple[float, float]:
        x1, _, x2, y2 = self.box
        return ((x1 + x2) / 2, y2)


class PersonTracker:
    def __init__(self, cfg: TrackerConfig, frame_rate: float = 15.0) -> None:
        self._tracker = ByteTrackTracker(
            frame_rate=frame_rate,
            lost_track_buffer=cfg.lost_buffer_frames,
            track_activation_threshold=cfg.activation_conf,
            high_conf_det_threshold=cfg.high_conf,
            minimum_consecutive_frames=cfg.min_consecutive_frames,
            minimum_iou_threshold=cfg.min_iou,
        )

    def update(self, detections: Detections) -> list[Track]:
        if len(detections) == 0:
            self._tracker.update(sv.Detections.empty())
            return []
        tracked = self._tracker.update(
            sv.Detections(
                xyxy=detections.boxes.astype(np.float32),
                confidence=detections.scores.astype(np.float32),
                class_id=np.zeros(len(detections), dtype=int),
            )
        )
        if tracked.tracker_id is None:
            return []
        return [
            Track(int(track_id), tuple(float(v) for v in box))
            for box, track_id in zip(tracked.xyxy, tracked.tracker_id, strict=True)
            if track_id >= 0  # -1 = ainda não confirmada
        ]
