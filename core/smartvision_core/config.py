"""Конфигурация pipeline компьютерного зрения."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DetectorConfig(BaseModel):
    """Параметры детектора людей."""

    model: str = "yolo26n.pt"
    # cpu | cuda | cuda:0 | auto
    device: str = "cpu"
    imgsz: int = Field(640, ge=160, le=1920)
    # Низкий порог нужен ByteTrack: слабые детекции продлевают уже существующие треки,
    # а новые треки создаются только от TrackerConfig.new_track_threshold.
    confidence: float = Field(0.15, gt=0.0, lt=1.0)
    iou: float = Field(0.5, gt=0.0, lt=1.0)


class TrackerConfig(BaseModel):
    """Параметры ByteTrack и выдачи временных ID."""

    high_threshold: float = Field(0.4, gt=0.0, lt=1.0)
    low_threshold: float = Field(0.1, gt=0.0, lt=1.0)
    new_track_threshold: float = Field(0.5, gt=0.0, lt=1.0)
    match_threshold: float = Field(0.8, gt=0.0, le=1.0)
    # Сколько секунд держать трек, пропавший из кадра
    lost_track_seconds: float = Field(2.0, gt=0.0, le=30.0)
    # Сколько обработанных кадров трек должен прожить до присвоения номера покупателя.
    # Защищает от «мигающих» ложных детекций, которые иначе раздували бы нумерацию.
    min_frames_to_confirm: int = Field(3, ge=1, le=100)
    # Через сколько секунд забывать соответствие трек → номер (экономия памяти)
    forget_after_seconds: float = Field(60.0, gt=0.0)


class PipelineConfig(BaseModel):
    """Полная конфигурация обработки кадров одной камеры."""

    detector: DetectorConfig = DetectorConfig()
    tracker: TrackerConfig = TrackerConfig()
    # Сколько кадров в секунду реально анализировать
    target_fps: float = Field(8.0, gt=0.0, le=60.0)
    # Кадры шире этого значения уменьшаются перед обработкой (None — не уменьшать)
    max_frame_width: int | None = Field(1280, ge=320)
    # Детектор корзин и тележек для анализа действий (None — не используется)
    container_model: str | None = None
    # Запускать детектор корзин на каждом N-м кадре (он медленнее основного)
    container_every: int = Field(4, ge=1, le=60)
