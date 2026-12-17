"""Чтение кадров в отдельном потоке.

Зачем отдельный поток:
- камера отдаёт кадры с собственной скоростью; если обработка медленнее, буфер
  OpenCV копит старые кадры и картинка отстаёт на секунды. Читатель постоянно
  забирает кадры и хранит только последний;
- RTSP-поток рвётся: читатель сам переподключается с нарастающей паузой;
- видеофайл проигрывается в реальном темпе, как будто это камера.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from smartvision_core.video.sources import FileSource, VideoSource, VideoSourceError

log = logging.getLogger(__name__)


class ReaderStatus(StrEnum):
    IDLE = "idle"
    CONNECTING = "connecting"
    STREAMING = "streaming"
    RECONNECTING = "reconnecting"
    PAUSED = "paused"
    FINISHED = "finished"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass(frozen=True, slots=True)
class FramePacket:
    frame: np.ndarray
    #: Порядковый номер кадра у читателя (растёт всегда)
    seq: int
    #: time.time() получения кадра
    timestamp: float
    #: Номер «прогона» видео: увеличивается при перемотке в начало.
    #: Pipeline сбрасывает ID покупателей, когда номер меняется.
    generation: int


class FrameReader:
    """Фоновый поток чтения одного источника."""

    #: Подряд неудачных чтений, после которых живой источник переоткрывается
    MAX_READ_FAILURES = 25

    def __init__(
        self,
        source: VideoSource,
        reconnect_initial_s: float = 1.0,
        reconnect_max_s: float = 30.0,
    ) -> None:
        self.source = source
        self._reconnect_initial = reconnect_initial_s
        self._reconnect_max = reconnect_max_s

        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest: FramePacket | None = None
        self._seq = 0
        self._paused = False
        self._restart_requested = False
        self._status = ReaderStatus.IDLE
        self._last_error: str | None = None

    # ------------------------------------------------------------------ управление

    def start(self) -> None:
        """Открывает источник и запускает поток.

        Файл, который не открылся, — ошибка сразу. Камера или RTSP, которые
        недоступны, — не ошибка: поток будет переподключаться.
        """
        if self._thread is not None:
            raise RuntimeError("FrameReader уже запущен")
        self._set_status(ReaderStatus.CONNECTING)
        try:
            self.source.open()
        except VideoSourceError as exc:
            if not self.source.is_live:
                self._set_status(ReaderStatus.ERROR, str(exc))
                raise
            log.warning("%s. Буду переподключаться в фоне.", exc)
            self._set_status(ReaderStatus.RECONNECTING, str(exc))
        self._thread = threading.Thread(
            target=self._run, name=f"reader-{self.source.name}", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)
        self.source.release()
        self._set_status(ReaderStatus.STOPPED)

    def toggle_pause(self) -> bool:
        """Пауза / продолжение. Возвращает True, если теперь пауза."""
        with self._cond:
            self._paused = not self._paused
            self._status = ReaderStatus.PAUSED if self._paused else ReaderStatus.STREAMING
            return self._paused

    def restart(self) -> bool:
        """Запускает видеофайл сначала. Для живых источников ничего не делает."""
        if not isinstance(self.source, FileSource):
            return False
        with self._cond:
            self._restart_requested = True
            self._paused = False
            if self._status in (ReaderStatus.FINISHED, ReaderStatus.PAUSED):
                self._status = ReaderStatus.STREAMING
            self._cond.notify_all()
        return True

    # ------------------------------------------------------------------ состояние

    @property
    def status(self) -> ReaderStatus:
        return self._status

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def is_paused(self) -> bool:
        return self._paused

    def wait_for_frame(self, after_seq: int, timeout: float) -> FramePacket | None:
        """Ждёт кадр новее after_seq. Возвращает самый свежий или None по таймауту."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._stop.is_set():
                if self._latest is not None and self._latest.seq > after_seq:
                    return self._latest
                if self._status in (ReaderStatus.FINISHED, ReaderStatus.ERROR):
                    return None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
        return None

    # ------------------------------------------------------------------ поток

    def _set_status(self, status: ReaderStatus, error: str | None = None) -> None:
        with self._cond:
            self._status = status
            if error is not None:
                self._last_error = error
            self._cond.notify_all()

    def _publish(self, frame: np.ndarray) -> None:
        with self._cond:
            self._seq += 1
            generation = self.source.rewinds if isinstance(self.source, FileSource) else 0
            self._latest = FramePacket(frame, self._seq, time.time(), generation)
            if self._status is not ReaderStatus.PAUSED:
                self._status = ReaderStatus.STREAMING
            self._cond.notify_all()

    def _run(self) -> None:
        backoff = self._reconnect_initial
        failures = 0
        frame_period: float | None = None
        next_due = time.monotonic()

        while not self._stop.is_set():
            # --- переподключение
            if not self.source.is_opened:
                if not self.source.is_live:
                    self._set_status(ReaderStatus.ERROR, f"Файл закрыт: {self.source.name}")
                    return
                try:
                    self.source.open()
                    backoff = self._reconnect_initial
                    failures = 0
                except VideoSourceError as exc:
                    self._set_status(ReaderStatus.RECONNECTING, str(exc))
                    log.warning("%s. Повтор через %.0f с", exc, backoff)
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, self._reconnect_max)
                    continue

            # --- команды
            with self._cond:
                restart = self._restart_requested
                self._restart_requested = False
                paused = self._paused
            if restart and isinstance(self.source, FileSource):
                self.source.rewind()
                next_due = time.monotonic()
                log.info("Видео запущено сначала (прогон %d)", self.source.rewinds + 1)
            if paused:
                self._stop.wait(0.05)
                next_due = time.monotonic()
                continue

            # --- темп воспроизведения файла
            if not self.source.is_live:
                if frame_period is None:
                    frame_period = 1.0 / (self.source.native_fps or 25.0)
                delay = next_due - time.monotonic()
                if delay > 0:
                    self._stop.wait(delay)
                # Если сильно отстали (например, ПК был занят) — не пытаемся «догонять»
                next_due = max(next_due + frame_period, time.monotonic() - 1.0)

            # --- чтение
            frame = self.source.read()
            if frame is None:
                if isinstance(self.source, FileSource) and self.source.finished:
                    log.info("Видео закончилось: %s", self.source.name)
                    self._set_status(ReaderStatus.FINISHED)
                    # Ждём перезапуска клавишей R или остановки
                    with self._cond:
                        while not self._stop.is_set() and not self._restart_requested:
                            self._cond.wait(0.5)
                    continue
                failures += 1
                if failures >= self.MAX_READ_FAILURES:
                    log.warning(
                        "Источник %s перестал отдавать кадры, переподключаюсь", self.source.name
                    )
                    self.source.release()
                    failures = 0
                else:
                    self._stop.wait(0.02)
                continue

            failures = 0
            self._publish(frame)
