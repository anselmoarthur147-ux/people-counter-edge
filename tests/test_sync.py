import os
import time

import pytest

from people_counter.counter import Direction
from people_counter.storage import CountRow
from people_counter.sync import PostgresSink, SyncWorker

T0 = 1_800_000_000


class MemorySink:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, int], CountRow] = {}
        self.fail = False

    def push(self, rows: list[CountRow]) -> None:
        if self.fail:
            raise ConnectionError("sem internet")
        for row in rows:
            self.rows[(row.camera_id, row.bucket_start)] = row


def test_sends_closed_minutes_and_marks_them(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    storage.add_event("cam", Direction.ENTRY, T0 + 60)
    sink = MemorySink()
    worker = SyncWorker(storage, sink)
    assert worker.sync_once(now=T0 + 90) == 1
    assert list(sink.rows.values()) == [CountRow("cam", T0, 1, 0)]
    assert worker.sync_once(now=T0 + 90) == 0


def test_offline_keeps_data_and_sends_later(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    sink = MemorySink()
    sink.fail = True
    worker = SyncWorker(storage, sink)
    with pytest.raises(ConnectionError):
        worker.sync_once(now=T0 + 120)
    assert storage.pending(before=T0 + 120) != []

    sink.fail = False
    storage.add_event("cam", Direction.EXIT, T0 + 60)
    assert worker.sync_once(now=T0 + 180) == 2
    assert storage.pending(before=T0 + 180) == []


def test_resend_is_idempotent(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    sink = MemorySink()
    worker = SyncWorker(storage, sink)
    worker.sync_once(now=T0 + 120)
    storage.add_event("cam", Direction.ENTRY, T0 + 1)
    worker.sync_once(now=T0 + 120)
    assert list(sink.rows.values()) == [CountRow("cam", T0, 2, 0)]


def test_large_backlog_is_sent_in_batches(storage):
    for i in range(1200):
        storage.add_event("cam", Direction.ENTRY, T0 + 60 * i)
    sink = MemorySink()
    assert SyncWorker(storage, sink).sync_once(now=T0 + 60 * 1300) == 1200
    assert len(sink.rows) == 1200


def test_retention_is_applied_even_without_cloud(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    storage.add_event("cam", Direction.ENTRY, T0 + 10 * 86400)
    SyncWorker(storage, sink=None, retention_days=5).sync_once(now=T0 + 10 * 86400 + 120)
    assert storage.totals("cam", 0, T0 + 20 * 86400).entries == 1


def test_background_thread_survives_sink_failure(storage):
    storage.add_event("cam", Direction.ENTRY, time.time() - 300)
    sink = MemorySink()
    sink.fail = True
    worker = SyncWorker(storage, sink, interval_s=0.01)
    worker.start()
    try:
        deadline = time.time() + 2
        while worker.last_error is None and time.time() < deadline:
            time.sleep(0.01)
        assert worker.last_error == "sem internet"
        sink.fail = False
        while not sink.rows and time.time() < deadline:
            time.sleep(0.01)
        assert sink.rows
    finally:
        worker.stop()


@pytest.mark.skipif(not os.environ.get("TEST_PG_DSN"), reason="defina TEST_PG_DSN para testar")
def test_postgres_sink_upserts():
    import psycopg

    dsn = os.environ["TEST_PG_DSN"]
    sink = PostgresSink(dsn)
    sink.push([CountRow("pytest-cam", T0, 1, 0)])
    sink.push([CountRow("pytest-cam", T0, 3, 2), CountRow("pytest-cam", T0 + 60, 1, 1)])
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT extract(epoch FROM bucket_start)::bigint, entries, exits FROM people_counts"
            " WHERE camera_id = 'pytest-cam' ORDER BY bucket_start"
        ).fetchall()
        conn.execute("DELETE FROM people_counts WHERE camera_id = 'pytest-cam'")
    assert rows == [(T0, 3, 2), (T0 + 60, 1, 1)]
