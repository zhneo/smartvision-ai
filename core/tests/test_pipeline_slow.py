"""Интеграционный тест с настоящей моделью YOLO. Запуск: pytest -m slow"""

from pathlib import Path

import cv2
import pytest
import ultralytics
from smartvision_core.config import DetectorConfig, PipelineConfig
from smartvision_core.pipeline import VisionPipeline

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.slow
def test_detects_people_on_bus_image():
    image = cv2.imread(str(Path(ultralytics.__file__).parent / "assets" / "bus.jpg"))
    pipeline = VisionPipeline.from_config(
        PipelineConfig(detector=DetectorConfig(model="yolo26n.pt")), ROOT / "models"
    )
    analysis = None
    for _ in range(4):  # трек подтверждается на 3-м кадре
        analysis = pipeline.process(image)
    assert analysis is not None
    # На картинке 4 человека полностью в кадре
    assert len(analysis.confirmed) >= 3
    numbers = sorted(p.customer_number for p in analysis.confirmed)
    assert numbers == list(range(1, len(numbers) + 1))
