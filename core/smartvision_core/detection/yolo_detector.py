"""Детектор людей на Ultralytics YOLO.

Используется только класс COCO 'person'. Лица не распознаются и не анализируются.
Модель позы (например, yolo26n-pose.pt) дополнительно даёт 17 точек тела —
по ним анализ действий находит кисти рук.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np

from smartvision_core.config import DetectorConfig
from smartvision_core.detection.base import Detections, PersonDetector
from smartvision_core.device import resolve_device

log = logging.getLogger(__name__)

PERSON_CLASS_ID = 0


def resolve_weights(model: str, models_dir: Path) -> Path:
    """Находит файл весов; при отсутствии скачивает официальные веса в models_dir.

    model может быть путём к файлу или именем вроде 'yolo11n.pt'.
    """
    direct = Path(model).expanduser()
    if direct.is_file():
        return direct.resolve()

    models_dir = models_dir.expanduser().resolve()
    target = models_dir / Path(model).name
    if target.is_file():
        return target

    models_dir.mkdir(parents=True, exist_ok=True)
    log.info("Модель %s не найдена, скачиваю в %s ...", target.name, models_dir)
    from ultralytics.utils.downloads import attempt_download_asset

    try:
        downloaded = Path(attempt_download_asset(str(target)))
    except Exception as exc:  # сеть, прокси, неизвестное имя модели
        raise RuntimeError(
            f"Не удалось скачать модель {target.name}: {exc}. Проверьте интернет или положите "
            f"файл вручную в {models_dir}"
        ) from exc
    if not downloaded.is_file():
        raise RuntimeError(f"Модель {target.name} не скачалась. Положите файл в {models_dir}")
    return downloaded.resolve()


class YoloPersonDetector(PersonDetector):
    def __init__(self, config: DetectorConfig, models_dir: Path = Path("models")) -> None:
        from ultralytics import YOLO

        self._config = config
        self._device = resolve_device(config.device)
        self._half = self._device.startswith("cuda")
        weights = resolve_weights(config.model, models_dir)
        self._name = weights.stem
        self._model = YOLO(str(weights))
        self._warmup()

    @property
    def name(self) -> str:
        return self._name

    @property
    def device(self) -> str:
        return self._device

    def _warmup(self) -> None:
        """Первый прогон модели медленный — делаем его до начала видео."""
        started = time.perf_counter()
        blank = np.zeros((self._config.imgsz, self._config.imgsz, 3), np.uint8)
        self.detect(blank)
        log.info(
            "Модель %s готова на %s (прогрев %.0f мс)",
            self._name,
            self._device,
            (time.perf_counter() - started) * 1000,
        )

    def detect(self, frame: np.ndarray) -> Detections:
        results = self._model.predict(
            frame,
            classes=[PERSON_CLASS_ID],
            conf=self._config.confidence,
            iou=self._config.iou,
            imgsz=self._config.imgsz,
            device=self._device,
            # FP16 на видеокарте почти вдвое быстрее; на CPU всегда FP32
            quantize="fp16" if self._half else None,
            verbose=False,
        )
        boxes = results[0].boxes if results else None
        if boxes is None or len(boxes) == 0:
            return Detections.empty()
        keypoints = getattr(results[0], "keypoints", None)
        return Detections(
            xyxy=boxes.xyxy.cpu().numpy().astype(np.float32),
            confidence=boxes.conf.cpu().numpy().astype(np.float32),
            keypoints=(
                keypoints.data.cpu().numpy().astype(np.float32)
                if keypoints is not None and keypoints.data is not None
                else None
            ),
        )

    @property
    def has_keypoints(self) -> bool:
        return getattr(self._model, "task", "") == "pose"
