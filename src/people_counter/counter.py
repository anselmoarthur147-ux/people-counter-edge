from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from people_counter.tracker import Track

Point = tuple[float, float]


class Direction(str, Enum):
    ENTRY = "entry"
    EXIT = "exit"


@dataclass(frozen=True)
class CrossingEvent:
    track_id: int
    direction: Direction


@dataclass
class _TrackState:
    side: int
    last_seen: int


class LineCounter:
    def __init__(
        self,
        a: Point,
        b: Point,
        inside: str = "right",
        hysteresis_px: float = 8.0,
        forget_after_frames: int = 90,
    ) -> None:
        if a == b:
            raise ValueError("os dois pontos da linha não podem ser iguais")
        self._a, self._b = a, b
        self._dx, self._dy = b[0] - a[0], b[1] - a[1]
        self._length = (self._dx**2 + self._dy**2) ** 0.5
        # y cresce pra baixo na imagem, então cross > 0 fica à direita de A->B
        self._inside_sign = 1 if inside == "right" else -1
        self._hysteresis = hysteresis_px
        self._forget_after = forget_after_frames
        self._states: dict[int, _TrackState] = {}
        self._frame = 0

    def _signed_distance(self, p: Point) -> float:
        cross = self._dx * (p[1] - self._a[1]) - self._dy * (p[0] - self._a[0])
        return self._inside_sign * cross / self._length

    def _within_segment(self, p: Point) -> bool:
        t = ((p[0] - self._a[0]) * self._dx + (p[1] - self._a[1]) * self._dy) / self._length**2
        return 0.0 <= t <= 1.0

    def update(self, tracks: Iterable[Track]) -> list[CrossingEvent]:
        self._frame += 1
        events: list[CrossingEvent] = []
        for track in tracks:
            point = track.foot
            distance = self._signed_distance(point)
            state = self._states.get(track.track_id)
            if state is not None:
                state.last_seen = self._frame
            if abs(distance) <= self._hysteresis:
                continue  # zona morta
            side = 1 if distance > 0 else -1
            if state is None:
                self._states[track.track_id] = _TrackState(side, self._frame)
                continue
            if side != state.side:
                state.side = side
                if self._within_segment(point):
                    direction = Direction.ENTRY if side > 0 else Direction.EXIT
                    events.append(CrossingEvent(track.track_id, direction))
        self._forget_stale()
        return events

    def _forget_stale(self) -> None:
        limit = self._frame - self._forget_after
        for track_id in [t for t, s in self._states.items() if s.last_seen < limit]:
            del self._states[track_id]

    @property
    def active_tracks(self) -> int:
        return len(self._states)
