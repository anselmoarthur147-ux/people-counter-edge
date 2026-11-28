import time

import numpy as np

from people_counter.capture import FileSource, RtspSource, open_source
from people_counter.config import CameraConfig


def cfg(**kwargs) -> CameraConfig:
    base = dict(source="rtsp://cam/stream", reconnect_delay_s=0.01, max_reconnect_delay_s=0.02)
    return CameraConfig(**{**base, **kwargs})


def frame(value: int) -> np.ndarray:
    return np.full((4, 4, 3), value, np.uint8)


def test_open_source_picks_by_scheme():
    assert isinstance(open_source(cfg()), RtspSource)
    assert isinstance(open_source(cfg(source="video.mp4")), FileSource)


def test_reconnects_after_stream_failure():
    attempts = []

    def factory():
        attempts.append(1)
        if len(attempts) == 1:
            yield frame(1)
            raise ConnectionError("câmera caiu")
        while True:
            yield frame(2)
            time.sleep(0.005)

    source = RtspSource(cfg(), frame_iter_factory=factory)
    source.start()
    try:
        deadline = time.time() + 3
        seen = set()
        while time.time() < deadline and 2 not in seen:
            f = source.read(timeout=0.2)
            if f is not None:
                seen.add(int(f.image[0, 0, 0]))
        assert 2 in seen
        assert source.reconnects >= 1
        assert source.connected
    finally:
        source.stop()
    assert source.finished


def test_slow_consumer_gets_latest_frame_not_a_backlog():
    def factory():
        for i in range(50):
            yield frame(i)
            time.sleep(0.002)
        while True:
            time.sleep(0.05)
            yield frame(50)

    source = RtspSource(cfg(), frame_iter_factory=factory)
    source.start()
    try:
        first = source.read(timeout=1)
        time.sleep(0.2)
        second = source.read(timeout=1)
        assert first is not None and second is not None
        assert second.index - first.index > 10
    finally:
        source.stop()


def test_read_times_out_when_camera_is_silent():
    def factory():
        time.sleep(0.5)
        yield frame(0)

    source = RtspSource(cfg(), frame_iter_factory=factory)
    source.start()
    try:
        assert source.read(timeout=0.05) is None
    finally:
        source.stop()


def test_same_frame_is_not_delivered_twice():
    def factory():
        yield frame(7)
        time.sleep(1)

    source = RtspSource(cfg(), frame_iter_factory=factory)
    source.start()
    try:
        assert source.read(timeout=0.5) is not None
        assert source.read(timeout=0.05) is None
    finally:
        source.stop()


def test_camera_password_never_reaches_the_log(caplog):
    url = "rtsp://admin:s3nha@10.0.0.5:554/stream"

    def factory():
        raise ConnectionError(f"Connection refused: '{url}'")
        yield

    source = RtspSource(cfg(source=url), frame_iter_factory=factory)
    with caplog.at_level("INFO"):
        source.start()
        time.sleep(0.1)
        source.stop()
    assert "Connection refused" in caplog.text
    assert "s3nha" not in caplog.text
