"""Создаёт синтетическое тестовое видео из картинок, встроенных в ultralytics.

Это НЕ демо для клиента: люди на ролике — статичные фотографии, которые
двигаются по кадру. Ролик нужен, чтобы без камеры проверить, что детекция и
трекинг работают и ID не скачут при плавном движении.

    python scripts\\make_test_video.py                 # → samples\\synthetic_test.mp4
    python scripts\\make_test_video.py --seconds 30 --out samples\\test.mp4
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


def _asset(name: str) -> np.ndarray:
    import ultralytics

    path = Path(ultralytics.__file__).parent / "assets" / name
    image = cv2.imread(str(path))
    if image is None:
        raise SystemExit(f"Не найден файл {path}")
    return image


def _fit_height(image: np.ndarray, height: int) -> np.ndarray:
    scale = height / image.shape[0]
    return cv2.resize(image, (round(image.shape[1] * scale), height), interpolation=cv2.INTER_AREA)


def make_video(out: Path, seconds: float, fps: int, size: tuple[int, int]) -> Path:
    width, height = size
    bus = _fit_height(_asset("bus.jpg"), height)
    zidane = _fit_height(_asset("zidane.jpg"), height)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        raise SystemExit(f"Не удалось создать {out}")

    total = int(seconds * fps)
    half = total // 2
    for i in range(total):
        canvas = np.full((height, width, 3), 60, np.uint8)
        # Первая половина: фото с автобусом плывёт слева направо.
        # Вторая: фото с двумя людьми — справа налево. Между ними сцена пустая на ~0.5 с.
        if i < half - fps // 2:
            t = i / max(1, half - fps // 2)
            image, x = bus, int(-bus.shape[1] * 0.2 + t * (width - bus.shape[1] * 0.6))
        elif i >= half:
            t = (i - half) / max(1, total - half)
            image, x = zidane, int(width * 0.1 - t * width * 0.25)
        else:
            writer.write(canvas)
            continue
        x0, x1 = max(0, x), min(width, x + image.shape[1])
        if x1 > x0:
            canvas[:, x0:x1] = image[:, x0 - x : x1 - x]
        writer.write(canvas)
    writer.release()
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("samples/synthetic_test.mp4"))
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--fps", type=int, default=25)
    args = parser.parse_args()
    path = make_video(args.out, args.seconds, args.fps, (1280, 720))
    print(f"Готово: {path.resolve()}")


if __name__ == "__main__":
    main()
