"""Рамки, временные ID и служебная информация поверх кадра.

cv2.putText не умеет кириллицу, поэтому на видео подписи латиницей и цифрами
(«#001»). Полные русские подписи будут в Dashboard и Telegram.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import cv2
import numpy as np

from smartvision_core.pipeline import TrackedPerson
from smartvision_core.tracking.customer_ids import format_customer

_FONT = cv2.FONT_HERSHEY_SIMPLEX
_PENDING_COLOR = (160, 160, 160)
# Хорошо различимые цвета (BGR)
_PALETTE = [
    (255, 159, 28),
    (46, 204, 113),
    (60, 76, 231),
    (182, 89, 155),
    (15, 196, 241),
    (219, 152, 52),
    (34, 126, 230),
    (133, 160, 22),
    (188, 143, 255),
    (80, 200, 255),
]


def _color_for(number: int | None) -> tuple[int, int, int]:
    if number is None:
        return _PENDING_COLOR
    return _PALETTE[(number - 1) % len(_PALETTE)]


def _scale_for(frame: np.ndarray) -> float:
    return max(0.5, min(1.2, frame.shape[1] / 1280))


def draw_persons(frame: np.ndarray, persons: Iterable[TrackedPerson]) -> np.ndarray:
    """Рисует рамки и номера. Неподтверждённые треки — серым пунктиром без номера."""
    scale = _scale_for(frame)
    thickness = max(1, round(2 * scale))
    for person in persons:
        x1, y1, x2, y2 = (round(v) for v in person.xyxy)
        color = _color_for(person.customer_number)
        if person.is_confirmed:
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)
            text = format_customer(person.customer_number, short=True)
            _label(frame, text, (x1, y1), color, scale)
        else:
            _dashed_rect(frame, (x1, y1), (x2, y2), color, max(1, thickness - 1))
    return frame


def draw_hud(frame: np.ndarray, lines: Sequence[str]) -> np.ndarray:
    """Полупрозрачная панель со служебной информацией в левом верхнем углу."""
    if not lines:
        return frame
    scale = 0.5 * _scale_for(frame)
    line_height = round(22 * _scale_for(frame))
    width = max(cv2.getTextSize(line, _FONT, scale, 1)[0][0] for line in lines) + 20
    height = line_height * len(lines) + 12
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (width, height), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, dst=frame)
    for i, line in enumerate(lines):
        y = 6 + line_height * (i + 1) - 6
        cv2.putText(frame, line, (10, y), _FONT, scale, (240, 240, 240), 1, cv2.LINE_AA)
    return frame


def draw_message(text: str, size: tuple[int, int] = (1280, 720)) -> np.ndarray:
    """Кадр-заглушка с сообщением (нет сигнала, переподключение)."""
    width, height = size
    frame = np.full((height, width, 3), 30, np.uint8)
    scale = _scale_for(frame)
    (tw, th), _ = cv2.getTextSize(text, _FONT, scale, 2)
    cv2.putText(
        frame,
        text,
        ((width - tw) // 2, (height + th) // 2),
        _FONT,
        scale,
        (200, 200, 200),
        2,
        cv2.LINE_AA,
    )
    return frame


def _label(
    frame: np.ndarray, text: str, origin: tuple[int, int], color: tuple[int, int, int], scale: float
) -> None:
    font_scale = 0.6 * scale
    (tw, th), baseline = cv2.getTextSize(text, _FONT, font_scale, 2)
    x, y = origin
    top = max(0, y - th - baseline - 6)
    cv2.rectangle(frame, (x, top), (x + tw + 8, top + th + baseline + 6), color, -1)
    cv2.putText(
        frame, text, (x + 4, top + th + 3), _FONT, font_scale, (255, 255, 255), 2, cv2.LINE_AA
    )


def _dashed_rect(
    frame: np.ndarray, p1: tuple[int, int], p2: tuple[int, int], color, thickness: int
) -> None:
    x1, y1 = p1
    x2, y2 = p2
    dash = 8
    for x in range(x1, x2, dash * 2):
        cv2.line(frame, (x, y1), (min(x + dash, x2), y1), color, thickness)
        cv2.line(frame, (x, y2), (min(x + dash, x2), y2), color, thickness)
    for y in range(y1, y2, dash * 2):
        cv2.line(frame, (x1, y), (x1, min(y + dash, y2)), color, thickness)
        cv2.line(frame, (x2, y), (x2, min(y + dash, y2)), color, thickness)
