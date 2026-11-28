from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from people_counter.counter import Direction

BUCKET_SECONDS = 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS counts (
    camera_id    TEXT    NOT NULL,
    bucket_start INTEGER NOT NULL,
    entries      INTEGER NOT NULL DEFAULT 0,
    exits        INTEGER NOT NULL DEFAULT 0,
    synced       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (camera_id, bucket_start)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_counts_pending ON counts (synced, bucket_start);
"""


@dataclass(frozen=True)
class CountRow:
    camera_id: str
    bucket_start: int
    entries: int
    exits: int


@dataclass(frozen=True)
class Totals:
    entries: int
    exits: int

    @property
    def occupancy(self) -> int:
        return max(0, self.entries - self.exits)


def bucket_of(timestamp: float) -> int:
    return int(timestamp) // BUCKET_SECONDS * BUCKET_SECONDS


class CountStorage:
    def __init__(self, path: str | Path, timezone: str = "America/Fortaleza") -> None:
        self._tz = ZoneInfo(timezone)
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            # WAL: a API lê enquanto o pipeline escreve
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def add_event(self, camera_id: str, direction: Direction, timestamp: float) -> None:
        column = "entries" if direction is Direction.ENTRY else "exits"
        with self._lock:
            self._conn.execute(
                f"""
                INSERT INTO counts (camera_id, bucket_start, {column}) VALUES (?, ?, 1)
                ON CONFLICT (camera_id, bucket_start)
                DO UPDATE SET {column} = {column} + 1, synced = 0
                """,
                (camera_id, bucket_of(timestamp)),
            )
            self._conn.commit()

    def totals(self, camera_id: str, start: float, end: float) -> Totals:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COALESCE(SUM(entries), 0), COALESCE(SUM(exits), 0) FROM counts
                WHERE camera_id = ? AND bucket_start >= ? AND bucket_start < ?
                """,
                (camera_id, int(start), int(end)),
            ).fetchone()
        return Totals(int(row[0]), int(row[1]))

    def totals_today(self, camera_id: str, now: datetime | None = None) -> Totals:
        now = now.astimezone(self._tz) if now else datetime.now(self._tz)
        start = datetime.combine(now.date(), time.min, tzinfo=self._tz)
        return self.totals(camera_id, start.timestamp(), (start + timedelta(days=1)).timestamp())

    def series(
        self, camera_id: str, start: float, end: float, granularity_s: int = 3600
    ) -> list[CountRow]:
        if granularity_s < BUCKET_SECONDS or granularity_s % BUCKET_SECONDS:
            raise ValueError("granularidade deve ser múltipla de 60 segundos")
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT bucket_start / :g * :g AS slot, SUM(entries), SUM(exits) FROM counts
                WHERE camera_id = :cam AND bucket_start >= :start AND bucket_start < :end
                GROUP BY slot ORDER BY slot
                """,
                {"g": granularity_s, "cam": camera_id, "start": int(start), "end": int(end)},
            ).fetchall()
        return [CountRow(camera_id, int(r[0]), int(r[1]), int(r[2])) for r in rows]

    def pending(self, before: float, limit: int = 500) -> list[CountRow]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT camera_id, bucket_start, entries, exits FROM counts
                WHERE synced = 0 AND bucket_start < ? ORDER BY bucket_start LIMIT ?
                """,
                (bucket_of(before), limit),
            ).fetchall()
        return [CountRow(*r) for r in rows]

    def mark_synced(self, rows: list[CountRow]) -> None:
        with self._lock:
            self._conn.executemany(
                """
                UPDATE counts SET synced = 1
                WHERE camera_id = ? AND bucket_start = ? AND entries = ? AND exits = ?
                """,
                [(r.camera_id, r.bucket_start, r.entries, r.exits) for r in rows],
            )
            self._conn.commit()

    def purge(self, older_than: float) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM counts WHERE bucket_start < ?", (int(older_than),)
            )
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()
