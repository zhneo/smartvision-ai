"""Pipeline одной камеры: кадр → люди → треки → временные ID покупателей."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from smartvision_core.actions.containers import ContainerSource
from smartvision_core.config import PipelineConfig
from smartvision_core.detection.base import PersonDetector
from smartvision_core.tracking.customer_ids import CustomerIdRegistry, format_customer
from smartvision_core.tracking.tracker import PersonTracker


@dataclass(frozen=True, slots=True)
class TrackedPerson:
    track_id: int
    #: Номер покупателя; None — трек ещё не подтверждён
    customer_number: int | None
    xyxy: tuple[float, float, float, float]
    confidence: float
    #: (17, 3) точки тела COCO, если детектор — модель позы; None — нет данных на этом кадре
    keypoints: np.ndarray | None = field(default=None, compare=False, repr=False)

    @property
    def is_confirmed(self) -> bool:
        return self.customer_number is not None

    @property
    def label(self) -> str:
        return format_customer(self.customer_number) if self.customer_number else "—"


@dataclass(slots=True)
class FrameAnalysis:
    #: Кадр, на котором проводился анализ (возможно, уменьшенный)
    frame: np.ndarray
    persons: list[TrackedPerson] = field(default_factory=list)
    #: Корзины и тележки (если включено определение действий)
    containers: list = field(default_factory=list)
    detect_ms: float = 0.0
    total_ms: float = 0.0

    @property
    def confirmed(self) -> list[TrackedPerson]:
        return [p for p in self.persons if p.is_confirmed]


class VisionPipeline:
    def __init__(
        self,
        detector: PersonDetector,
        tracker: PersonTracker,
        registry: CustomerIdRegistry,
        max_frame_width: int | None = None,
        containers: ContainerSource | None = None,
    ) -> None:
        self.detector = detector
        #: Детектор корзин и тележек (только при включённом анализе действий)
        self.containers = containers
        self.tracker = tracker
        self.registry = registry
        self.max_frame_width = max_frame_width

    @classmethod
    def from_config(
        cls, config: PipelineConfig, models_dir: Path = Path("models")
    ) -> VisionPipeline:
        # Импорт здесь, чтобы модули без YOLO (тесты, Backend) не тянули ultralytics
        from smartvision_core.detection.yolo_detector import YoloPersonDetector

        return cls(
            detector=YoloPersonDetector(config.detector, models_dir),
            tracker=PersonTracker(config.tracker, frame_rate=config.target_fps),
            registry=CustomerIdRegistry(
                min_frames_to_confirm=config.tracker.min_frames_to_confirm,
                forget_after_seconds=config.tracker.forget_after_seconds,
            ),
            max_frame_width=config.max_frame_width,
            containers=cls._containers(config, models_dir),
        )

    @staticmethod
    def _containers(config: PipelineConfig, models_dir: Path) -> ContainerSource | None:
        if not config.container_model:
            return None
        from smartvision_core.actions.containers import YoloeContainerDetector
        from smartvision_core.device import resolve_device

        return YoloeContainerDetector(
            config.container_model,
            models_dir,
            device=resolve_device(config.detector.device),
            every=config.container_every,
        )

    def process(self, frame: np.ndarray) -> FrameAnalysis:
        started = time.perf_counter()
        frame = self._limit_size(frame)

        detect_started = time.perf_counter()
        detections = self.detector.detect(frame)
        detect_ms = (time.perf_counter() - detect_started) * 1000

        tracks = self.tracker.update(detections)
        numbers = self.registry.update(t.track_id for t in tracks)
        keypoints = detections.keypoints
        persons = [
            TrackedPerson(
                t.track_id,
                numbers.get(t.track_id),
                t.xyxy,
                t.confidence,
                keypoints[t.det_index]
                if keypoints is not None and 0 <= t.det_index < len(keypoints)
                else None,
            )
            for t in tracks
        ]
        containers = self.containers.update(frame) if self.containers is not None else []
        return FrameAnalysis(
            frame=frame,
            persons=persons,
            containers=containers,
            detect_ms=detect_ms,
            total_ms=(time.perf_counter() - started) * 1000,
        )

    def reset(self) -> None:
        """Новая сессия (например, видео запущено сначала)."""
        self.tracker.reset()
        self.registry.reset()
        if self.containers is not None and hasattr(self.containers, "reset"):
            self.containers.reset()

    def _limit_size(self, frame: np.ndarray) -> np.ndarray:
        if not self.max_frame_width:
            return frame
        height, width = frame.shape[:2]
        if width <= self.max_frame_width:
            return frame
        scale = self.max_frame_width / width
        return cv2.resize(
            frame, (self.max_frame_width, round(height * scale)), interpolation=cv2.INTER_AREA
        )
