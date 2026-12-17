"""Источники видео поверх cv2.VideoCapture.

Источник умеет только открыться, прочитать кадр и закрыться. Переподключение,
пропуск кадров и темп воспроизведения — в FrameReader.
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path

import cv2
import numpy as np

from smartvision_core.video.security import mask_url

log = logging.getLogger(__name__)

# Разумный предел FPS: некоторые камеры и файлы сообщают мусор (0, 1000, 90000)
_MAX_SANE_FPS = 120.0


class VideoSourceError(RuntimeError):
    """Источник не удалось открыть или он настроен неверно."""


class VideoSource(ABC):
    """Базовый источник видео."""

    #: Живой источник (камера) отдаёт кадры в своём темпе; файл нужно проигрывать самим.
    is_live: bool = True

    def __init__(self, width: int | None = None, height: int | None = None) -> None:
        self._requested_width = width
        self._requested_height = height
        self._cap: cv2.VideoCapture | None = None

    @property
    @abstractmethod
    def name(self) -> str:
        """Безопасное для логов описание источника (без паролей)."""

    @abstractmethod
    def _create_capture(self) -> cv2.VideoCapture | None:
        """Создаёт cv2.VideoCapture. Может вернуть неоткрытый объект."""

    def open(self) -> None:
        self.release()
        cap = self._create_capture()
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            raise VideoSourceError(f"Не удалось открыть источник: {self.name}")
        self._apply_resolution(cap)
        self._cap = cap
        width, height = self.resolution
        log.info(
            "Источник открыт: %s (%dx%d, %s fps)",
            self.name,
            width,
            height,
            f"{self.native_fps:.1f}" if self.native_fps else "?",
        )

    def read(self) -> np.ndarray | None:
        """Читает следующий кадр (BGR). None — кадр не получен."""
        if self._cap is None:
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None or frame.size == 0:
            return None
        return frame

    def release(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    @property
    def is_opened(self) -> bool:
        return self._cap is not None and self._cap.isOpened()

    @property
    def native_fps(self) -> float | None:
        if self._cap is None:
            return None
        fps = float(self._cap.get(cv2.CAP_PROP_FPS) or 0.0)
        return fps if 0.0 < fps <= _MAX_SANE_FPS else None

    @property
    def resolution(self) -> tuple[int, int]:
        if self._cap is None:
            return (0, 0)
        return (
            int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
        )

    def _apply_resolution(self, cap: cv2.VideoCapture) -> None:
        if self._requested_width:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._requested_width)
        if self._requested_height:
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._requested_height)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.name})"


class WebcamSource(VideoSource):
    """Веб-камера компьютера (USB или встроенная)."""

    def __init__(self, index: int = 0, width: int | None = None, height: int | None = None):
        super().__init__(width, height)
        if index < 0:
            raise VideoSourceError("Номер веб-камеры не может быть отрицательным")
        self.index = index

    @property
    def name(self) -> str:
        return f"webcam:{self.index}"

    def _create_capture(self) -> cv2.VideoCapture | None:
        # На Windows DirectShow открывает камеру в разы быстрее, чем MSMF по умолчанию.
        backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]
        for backend in backends:
            cap = cv2.VideoCapture(self.index, backend)
            if cap.isOpened():
                return cap
            cap.release()
        return None

    def _apply_resolution(self, cap: cv2.VideoCapture) -> None:
        # MJPG позволяет большинству USB-камер отдавать 720p/1080p на нормальном FPS
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        super()._apply_resolution(cap)


class FileSource(VideoSource):
    """Локальный видеофайл — для воспроизводимых тестов и демонстраций."""

    is_live = False

    def __init__(self, path: str | os.PathLike[str], loop: bool = True) -> None:
        super().__init__()
        self.path = Path(path).expanduser().resolve()
        if not self.path.is_file():
            raise VideoSourceError(f"Видеофайл не найден: {self.path}")
        self.loop = loop
        self.finished = False
        #: Сколько раз видео перематывалось в начало (вручную или по кругу)
        self.rewinds = 0

    @property
    def name(self) -> str:
        return f"file:{self.path.name}"

    def _create_capture(self) -> cv2.VideoCapture | None:
        self.finished = False
        cap = cv2.VideoCapture(str(self.path), cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap.release()
            raise VideoSourceError(
                f"Не удалось открыть видеофайл {self.path}. Файл повреждён или формат не "
                "поддерживается (подходят MP4/H.264, AVI, MKV)."
            )
        return cap

    def read(self) -> np.ndarray | None:
        frame = super().read()
        if frame is None and self.is_opened:
            if not self.loop:
                self.finished = True
                return None
            log.debug("Конец видео %s — начинаю сначала", self.name)
            self.rewind()
            frame = super().read()
        return frame

    def rewind(self) -> None:
        """Перематывает видео в начало (для повторной демонстрации)."""
        self.finished = False
        self.rewinds += 1
        if self._cap is not None:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

    @property
    def frame_count(self) -> int:
        if self._cap is None:
            return 0
        return int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)


class RTSPSource(VideoSource):
    """RTSP-поток IP-камеры или видеорегистратора."""

    def __init__(self, url: str, timeout_ms: int = 5000) -> None:
        super().__init__()
        url = url.strip()
        if not url.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
            raise VideoSourceError(
                f"Ожидается адрес вида rtsp://логин:пароль@ip:554/путь, получено: {mask_url(url)}"
            )
        self._url = url
        self.timeout_ms = timeout_ms

    @property
    def name(self) -> str:
        return f"rtsp:{mask_url(self._url)}"

    def _create_capture(self) -> cv2.VideoCapture | None:
        # TCP надёжнее UDP: в Wi-Fi и через роутеры UDP теряет пакеты и даёт «серые» кадры.
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
        params = [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
            self.timeout_ms,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC,
            self.timeout_ms,
        ]
        cap = cv2.VideoCapture(self._url, cv2.CAP_FFMPEG, params)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap
