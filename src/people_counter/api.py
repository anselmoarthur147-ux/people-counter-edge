from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

from people_counter import __version__
from people_counter.status import RuntimeStatus
from people_counter.storage import CountStorage

STALE_AFTER_S = 15.0


class Health(BaseModel):
    status: str
    version: str
    camera_connected: bool
    uptime_s: float
    frames_processed: int
    last_frame_age_s: float | None
    fps: float
    inference_ms: float


class TodayCounts(BaseModel):
    camera_id: str
    entries: int
    exits: int
    occupancy: int
    people_in_view: int


class SeriesPoint(BaseModel):
    start: datetime
    entries: int
    exits: int


def create_app(
    storage: CountStorage, status: RuntimeStatus, camera_id: str, api_key: str | None = None
) -> FastAPI:
    app = FastAPI(
        title="People Counter Edge",
        version=__version__,
        description="Contagem de pessoas processada localmente. Somente dados numéricos.",
    )

    def require_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        if api_key and not (x_api_key and secrets.compare_digest(x_api_key, api_key)):
            raise HTTPException(status_code=401, detail="X-API-Key ausente ou inválida")

    @app.get("/health", response_model=Health)
    def health() -> Health:
        now = time.time()
        age = None if status.last_frame_at is None else now - status.last_frame_at
        healthy = status.camera_connected and age is not None and age < STALE_AFTER_S
        return Health(
            status="ok" if healthy else "degraded",
            version=__version__,
            camera_connected=status.camera_connected,
            uptime_s=round(now - status.started_at, 1),
            frames_processed=status.frames_processed,
            last_frame_age_s=None if age is None else round(age, 2),
            fps=round(status.fps, 2),
            inference_ms=round(status.inference_ms, 2),
        )

    @app.get("/counts/today", response_model=TodayCounts, dependencies=[Depends(require_key)])
    def counts_today() -> TodayCounts:
        totals = storage.totals_today(camera_id)
        return TodayCounts(
            camera_id=camera_id,
            entries=totals.entries,
            exits=totals.exits,
            occupancy=totals.occupancy,
            people_in_view=status.people_in_view,
        )

    @app.get("/counts", response_model=list[SeriesPoint], dependencies=[Depends(require_key)])
    def counts(
        start: Annotated[datetime, Query(description="Início do período (ISO 8601 com fuso)")],
        end: Annotated[datetime, Query(description="Fim do período (ISO 8601 com fuso)")],
        granularity: Annotated[str, Query(pattern="^(minute|hour)$")] = "hour",
    ) -> list[SeriesPoint]:
        if end <= start:
            raise HTTPException(status_code=422, detail="`end` deve ser depois de `start`")
        seconds = {"minute": 60, "hour": 3600}[granularity]
        rows = storage.series(camera_id, start.timestamp(), end.timestamp(), seconds)
        return [
            SeriesPoint(
                start=datetime.fromtimestamp(r.bucket_start, tz=timezone.utc),
                entries=r.entries,
                exits=r.exits,
            )
            for r in rows
        ]

    return app
