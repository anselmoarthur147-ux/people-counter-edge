from people_counter.counter import Direction, LineCounter
from people_counter.tracker import Track


def track(track_id: int, foot_x: float, foot_y: float) -> Track:
    return Track(track_id, (foot_x - 10, foot_y - 40, foot_x + 10, foot_y))


def walk(counter: LineCounter, track_id: int, points: list[tuple[float, float]]):
    events = []
    for x, y in points:
        events += counter.update([track(track_id, x, y)])
    return events


def horizontal(**kwargs) -> LineCounter:
    return LineCounter((0, 100), (200, 100), inside="right", **kwargs)


def test_crossing_to_inside_is_entry():
    events = walk(horizontal(), 1, [(100, 50), (100, 80), (100, 120), (100, 150)])
    assert [e.direction for e in events] == [Direction.ENTRY]


def test_crossing_to_outside_is_exit():
    events = walk(horizontal(), 1, [(100, 150), (100, 120), (100, 80), (100, 50)])
    assert [e.direction for e in events] == [Direction.EXIT]


def test_inside_left_inverts_direction():
    counter = LineCounter((0, 100), (200, 100), inside="left")
    events = walk(counter, 1, [(100, 50), (100, 150)])
    assert [e.direction for e in events] == [Direction.EXIT]


def test_jitter_on_the_line_counts_once():
    points = [(100, 50), (100, 97), (100, 104), (100, 96), (100, 105), (100, 130)]
    events = walk(horizontal(hysteresis_px=8), 1, points)
    assert len(events) == 1


def test_going_back_and_forth_counts_each_real_crossing():
    events = walk(horizontal(), 1, [(100, 50), (100, 150), (100, 50), (100, 150)])
    assert [e.direction for e in events] == [Direction.ENTRY, Direction.EXIT, Direction.ENTRY]


def test_crossing_outside_the_segment_is_ignored():
    assert walk(horizontal(), 1, [(300, 50), (300, 150)]) == []


def test_track_that_never_crosses_is_not_counted():
    assert walk(horizontal(), 1, [(20, 50), (100, 60), (180, 40)]) == []


def test_two_people_are_counted_independently():
    counter = horizontal()
    counter.update([track(1, 50, 50), track(2, 150, 150)])
    events = counter.update([track(1, 50, 150), track(2, 150, 50)])
    assert {(e.track_id, e.direction) for e in events} == {
        (1, Direction.ENTRY),
        (2, Direction.EXIT),
    }


def test_vertical_line():
    counter = LineCounter((100, 0), (100, 200), inside="right")
    events = walk(counter, 1, [(150, 100), (50, 100)])
    assert [e.direction for e in events] == [Direction.ENTRY]


def test_stale_tracks_are_forgotten():
    counter = horizontal(forget_after_frames=5)
    counter.update([track(1, 100, 50)])
    assert counter.active_tracks == 1
    for _ in range(10):
        counter.update([])
    assert counter.active_tracks == 0
