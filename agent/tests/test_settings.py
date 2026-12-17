from pathlib import Path

import pytest
from smartvision_agent.cli import _build_parser, _settings_with_overrides
from smartvision_agent.settings import AgentSettings
from smartvision_core.video import SourceType


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    # Не читать .env разработчика во время тестов
    monkeypatch.chdir(tmp_path)
    for key in list(__import__("os").environ):
        if key.startswith("SV_"):
            monkeypatch.delenv(key)


def test_defaults():
    s = AgentSettings()
    assert s.source_type is SourceType.WEBCAM
    assert s.device == "cpu"
    assert s.rtsp_url is None


def test_env_file_is_read(tmp_path: Path):
    (tmp_path / ".env").write_text(
        "SV_SOURCE_TYPE=rtsp\nSV_RTSP_URL=rtsp://a:b@1.2.3.4/s\nSV_TARGET_FPS=5\nSV_VIDEO_FILE=\n",
        encoding="utf-8",
    )
    s = AgentSettings()
    assert s.source_type is SourceType.RTSP
    assert s.target_fps == 5
    assert s.video_file is None
    # Секрет не виден при печати настроек
    assert "a:b" not in repr(s)


def test_left_view_must_exceed_lost_track():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="SV_LEFT_VIEW_SECONDS"):
        AgentSettings(lost_track_seconds=3.0, left_view_seconds=2.0)


def test_empty_backend_settings_mean_disabled(tmp_path: Path):
    (tmp_path / ".env").write_text("SV_BACKEND_URL=\nSV_AGENT_KEY=\n", encoding="utf-8")
    s = AgentSettings()
    assert s.backend_url is None and s.agent_key is None


def test_cli_path_implies_file_source():
    args = _build_parser().parse_args(["run", "--path", "x.mp4", "--fps", "4"])
    s = _settings_with_overrides(args)
    assert s.source_type is SourceType.FILE
    assert s.video_file == Path("x.mp4")
    pc = s.pipeline_config()
    assert pc.target_fps == 4
