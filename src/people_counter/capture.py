from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol

import av
import numpy as np

from people_counter.config import CameraConfig, mask_credentials

log = logging.getLogger(__name__)

LIVE_SCHEMES = ("rtsp://", "rtsps://", "rtmp://", "http://", "https://")


@dataclass(frozen=True)
class Frame:
    image: np.ndarray
    index: int
    timestamp: float


class FrameSource(Protocol):
    connected: bool
    finished: bool

    def start(self) -> None: ...
    def read(self, timeout: float = 1.0) -> Frame | None: ...
    def stop(self) -> None: ...


def _decode(
    url: str, options: dict[str, str], timeout: tuple[float, float]
) -> Iterator[np.ndarray]:
    with av.open(url, options=options, timeout=timeout) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        for frame in container.decode(stream):
            yield frame.to_ndarray(format="bgr24")


class RtspSource:
    def __init__(
        self,
        cfg: CameraConfig,
        frame_iter_factory: Callable[[], Iterator[np.ndarray]] | None = None,
    ) -> None:
        self._cfg = cfg
        options = {"rtsp_transport": cfg.transport} if cfg.source.startswith("rtsp") else {}
        self._factory = frame_iter_factory or (
            lambda: _decode(cfg.source, options, (cfg.open_timeout_s, cfg.read_timeout_s))
        )
        self._cond = threading.Condition()
        self._latest: Frame | None = None
        self._last_read_index = -1
        self._count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected = False
        self.finished = False
        self.reconnects = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="rtsp-capture", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        delay = self._cfg.reconnect_delay_s
        safe_url = mask_credentials(self._cfg.source)
        while not self._stop.is_set():
            try:
                for image in self._factory():
                    if self._stop.is_set():
                        break
                    if not self.connected:
                        log.info("Câmera conectada: %s", safe_url)
                    self.connected = True
                    delay = self._cfg.reconnect_delay_s
                    self._publish(image)
                else:
                    log.warning("Stream encerrado pela câmera: %s", safe_url)
            except Exception as exc:  # noqa: BLE001
                log.warning("Falha no stream %s: %s", safe_url, mask_credentials(str(exc)))
            self.connected = False
            if self._stop.is_set():
                break
            self.reconnects += 1
            log.info("Nova tentativa de conexão em %.1fs", delay)
            self._stop.wait(delay)
            delay = min(delay * 2, self._cfg.max_reconnect_delay_s)
        self.finished = True

    def _publish(self, image: np.ndarray) -> None:
        with self._cond:
            self._latest = Frame(image=image, index=self._count, timestamp=time.time())
            self._count += 1
            self._cond.notify_all()

    def read(self, timeout: float = 1.0) -> Frame | None:
        with self._cond:
            fresh = self._cond.wait_for(
                lambda: self._latest is not None and self._latest.index > self._last_read_index,
                timeout=timeout,
            )
            if not fresh or self._latest is None:
                return None
            self._last_read_index = self._latest.index
            return self._latest

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self._cfg.read_timeout_s + 2)


class FileSource:
    def __init__(self, path: str) -> None:
        self._path = path
        self._iter: Iterator[np.ndarray] | None = None
        self._count = 0
        self.connected = False
        self.finished = False

    def start(self) -> None:
        self._iter = _decode(self._path, {}, (10.0, 10.0))
        self.connected = True

    def read(self, timeout: float = 1.0) -> Frame | None:
        if self._iter is None or self.finished:
            return None
        try:
            image = next(self._iter)
        except StopIteration:
            self.finished = True
            self.connected = False
            return None
        frame = Frame(image=image, index=self._count, timestamp=time.time())
        self._count += 1
        return frame

    def stop(self) -> None:
        if self._iter is not None:
            self._iter.close()
        self.finished = True
        self.connected = False


def open_source(cfg: CameraConfig) -> FrameSource:
    if cfg.source.lower().startswith(LIVE_SCHEMES):
        return RtspSource(cfg)
    return FileSource(cfg.source)
