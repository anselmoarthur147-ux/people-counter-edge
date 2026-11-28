import numpy as np

from people_counter.config import TrackerConfig
from people_counter.detector import Detections
from people_counter.tracker import PersonTracker, Track


def dets(*boxes, score=0.9):
    return Detections(np.array(boxes, np.float32), np.full(len(boxes), score, np.float32))


def test_foot_is_bottom_center():
    assert Track(1, (10, 20, 50, 120)).foot == (30, 120)


def test_ids_are_stable_while_people_move():
    tracker = PersonTracker(TrackerConfig())
    ids_per_frame = []
    for i in range(12):
        tracks = tracker.update(
            dets((10 + 6 * i, 50, 70 + 6 * i, 210), (400 - 6 * i, 60, 460 - 6 * i, 220))
        )
        ids_per_frame.append(sorted(t.track_id for t in tracks))
    confirmed = [ids for ids in ids_per_frame if len(ids) == 2]
    assert confirmed, "as duas pessoas deveriam ter sido confirmadas"
    assert all(ids == confirmed[0] for ids in confirmed)


def test_track_survives_a_few_missed_detections():
    tracker = PersonTracker(TrackerConfig())
    for i in range(6):
        before = tracker.update(dets((100 + 4 * i, 50, 160 + 4 * i, 210)))
    for _ in range(3):
        tracker.update(Detections.empty())
    after = tracker.update(dets((136, 50, 196, 210)))
    assert [t.track_id for t in after] == [t.track_id for t in before]


def test_weak_detection_alone_does_not_create_a_track():
    tracker = PersonTracker(TrackerConfig())
    for _ in range(6):
        tracks = tracker.update(dets((100, 50, 160, 210), score=0.2))
    assert tracks == []
