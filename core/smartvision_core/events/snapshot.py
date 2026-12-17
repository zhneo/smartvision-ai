"""Снимок события: кадр с выделенным покупателем, сжатый в JPEG."""

from __future__ import annotations

import cv2
import numpy as np

from smartvision_core.tracking.customer_ids import format_customer

_HIGHLIGHT = (0, 200, 255)  # BGR, оранжево-жёлтый


def render_snapshot(
    frame: np.ndarray,
    bbox: tuple[float, float, float, float] | None,
    customer_number: int | None = None,
    max_width: int = 1280,
    jpeg_quality: int = 80,
) -> tuple[bytes, tuple[float, float, float, float] | None]:
    """Возвращает (JPEG, рамку в координатах снимка).

    Кадр копируется: исходный не меняется.
    """
    image = frame.copy()
    scale = 1.0
    height, width = image.shape[:2]
    if width > max_width:
        scale = max_width / width
        image = cv2.resize(image, (max_width, round(height * scale)), interpolation=cv2.INTER_AREA)

    scaled_bbox = None
    if bbox is not None:
        # Рамка трекера может выходить за край кадра — обрезаем по границам снимка
        img_h, img_w = image.shape[:2]
        x1, x2 = (min(max(v * scale, 0.0), float(img_w)) for v in (bbox[0], bbox[2]))
        y1, y2 = (min(max(v * scale, 0.0), float(img_h)) for v in (bbox[1], bbox[3]))
        scaled_bbox = (x1, y1, x2, y2)
        p1, p2 = (round(x1), round(y1)), (round(x2), round(y2))
        thickness = max(2, round(image.shape[1] / 400))
        cv2.rectangle(image, p1, p2, _HIGHLIGHT, thickness, cv2.LINE_AA)
        if customer_number is not None:
            text = format_customer(customer_number, short=True)
            font_scale = max(0.6, image.shape[1] / 1600)
            (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 2)
            top = max(0, p1[1] - th - base - 8)
            cv2.rectangle(
                image, (p1[0], top), (p1[0] + tw + 10, top + th + base + 8), _HIGHLIGHT, -1
            )
            cv2.putText(
                image,
                text,
                (p1[0] + 5, top + th + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                (20, 20, 20),
                2,
                cv2.LINE_AA,
            )

    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
    if not ok:
        raise RuntimeError("Не удалось сжать снимок в JPEG")
    return buffer.tobytes(), scaled_bbox
