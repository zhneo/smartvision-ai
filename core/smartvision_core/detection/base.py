"""Интерфейс детектора людей.

Остальной код зависит только от этого интерфейса. Это позволит заменить
Ultralytics YOLO (лицензия AGPL-3.0) на модель с другой лицензией
(YOLOX, RT-DETR, D-FINE — Apache-2.0) без переписывания трекинга и событий.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class Detections:
    """Люди на одном кадре."""

    #: (N, 4) float32 — x1, y1, x2, y2 в пикселях кадра
    xyxy: np.ndarray
    #: (N,) float32 — уверенность 0..1
    confidence: np.ndarray
    #: (N, 17, 3) float32 — точки тела COCO (x, y, уверенность), если детектор их даёт.
    #: Нужны только для анализа действий с товаром; лица не анализируются.
    keypoints: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.xyxy.ndim != 2 or self.xyxy.shape[1] != 4:
            raise ValueError(f"xyxy должен иметь форму (N, 4), получено {self.xyxy.shape}")
        if len(self.confidence) != len(self.xyxy):
            raise ValueError("Число рамок и значений уверенности не совпадает")
        if self.keypoints is not None and len(self.keypoints) != len(self.xyxy):
            raise ValueError("Число наборов точек тела и рамок не совпадает")

    @classmethod
    def empty(cls) -> Detections:
        return cls(np.zeros((0, 4), np.float32), np.zeros((0,), np.float32))

    def __len__(self) -> int:
        return len(self.xyxy)


class PersonDetector(ABC):
    """Находит людей на кадре BGR."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Название модели для логов и интерфейса."""

    @property
    @abstractmethod
    def device(self) -> str:
        """На чём работает модель: cpu / cuda:0."""

    @abstractmethod
    def detect(self, frame: np.ndarray) -> Detections:
        """Возвращает рамки людей на кадре."""
