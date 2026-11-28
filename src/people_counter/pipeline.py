from __future__ import annotations

import logging
import threading
import time

from people_counter.capture import FrameSource
from people_counter.config import AppConfig
from people_counter.counter import Direction, LineCounter
from people_counter.debug import DebugVideoWriter
from people_counter.detector import Detector
from people_counter.status import RuntimeStatus
from people_counter.storage import CountStorage
from people_counter.tracker import PersonTracker

log = logging.getLogger(__name__)

_EMA = 0.1


class Pipeline:
    def __init__(
        self,
        cfg: AppConfig,
        source: FrameSource,
        detector: Detector,
        tracker: PersonTracker,
        storage: CountStorage,
        status: RuntimeStatus | None = None,
        debug_writer: DebugVideoWriter | None = None,
    ) -> None:
        self._cfg = cfg
        self._source, self._detector, self._tracker = source, detector, tracker
        self._storage = storage
        self.status = status or RuntimeStatus()
        self._debug = debug_writer
        self._counter: LineCounter | None = None
        self._line_px: tuple[tuple[float, float], tuple[float, float]] | None = None
        self.entries = 0
        self.exits = 0

    def _ensure_counter(self, width: int, height: int) -> LineCounter:
        if self._counter is None:
            (ax, ay), (bx, by) = self._cfg.counting.line
            self._line_px = ((ax * width, ay * height), (bx * width, by * height))
            self._counter = LineCounter(
                *self._line_px,
                inside=self._cfg.counting.inside,
                hysteresis_px=self._cfg.counting.hysteresis_px,
            )
        return self._counter

    def run(self, stop: threading.Event | None = None, max_frames: int | None = None) -> None:
        stop = stop or threading.Event()
        camera_id = self._cfg.camera.id
        self._source.start()
        last_tick = time.perf_counter()
        try:
            while not stop.is_set() and not self._source.finished:
                frame = self._source.read(timeout=1.0)
                self.status.camera_connected = self._source.connected
                if frame is None:
                    continue

                started = time.perf_counter()
                detections = self._detector.detect(frame.image)
                inference_ms = (time.perf_counter() - started) * 1000
                tracks = self._tracker.update(detections)

                height, width = frame.image.shape[:2]
                for event in self._ensure_counter(width, height).update(tracks):
                    self._storage.add_event(camera_id, event.direction, frame.timestamp)
                    if event.direction is Direction.ENTRY:
                        self.entries += 1
                    else:
                        self.exits += 1
                    log.info(
                        "%s | entradas=%d saídas=%d",
                        event.direction.value,
                        self.entries,
                        self.exits,
                    )

                if self._debug is not None and self._line_px is not None:
                    self._debug.write(frame.image, tracks, self._line_px, self.entries, self.exits)

                now = time.perf_counter()
                self._update_status(len(tracks), inference_ms, now - last_tick, frame.timestamp)
                last_tick = now
                if max_frames is not None and self.status.frames_processed >= max_frames:
                    break
        finally:
            self._source.stop()
            self.status.camera_connected = False
            if self._debug is not None:
                self._debug.close()

    def _update_status(self, people: int, inference_ms: float, elapsed: float, ts: float) -> None:
        s = self.status
        instant_fps = 1.0 / elapsed if elapsed > 0 else 0.0
        first = s.frames_processed == 0
        s.fps = instant_fps if first else (1 - _EMA) * s.fps + _EMA * instant_fps
        s.inference_ms = (
            inference_ms if first else (1 - _EMA) * s.inference_ms + _EMA * inference_ms
        )
        s.frames_processed += 1
        s.last_frame_at = ts
        s.people_in_view = people
