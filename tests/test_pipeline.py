import numpy as np
from conftest import ScriptedDetector, walking_box

from people_counter.capture import Frame
from people_counter.config import AppConfig, TrackerConfig
from people_counter.pipeline import Pipeline
from people_counter.tracker import PersonTracker

T0 = 1_800_000_000


class ListSource:
    def __init__(self, n: int) -> None:
        self._n, self._i = n, 0
        self.connected, self.finished, self.stopped = False, False, False

    def start(self) -> None:
        self.connected = True

    def read(self, timeout: float = 1.0) -> Frame | None:
        if self._i >= self._n:
            self.finished = True
            return None
        self._i += 1
        return Frame(np.zeros((360, 640, 3), np.uint8), self._i - 1, T0 + self._i / 15)

    def stop(self) -> None:
        self.stopped = True


def make_pipeline(script, storage, **counting):
    cfg = AppConfig.model_validate(
        {
            "camera": {"id": "cam", "source": "fake"},
            "counting": {"line": [[0.5, 0.0], [0.5, 1.0]], "inside": "left", **counting},
        }
    )
    source = ListSource(len(script))
    pipeline = Pipeline(
        cfg, source, ScriptedDetector(script), PersonTracker(TrackerConfig()), storage
    )
    return pipeline, source


def test_person_walking_in_is_counted_and_stored(storage):
    script = [[walking_box(x)] for x in range(100, 560, 12)]
    pipeline, source = make_pipeline(script, storage)
    pipeline.run()

    assert (pipeline.entries, pipeline.exits) == (1, 0)
    totals = storage.totals("cam", T0 - 60, T0 + 600)
    assert (totals.entries, totals.exits) == (1, 0)
    assert source.stopped
    assert pipeline.status.frames_processed == len(script)
    assert pipeline.status.camera_connected is False


def test_two_people_in_opposite_directions(storage):
    xs = list(range(100, 560, 12))
    script = [
        [walking_box(a, 300), walking_box(b, 200)] for a, b in zip(xs, reversed(xs), strict=True)
    ]
    pipeline, _ = make_pipeline(script, storage)
    pipeline.run()
    assert (pipeline.entries, pipeline.exits) == (1, 1)


def test_person_who_turns_back_before_the_line_is_not_counted(storage):
    xs = list(range(100, 300, 12)) + list(range(300, 100, -12))
    pipeline, _ = make_pipeline([[walking_box(x)] for x in xs], storage)
    pipeline.run()
    assert (pipeline.entries, pipeline.exits) == (0, 0)


def test_max_frames_stops_early(storage):
    pipeline, _ = make_pipeline([[] for _ in range(50)], storage)
    pipeline.run(max_frames=10)
    assert pipeline.status.frames_processed == 10
