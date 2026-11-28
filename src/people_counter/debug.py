from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from people_counter.tracker import Track


def pixelate(image: np.ndarray, box: tuple[float, float, float, float], blocks: int = 8) -> None:
    h, w = image.shape[:2]
    x1, y1 = max(0, int(box[0])), max(0, int(box[1]))
    x2, y2 = min(w, int(box[2])), min(h, int(box[3]))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return
    roi = image[y1:y2, x1:x2]
    small = cv2.resize(roi, (blocks, blocks * 2), interpolation=cv2.INTER_AREA)
    image[y1:y2, x1:x2] = cv2.resize(small, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST)


class DebugVideoWriter:
    def __init__(self, path: str | Path, fps: float = 15.0) -> None:
        self._path, self._fps = str(path), fps
        self._writer: cv2.VideoWriter | None = None

    def write(
        self,
        image: np.ndarray,
        tracks: list[Track],
        line: tuple[tuple[float, float], tuple[float, float]],
        entries: int,
        exits: int,
    ) -> None:
        frame = image.copy()
        for track in tracks:
            pixelate(frame, track.box)
            x1, y1, x2, y2 = (int(v) for v in track.box)
            cv2.rectangle(frame, (x1, y1), (x2, y2), (60, 200, 60), 2)
            fx, fy = (int(v) for v in track.foot)
            cv2.circle(frame, (fx, fy), 4, (0, 220, 255), -1)
        (ax, ay), (bx, by) = line
        cv2.line(frame, (int(ax), int(ay)), (int(bx), int(by)), (0, 0, 255), 2)
        label = f"entradas {entries}  saidas {exits}"
        cv2.putText(frame, label, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4)
        cv2.putText(frame, label, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        if self._writer is None:
            h, w = frame.shape[:2]
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            self._writer = cv2.VideoWriter(self._path, fourcc, self._fps, (w, h))
        self._writer.write(frame)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()
