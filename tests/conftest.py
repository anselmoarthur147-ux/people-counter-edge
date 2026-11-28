from __future__ import annotations

import numpy as np
import pytest

from people_counter.detector import Detections
from people_counter.storage import CountStorage


class ScriptedDetector:
    def __init__(self, script: list[list[tuple[float, float, float, float]]]) -> None:
        self._script = iter(script)

    def detect(self, image: np.ndarray) -> Detections:
        boxes = next(self._script, [])
        if not boxes:
            return Detections.empty()
        return Detections(np.array(boxes, np.float32), np.full(len(boxes), 0.9, np.float32))


def walking_box(x: float, y: float = 300.0) -> tuple[float, float, float, float]:
    return (x - 30, y - 160, x + 30, y)


@pytest.fixture
def storage(tmp_path):
    store = CountStorage(tmp_path / "counts.db", timezone="America/Fortaleza")
    yield store
    store.close()
