import pytest
from pydantic import ValidationError

from people_counter.config import load_config, mask_credentials


def write(tmp_path, text: str):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults(tmp_path):
    cfg = load_config(write(tmp_path, "camera: {source: rtsp://cam/1}"), env={})
    assert cfg.camera.transport == "tcp"
    assert cfg.sync.enabled is False
    assert cfg.api.host == "127.0.0.1"


def test_env_overrides_file(tmp_path):
    path = write(tmp_path, "camera: {source: rtsp://arquivo/1}")
    env = {"PC_CAMERA_SOURCE": "rtsp://u:s@env/1", "PC_API_PORT": "9000", "PC_SYNC_ENABLED": "true"}
    cfg = load_config(path, env=env)
    assert cfg.camera.source == "rtsp://u:s@env/1"
    assert cfg.api.port == 9000
    assert cfg.sync.enabled is True


def test_config_only_from_env():
    assert load_config(None, env={"PC_CAMERA_SOURCE": "video.mp4"}).camera.source == "video.mp4"


def test_missing_camera_fails(tmp_path):
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, "api: {port: 1}"), env={})


def test_degenerate_line_fails(tmp_path):
    text = "camera: {source: x}\ncounting: {line: [[0.5, 0.5], [0.5, 0.5]]}"
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, text), env={})


def test_example_config_is_valid():
    from pathlib import Path

    load_config(Path(__file__).parent.parent / "config.example.yaml", env={})


@pytest.mark.parametrize(
    ("url", "masked"),
    [
        ("rtsp://admin:s3nha@192.168.0.10:554/s1", "rtsp://***@192.168.0.10:554/s1"),
        ("rtsp://192.168.0.10/s1", "rtsp://192.168.0.10/s1"),
        ("postgresql://u:p@db:5432/x", "postgresql://***@db:5432/x"),
        ("video.mp4", "video.mp4"),
    ],
)
def test_mask_credentials(url, masked):
    assert mask_credentials(url) == masked
