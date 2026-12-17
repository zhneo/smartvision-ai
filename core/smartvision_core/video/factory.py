"""Создание источника видео по описанию из настроек."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, SecretStr

from smartvision_core.video.sources import (
    FileSource,
    RTSPSource,
    VideoSource,
    VideoSourceError,
    WebcamSource,
)


class SourceType(StrEnum):
    WEBCAM = "webcam"
    FILE = "file"
    RTSP = "rtsp"


class SourceSpec(BaseModel):
    """Описание источника видео одной камеры."""

    type: SourceType = SourceType.WEBCAM
    webcam_index: int = 0
    video_file: Path | None = None
    loop_video: bool = True
    rtsp_url: SecretStr | None = None
    capture_width: int | None = 1280
    capture_height: int | None = 720


def create_source(spec: SourceSpec) -> VideoSource:
    """Создаёт источник. Ошибки конфигурации — VideoSourceError с понятным текстом."""
    if spec.type is SourceType.WEBCAM:
        return WebcamSource(spec.webcam_index, spec.capture_width, spec.capture_height)
    if spec.type is SourceType.FILE:
        if spec.video_file is None:
            raise VideoSourceError("Выбран источник 'file', но не указан путь (SV_VIDEO_FILE)")
        return FileSource(spec.video_file, loop=spec.loop_video)
    if spec.type is SourceType.RTSP:
        url = spec.rtsp_url.get_secret_value() if spec.rtsp_url else ""
        if not url:
            raise VideoSourceError("Выбран источник 'rtsp', но не указан адрес (SV_RTSP_URL)")
        return RTSPSource(url)
    raise VideoSourceError(f"Неизвестный тип источника: {spec.type}")
