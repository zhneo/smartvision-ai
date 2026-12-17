"""Приблизительный цвет одежды по рамке человека.

Простой и честный метод без нейросети: берём центральную часть торса и ног,
переводим пиксели в HSV и выбираем преобладающий цвет. Если ни один цвет не
преобладает или человек виден не целиком — цвет не указываем.

Точность зависит от освещения и баланса белого камеры: тёмно-синее под
жёлтым светом может стать чёрным. Поэтому в уведомлениях это «примерно».
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from smartvision_contracts.appearance import ClothingColor

#: Минимальная высота человека в пикселях кадра, при которой цвета имеют смысл
MIN_PERSON_HEIGHT = 120
#: Доля пикселей, которую должен занимать цвет, чтобы считаться преобладающим
MIN_DOMINANT_SHARE = 0.4
#: Рамка ближе к краю кадра (доля размера кадра) — человек обрезан
_EDGE_MARGIN = 0.02

# Области относительно рамки человека (доли ширины и высоты)
_UPPER = (0.30, 0.18, 0.70, 0.48)  # торс, без головы
_LOWER = (0.30, 0.58, 0.70, 0.88)  # ноги, без обуви


@dataclass(frozen=True, slots=True)
class Appearance:
    upper: ClothingColor | None = None
    lower: ClothingColor | None = None

    def as_details(self) -> dict[str, str]:
        details = {}
        if self.upper:
            details["upper_color"] = self.upper.value
        if self.lower:
            details["lower_color"] = self.lower.value
        return details


def estimate_appearance(frame: np.ndarray, bbox: tuple[float, float, float, float]) -> Appearance:
    """Цвета верха и низа одежды человека в рамке bbox (x1, y1, x2, y2)."""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bbox
    if y2 - y1 < MIN_PERSON_HEIGHT or x2 - x1 < MIN_PERSON_HEIGHT / 4:
        return Appearance()

    margin_x, margin_y = max(3, width * _EDGE_MARGIN), max(3, height * _EDGE_MARGIN)
    if x1 <= margin_x or x2 >= width - margin_x:
        # Обрезан сбоку: в центр рамки попадает фон, а не одежда
        return Appearance()
    # Обрезан сверху: «торс» может быть не торсом. Снизу — ноги не видны.
    cut_top = y1 <= margin_y
    cut_bottom = y2 >= height - margin_y
    upper = None if cut_top else _dominant(_crop(frame, bbox, _UPPER))
    lower = None if cut_bottom else _dominant(_crop(frame, bbox, _LOWER))
    return Appearance(upper=upper, lower=lower)


def _crop(
    frame: np.ndarray, bbox: tuple[float, float, float, float], region: tuple[float, ...]
) -> np.ndarray:
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bbox
    w, h = x2 - x1, y2 - y1
    rx1, ry1, rx2, ry2 = region
    left = int(np.clip(x1 + rx1 * w, 0, width))
    right = int(np.clip(x1 + rx2 * w, 0, width))
    top = int(np.clip(y1 + ry1 * h, 0, height))
    bottom = int(np.clip(y1 + ry2 * h, 0, height))
    return frame[top:bottom, left:right]


def classify_pixels(hsv: np.ndarray) -> np.ndarray:
    """Номер цвета (индекс в списке ClothingColor) для каждого пикселя HSV OpenCV."""
    h = hsv[..., 0].astype(np.int16)  # 0..179
    s = hsv[..., 1].astype(np.int16)
    v = hsv[..., 2].astype(np.int16)
    colors = list(ClothingColor)
    idx = {color: i for i, color in enumerate(colors)}
    out = np.full(h.shape, idx[ClothingColor.GRAY], np.int8)

    chromatic = (s >= 50) & (v >= 50)
    hue_ranges = [
        (ClothingColor.RED, (h < 7) | (h >= 170)),
        (ClothingColor.ORANGE, (h >= 7) & (h < 20)),
        (ClothingColor.YELLOW, (h >= 20) & (h < 34)),
        (ClothingColor.GREEN, (h >= 34) & (h < 85)),
        (ClothingColor.LIGHT_BLUE, (h >= 85) & (h < 100)),
        (ClothingColor.BLUE, (h >= 100) & (h < 130)),
        (ClothingColor.PURPLE, (h >= 130) & (h < 150)),
        (ClothingColor.PINK, (h >= 150) & (h < 170)),
    ]
    for color, mask in hue_ranges:
        out[chromatic & mask] = idx[color]
    # Тёмный оранжевый/красный — это коричневый
    out[chromatic & (h >= 5) & (h < 25) & (v < 150)] = idx[ClothingColor.BROWN]
    # Светлый голубой с небольшой насыщенностью тоже голубой, а не синий
    out[chromatic & (h >= 100) & (h < 115) & (v >= 200) & (s < 110)] = idx[ClothingColor.LIGHT_BLUE]

    # Бежевый: светлый, слабо насыщенный тёплый оттенок
    beige = (h >= 8) & (h < 30) & (s >= 25) & (s < 100) & (v >= 140)
    out[beige] = idx[ClothingColor.BEIGE]

    achromatic = ~chromatic & ~beige
    out[achromatic & (v >= 190) & (s < 50)] = idx[ClothingColor.WHITE]
    out[v < 55] = idx[ClothingColor.BLACK]
    return out


def _dominant(region: np.ndarray) -> ClothingColor | None:
    if region.size == 0 or region.shape[0] < 4 or region.shape[1] < 4:
        return None
    # Уменьшаем: быстрее и меньше шума от складок и текстуры
    small = cv2.resize(region, (24, 24), interpolation=cv2.INTER_AREA)
    labels = classify_pixels(cv2.cvtColor(small, cv2.COLOR_BGR2HSV))
    counts = np.bincount(labels.ravel(), minlength=len(ClothingColor))
    best = int(counts.argmax())
    if counts[best] / labels.size < MIN_DOMINANT_SHARE:
        return None
    return list(ClothingColor)[best]
