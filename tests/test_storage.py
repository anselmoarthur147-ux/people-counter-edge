from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from people_counter.counter import Direction
from people_counter.storage import CountRow, bucket_of

T0 = 1_800_000_000


def test_events_in_the_same_minute_share_a_bucket(storage):
    storage.add_event("cam", Direction.ENTRY, T0 + 1)
    storage.add_event("cam", Direction.ENTRY, T0 + 30)
    storage.add_event("cam", Direction.EXIT, T0 + 59)
    storage.add_event("cam", Direction.ENTRY, T0 + 60)
    assert storage.series("cam", T0, T0 + 120, 60) == [
        CountRow("cam", T0, 2, 1),
        CountRow("cam", T0 + 60, 1, 0),
    ]


def test_totals_and_occupancy(storage):
    for _ in range(5):
        storage.add_event("cam", Direction.ENTRY, T0)
    for _ in range(2):
        storage.add_event("cam", Direction.EXIT, T0 + 61)
    totals = storage.totals("cam", T0, T0 + 3600)
    assert (totals.entries, totals.exits, totals.occupancy) == (5, 2, 3)


def test_occupancy_never_negative(storage):
    storage.add_event("cam", Direction.EXIT, T0)
    assert storage.totals("cam", T0, T0 + 60).occupancy == 0


def test_cameras_are_isolated(storage):
    storage.add_event("a", Direction.ENTRY, T0)
    storage.add_event("b", Direction.ENTRY, T0)
    assert storage.totals("a", T0, T0 + 60).entries == 1


def test_hourly_series_groups_minutes(storage):
    hour = T0 // 3600 * 3600
    storage.add_event("cam", Direction.ENTRY, hour + 60)
    storage.add_event("cam", Direction.ENTRY, hour + 1800)
    storage.add_event("cam", Direction.EXIT, hour + 3600)
    assert storage.series("cam", hour, hour + 7200, 3600) == [
        CountRow("cam", hour, 2, 0),
        CountRow("cam", hour + 3600, 0, 1),
    ]


def test_series_rejects_bad_granularity(storage):
    with pytest.raises(ValueError):
        storage.series("cam", T0, T0 + 60, 45)


def test_totals_today_uses_local_day(storage):
    tz = ZoneInfo("America/Fortaleza")
    yesterday = datetime(2026, 11, 27, 23, 50, tzinfo=tz)
    today = datetime(2026, 11, 28, 0, 10, tzinfo=tz)
    storage.add_event("cam", Direction.ENTRY, yesterday.timestamp())
    storage.add_event("cam", Direction.ENTRY, today.timestamp())
    assert storage.totals_today("cam", now=datetime(2026, 11, 28, 9, 0, tzinfo=tz)).entries == 1


def test_pending_only_returns_closed_minutes(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    storage.add_event("cam", Direction.ENTRY, T0 + 60)
    assert storage.pending(before=T0 + 90) == [CountRow("cam", T0, 1, 0)]


def test_mark_synced_and_late_event_reopens_bucket(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    rows = storage.pending(before=T0 + 120)
    storage.mark_synced(rows)
    assert storage.pending(before=T0 + 120) == []
    storage.add_event("cam", Direction.EXIT, T0 + 5)
    assert storage.pending(before=T0 + 120) == [CountRow("cam", T0, 1, 1)]


def test_mark_synced_skips_rows_that_changed(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    stale = storage.pending(before=T0 + 120)
    storage.add_event("cam", Direction.ENTRY, T0 + 1)
    storage.mark_synced(stale)
    assert storage.pending(before=T0 + 120) == [CountRow("cam", T0, 2, 0)]


def test_purge_removes_old_rows(storage):
    storage.add_event("cam", Direction.ENTRY, T0)
    storage.add_event("cam", Direction.ENTRY, T0 + 600)
    assert storage.purge(older_than=T0 + 300) == 1
    assert storage.totals("cam", 0, T0 + 3600).entries == 1


def test_schema_stores_only_numbers(storage):
    columns = {r[1] for r in storage._conn.execute("PRAGMA table_info(counts)")}
    assert columns == {"camera_id", "bucket_start", "entries", "exits", "synced"}


def test_bucket_of():
    assert bucket_of(T0 + 59.9) == T0
