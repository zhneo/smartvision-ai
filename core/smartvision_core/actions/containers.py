"""Корзины и тележки на кадре.

Базовая модель COCO их не знает, поэтому используется YOLOE в режиме без
подсказок (словарь из тысяч названий предметов), из которого берутся только
«shopping basket», «shopping cart» и «trolley». Модель тяжелее основной,
поэтому запускается не на каждом кадре, а найденные корзины ненадолго
запоминаются: корзина в руке покупателя движется медленно.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

log = logging.getLogger(__name__)

#: Названия классов YOLOE (prompt-free словарь) → вид контейнера
CONTAINER_NAMES = {"shopping basket": "basket", "shopping cart": "cart", "trolley": "cart"}


@dataclass(frozen=True, slots=True)
class Container:
    #: basket / cart
    kind: str
    xyxy: tuple[float, float, float, float]
    confidence: float


class ContainerSource(Protocol):
    def update(self, frame: np.ndarray) -> list[Container]:
        """Корзины и тележки на этом кадре (возможно, найденные несколько кадров назад)."""
        ...


class YoloeContainerDetector:
    def __init__(
        self,
        model: str = "yoloe-11s-seg-pf.pt",
        models_dir: Path = Path("models"),
        device: str = "cpu",
        every: int = 4,
        keep_frames: int = 12,
        confidence: float = 0.15,
        imgsz: int = 640,
    ) -> None:
        from ultralytics import YOLOE

        from smartvision_core.detection.yolo_detector import resolve_weights

        if every < 1:
            raise ValueError("every должен быть ≥ 1")
        weights = resolve_weights(model, models_dir)
        self._model = YOLOE(str(weights))
        self._classes = {
            int(i): CONTAINER_NAMES[name]
            for i, name in self._model.names.items()
            if name in CONTAINER_NAMES
        }
        if not self._classes:
            raise RuntimeError(f"В модели {weights.name} нет классов корзины и тележки")
        self._device = device
        self._every = every
        self._keep = keep_frames
        self._confidence = confidence
        self._imgsz = imgsz
        self._frame = 0
        self._last: list[Container] = []
        self._last_frame = -(10**9)
        self.last_ms = 0.0
        self.name = weights.stem

    def update(self, frame: np.ndarray) -> list[Container]:
        self._frame += 1
        if (self._frame - 1) % self._every == 0:
            started = time.perf_counter()
            found = self._detect(frame)
            self.last_ms = (time.perf_counter() - started) * 1000
            if found:
                self._last, self._last_frame = found, self._frame
        if self._frame - self._last_frame > self._keep:
            self._last = []
        return list(self._last)

    def reset(self) -> None:
        self._frame, self._last, self._last_frame = 0, [], -(10**9)

    def _detect(self, frame: np.ndarray) -> list[Container]:
        results = self._model.predict(
            frame,
            classes=list(self._classes),
            conf=self._confidence,
            imgsz=self._imgsz,
            device=self._device,
            verbose=False,
        )
        boxes = results[0].boxes if results else None
        if boxes is None or len(boxes) == 0:
            return []
        return [
            Container(self._classes[int(c)], tuple(map(float, b)), float(cf))
            for b, c, cf in zip(
                boxes.xyxy.cpu().numpy(),
                boxes.cls.cpu().numpy(),
                boxes.conf.cpu().numpy(),
                strict=True,
            )
        ]
