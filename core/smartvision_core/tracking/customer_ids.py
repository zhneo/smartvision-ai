"""Временные номера покупателей: «Покупатель №001».

Номер — это просто порядковый номер трека в текущей сессии. Он не связан с
личностью, не сохраняется между запусками и сбрасывается при перезапуске видео.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass


def format_customer(number: int, short: bool = False) -> str:
    """format_customer(1) → 'Покупатель №001'; short=True → '#001'."""
    return f"#{number:03d}" if short else f"Покупатель №{number:03d}"


@dataclass(slots=True)
class _Entry:
    frames_seen: int
    last_seen: float
    number: int | None = None


class CustomerIdRegistry:
    """Сопоставляет внутренние ID трекера с номерами покупателей.

    Номер выдаётся только после того, как трек виден min_frames_to_confirm
    обработанных кадров подряд или с перерывами. Ложная детекция на 1–2 кадра
    номер не получит и не «съест» его.
    """

    def __init__(
        self,
        min_frames_to_confirm: int = 3,
        forget_after_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if min_frames_to_confirm < 1:
            raise ValueError("min_frames_to_confirm должен быть >= 1")
        self._min_frames = min_frames_to_confirm
        self._forget_after = forget_after_seconds
        self._clock = clock
        self._entries: dict[int, _Entry] = {}
        self._next_number = 1

    def update(self, track_ids: Iterable[int]) -> dict[int, int | None]:
        """Отмечает треки текущего кадра.

        Возвращает track_id → номер покупателя (None — трек ещё не подтверждён).
        """
        now = self._clock()
        result: dict[int, int | None] = {}
        for track_id in track_ids:
            entry = self._entries.get(track_id)
            if entry is None:
                entry = self._entries[track_id] = _Entry(frames_seen=0, last_seen=now)
            entry.frames_seen += 1
            entry.last_seen = now
            if entry.number is None and entry.frames_seen >= self._min_frames:
                entry.number = self._next_number
                self._next_number += 1
            result[track_id] = entry.number
        self._forget_stale(now)
        return result

    def number_for(self, track_id: int) -> int | None:
        entry = self._entries.get(track_id)
        return entry.number if entry else None

    @property
    def confirmed_count(self) -> int:
        """Сколько покупателей получили номер за сессию."""
        return self._next_number - 1

    def reset(self) -> None:
        """Новая сессия: нумерация снова с №001."""
        self._entries.clear()
        self._next_number = 1

    def _forget_stale(self, now: float) -> None:
        stale = [tid for tid, e in self._entries.items() if now - e.last_seen > self._forget_after]
        for tid in stale:
            del self._entries[tid]
