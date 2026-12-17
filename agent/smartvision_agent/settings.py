"""Настройки Agent из .env и переменных окружения (префикс SV_)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from smartvision_core.config import DetectorConfig, PipelineConfig, TrackerConfig
from smartvision_core.video import SourceSpec, SourceType


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SV_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Источник
    source_type: SourceType = SourceType.WEBCAM
    camera_name: str = "Камера №1"
    webcam_index: int = Field(0, ge=0)
    video_file: Path | None = None
    loop_video: bool = True
    rtsp_url: SecretStr | None = None
    capture_width: int | None = Field(1280, ge=160)
    capture_height: int | None = Field(720, ge=120)

    # Производительность
    max_frame_width: int | None = Field(1280, ge=320)
    target_fps: float = Field(8.0, gt=0, le=60)

    # Модель
    model: str = "yolo26n.pt"
    models_dir: Path = Path("models")
    device: str = "cpu"
    imgsz: int = Field(640, ge=160, le=1920)
    detector_confidence: float = Field(0.15, gt=0, lt=1)

    # Трекинг
    lost_track_seconds: float = Field(2.0, gt=0, le=30)
    min_frames_to_confirm: int = Field(3, ge=1, le=100)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("rtsp_url", "video_file", "capture_width", "capture_height", mode="before")
    @classmethod
    def _empty_to_none(cls, value):
        # В .env пустая строка «SV_RTSP_URL=» означает «не задано»
        return None if isinstance(value, str) and not value.strip() else value

    def source_spec(self) -> SourceSpec:
        return SourceSpec(
            type=self.source_type,
            webcam_index=self.webcam_index,
            video_file=self.video_file,
            loop_video=self.loop_video,
            rtsp_url=self.rtsp_url,
            capture_width=self.capture_width,
            capture_height=self.capture_height,
        )

    def pipeline_config(self) -> PipelineConfig:
        return PipelineConfig(
            detector=DetectorConfig(
                model=self.model,
                device=self.device,
                imgsz=self.imgsz,
                confidence=self.detector_confidence,
            ),
            tracker=TrackerConfig(
                lost_track_seconds=self.lost_track_seconds,
                min_frames_to_confirm=self.min_frames_to_confirm,
            ),
            target_fps=self.target_fps,
            max_frame_width=self.max_frame_width,
        )
