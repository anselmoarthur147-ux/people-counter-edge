from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator

Point = tuple[float, float]


class CameraConfig(BaseModel):
    id: str = "camera-1"
    source: str
    transport: str = Field("tcp", pattern="^(tcp|udp)$")
    open_timeout_s: float = 10.0
    read_timeout_s: float = 10.0
    reconnect_delay_s: float = 2.0
    max_reconnect_delay_s: float = 30.0


class ModelConfig(BaseModel):
    path: Path = Path("models/yolo11n_openvino_model/yolo11n.xml")
    device: str = "CPU"
    # baixo de propósito, o bytetrack usa as detecções fracas
    conf: float = Field(0.10, ge=0.0, le=1.0)
    iou: float = Field(0.50, ge=0.0, le=1.0)
    person_class_id: int = 0


class TrackerConfig(BaseModel):
    frame_rate: float = Field(15.0, gt=0)
    high_conf: float = Field(0.50, ge=0.0, le=1.0)
    activation_conf: float = Field(0.60, ge=0.0, le=1.0)
    lost_buffer_frames: int = Field(30, ge=1)
    min_consecutive_frames: int = Field(2, ge=1)
    min_iou: float = Field(0.10, ge=0.0, le=1.0)


class CountingConfig(BaseModel):
    line: tuple[Point, Point] = ((0.0, 0.5), (1.0, 0.5))
    inside: str = Field("right", pattern="^(left|right)$")
    hysteresis_px: float = Field(8.0, ge=0.0)

    @field_validator("line")
    @classmethod
    def _line_must_have_length(cls, v: tuple[Point, Point]) -> tuple[Point, Point]:
        if v[0] == v[1]:
            raise ValueError("os dois pontos da linha não podem ser iguais")
        return v


class StorageConfig(BaseModel):
    path: Path = Path("data/counts.db")
    retention_days: int = Field(90, ge=1)
    timezone: str = "America/Fortaleza"


class SyncConfig(BaseModel):
    enabled: bool = False
    dsn: str | None = None
    interval_s: float = Field(60.0, gt=0)


class ApiConfig(BaseModel):
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8000
    api_key: str | None = None


class AppConfig(BaseModel):
    camera: CameraConfig
    model: ModelConfig = ModelConfig()
    tracker: TrackerConfig = TrackerConfig()
    counting: CountingConfig = CountingConfig()
    storage: StorageConfig = StorageConfig()
    sync: SyncConfig = SyncConfig()
    api: ApiConfig = ApiConfig()


_ENV_OVERRIDES = {
    "PC_CAMERA_SOURCE": ("camera", "source"),
    "PC_CAMERA_ID": ("camera", "id"),
    "PC_MODEL_PATH": ("model", "path"),
    "PC_MODEL_DEVICE": ("model", "device"),
    "PC_STORAGE_PATH": ("storage", "path"),
    "PC_SYNC_DSN": ("sync", "dsn"),
    "PC_SYNC_ENABLED": ("sync", "enabled"),
    "PC_API_HOST": ("api", "host"),
    "PC_API_PORT": ("api", "port"),
    "PC_API_KEY": ("api", "api_key"),
}


def load_config(path: str | Path | None = None, env: dict[str, str] | None = None) -> AppConfig:
    env = dict(os.environ if env is None else env)
    data: dict = {}
    if path is not None:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    for var, (section, key) in _ENV_OVERRIDES.items():
        if env.get(var):
            data.setdefault(section, {})[key] = env[var]
    return AppConfig.model_validate(data)


def mask_credentials(url: str) -> str:
    return re.sub(r"://[^/@\s]+@", "://***@", url)
