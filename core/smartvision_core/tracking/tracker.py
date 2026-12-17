"""ByteTrack поверх любого детектора.

Используется реализация BYTETracker из Ultralytics, но на вход она получает
наши Detections, а не результаты YOLO. Поэтому трекер не привязан к конкретной
модели детекции.

Ограничение ByteTrack: он сопоставляет людей только по положению и движению
рамок. Если человек ушёл из кадра дольше, чем на lost_track_seconds, при
возвращении он получит новый ID. Повторная идентификация по внешности (ReID)
планируется позже как отдельный модуль.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np

from smartvision_core.config import TrackerConfig
from smartvision_core.detection.base import Detections


@dataclass(frozen=True, slots=True)
class Track:
    track_id: int
    #: x1, y1, x2, y2
    xyxy: tuple[float, float, float, float]
    confidence: float
    #: Индекс детекции этого кадра, из которой обновлён трек (-1 — трек только предсказан)
    det_index: int = -1


class _ByteTrackInput:
    """Минимальный объект с интерфейсом ultralytics Boxes, который нужен BYTETracker."""

    def __init__(self, xyxy: np.ndarray, conf: np.ndarray) -> None:
        self.xyxy = xyxy
        self.conf = conf
        self.cls = np.zeros(len(conf), dtype=np.float32)

    @property
    def xywh(self) -> np.ndarray:
        xywh = np.empty_like(self.xyxy)
        xywh[:, 0] = (self.xyxy[:, 0] + self.xyxy[:, 2]) / 2
        xywh[:, 1] = (self.xyxy[:, 1] + self.xyxy[:, 3]) / 2
        xywh[:, 2] = self.xyxy[:, 2] - self.xyxy[:, 0]
        xywh[:, 3] = self.xyxy[:, 3] - self.xyxy[:, 1]
        return xywh

    def __len__(self) -> int:
        return len(self.conf)

    def __getitem__(self, index: np.ndarray | slice | int) -> _ByteTrackInput:
        xyxy = self.xyxy[index]
        conf = self.conf[index]
        if xyxy.ndim == 1:
            xyxy = xyxy.reshape(1, 4)
            conf = np.atleast_1d(conf)
        return _ByteTrackInput(xyxy, conf)


class PersonTracker:
    """Присваивает людям на соседних кадрах один и тот же track_id."""

    def __init__(self, config: TrackerConfig, frame_rate: float) -> None:
        self._config = config
        self._frame_rate = max(1, round(frame_rate))
        self._tracker = self._create()

    def _create(self):
        from ultralytics.trackers.byte_tracker import BYTETracker

        # track_buffer — в обработанных кадрах: при 8 кадр/с и 2 с это 16 кадров
        track_buffer = max(1, int(np.ceil(self._config.lost_track_seconds * self._frame_rate)))
        args = SimpleNamespace(
            tracker_type="bytetrack",
            track_high_thresh=self._config.high_threshold,
            track_low_thresh=self._config.low_threshold,
            new_track_thresh=self._config.new_track_threshold,
            track_buffer=track_buffer,
            match_thresh=self._config.match_threshold,
            fuse_score=True,
        )
        return BYTETracker(args)

    def update(self, detections: Detections) -> list[Track]:
        boxes = _ByteTrackInput(
            detections.xyxy.astype(np.float32, copy=False),
            detections.confidence.astype(np.float32, copy=False),
        )
        output = np.asarray(self._tracker.update(boxes))
        tracks: list[Track] = []
        if output.size == 0:
            return tracks
        # Строка вывода: x1, y1, x2, y2, track_id, score, cls, det_index
        for row in output.reshape(-1, output.shape[-1]):
            x1, y1, x2, y2 = (float(v) for v in row[:4])
            det_index = int(row[7]) if len(row) > 7 else -1
            tracks.append(Track(int(row[4]), (x1, y1, x2, y2), float(row[5]), det_index))
        return tracks

    def reset(self) -> None:
        """Полный сброс: новые треки начнутся с ID 1."""
        self._tracker = self._create()
