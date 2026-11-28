from __future__ import annotations

import logging
import threading
import time
from typing import Protocol

from people_counter.storage import CountRow, CountStorage

log = logging.getLogger(__name__)

_PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS people_counts (
    camera_id    TEXT        NOT NULL,
    bucket_start TIMESTAMPTZ NOT NULL,
    entries      INTEGER     NOT NULL,
    exits        INTEGER     NOT NULL,
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (camera_id, bucket_start)
)
"""

_PG_UPSERT = """
INSERT INTO people_counts (camera_id, bucket_start, entries, exits)
VALUES (%s, to_timestamp(%s), %s, %s)
ON CONFLICT (camera_id, bucket_start)
DO UPDATE SET entries = EXCLUDED.entries, exits = EXCLUDED.exits, received_at = now()
"""


_BATCH = 500


class CloudSink(Protocol):
    def push(self, rows: list[CountRow]) -> None: ...


class PostgresSink:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._schema_ready = False

    def push(self, rows: list[CountRow]) -> None:
        import psycopg

        with psycopg.connect(self._dsn, connect_timeout=10) as conn:
            if not self._schema_ready:
                conn.execute(_PG_SCHEMA)
                self._schema_ready = True
            with conn.cursor() as cur:
                cur.executemany(
                    _PG_UPSERT, [(r.camera_id, r.bucket_start, r.entries, r.exits) for r in rows]
                )


class SyncWorker:
    def __init__(
        self,
        storage: CountStorage,
        sink: CloudSink | None,
        interval_s: float = 60.0,
        retention_days: int = 90,
    ) -> None:
        self._storage, self._sink = storage, sink
        self._interval = interval_s
        self._retention_s = retention_days * 86400
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_success: float | None = None
        self.last_error: str | None = None

    def sync_once(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        sent = 0
        while self._sink is not None:
            rows = self._storage.pending(before=now, limit=_BATCH)
            if not rows:
                break
            self._sink.push(rows)
            self._storage.mark_synced(rows)
            sent += len(rows)
            if len(rows) < _BATCH:
                break
        self._storage.purge(older_than=now - self._retention_s)
        self.last_success, self.last_error = now, None
        return sent

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                sent = self.sync_once()
                if sent:
                    log.info("Sincronização: %d minuto(s) enviados", sent)
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                log.warning("Sincronização falhou, nova tentativa no próximo ciclo: %s", exc)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="cloud-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=15)
