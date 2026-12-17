"""Движок событий: превращает поток кадров с треками в события о покупателях.

События, которые честно следуют из трекинга:

- CUSTOMER_DETECTED — у человека появился подтверждённый номер покупателя;
- CUSTOMER_LEFT_VIEW — подтверждённый покупатель не виден дольше порога.

И события по роли камеры (см. roles.py):

- ENTERED_STORE / EXITED_STORE — камера у входа;
- APPROACHED_CHECKOUT — камера над кассой.

«Пропал из кадра» ≠ «вышел из магазина»: человек мог зайти за стеллаж или
в слепую зону. Выход фиксируется только камерой у входа.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from smartvision_contracts import EventType

from smartvision_core.actions import ActionAnalyzer, ActionEvent
from smartvision_core.events.roles import RoleAnalyzer, RoleConfig, RoleTrack
from smartvision_core.pipeline import FrameAnalysis, TrackedPerson

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CustomerEvent:
    event_id: uuid.UUID
    type: EventType
    #: Время события (UTC, с часовым поясом)
    occurred_at: datetime
    session_id: uuid.UUID
    customer_number: int
    confidence: float | None
    #: x1, y1, x2, y2 в пикселях frame
    bbox: tuple[float, float, float, float] | None
    #: Кадр для снимка (только чтение, не изменять)
    frame: np.ndarray | None = field(repr=False, compare=False)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _ActiveCustomer:
    number: int
    first_seen: datetime
    last_seen: datetime
    last_frame: np.ndarray
    last_bbox: tuple[float, float, float, float]
    last_confidence: float
    role: RoleTrack = field(default_factory=RoleTrack)


class EventEngine:
    """Хранит состояние покупателей одной камеры внутри сессии и выдаёт события."""

    def __init__(
        self,
        left_view_after_seconds: float = 3.0,
        roles: RoleConfig | None = None,
        actions: ActionAnalyzer | None = None,
    ) -> None:
        if left_view_after_seconds <= 0:
            raise ValueError("left_view_after_seconds должен быть > 0")
        self._left_after = timedelta(seconds=left_view_after_seconds)
        self._roles = RoleAnalyzer(roles or RoleConfig())
        #: Экспериментальный анализ действий с товаром (None — выключен)
        self._actions = actions
        self._active: dict[int, _ActiveCustomer] = {}
        self.session_id = uuid.uuid4()

    @property
    def active_customers(self) -> list[int]:
        return sorted(self._active)

    def dwell_seconds(self) -> dict[int, float]:
        """Сколько секунд каждый активный покупатель уже в кадре (по времени кадров)."""
        return {
            number: (active.last_seen - active.first_seen).total_seconds()
            for number, active in sorted(self._active.items())
        }

    def update(self, analysis: FrameAnalysis, captured_at: datetime) -> list[CustomerEvent]:
        """Обрабатывает результат анализа кадра. captured_at — время кадра (UTC)."""
        if captured_at.tzinfo is None:
            raise ValueError("captured_at должен содержать часовой пояс")
        events: list[CustomerEvent] = []
        seen: set[int] = set()
        height, width = analysis.frame.shape[:2]

        for person in analysis.confirmed:
            number = person.customer_number
            assert number is not None
            seen.add(number)
            active = self._active.get(number)
            if active is None:
                active = self._activate(person, analysis.frame, captured_at)
                self._active[number] = active
                events.append(self._detected_event(person, analysis.frame, captured_at))
            else:
                active.last_seen = captured_at
                active.last_frame = analysis.frame
                active.last_bbox = person.xyxy
                active.last_confidence = person.confidence
            for kind in self._roles.observe(active.role, person.xyxy, width, height, captured_at):
                event_type = (
                    EventType.ENTERED_STORE if kind == "entered" else EventType.APPROACHED_CHECKOUT
                )
                events.append(self._role_event(event_type, active))
            if self._actions is not None:
                found = self._actions.observe(
                    number,
                    person.xyxy,
                    person.keypoints,
                    analysis.containers,
                    analysis.frame,
                    captured_at,
                )
                events += [self._action_event(a) for a in found]

        for number in [n for n in self._active if n not in seen]:
            active = self._active[number]
            if captured_at - active.last_seen > self._left_after:
                del self._active[number]
                events.append(self._left_event(active))
                if self._roles.left(active.role):
                    events.append(self._role_event(EventType.EXITED_STORE, active, dwell=True))
                if self._actions is not None:
                    found = self._actions.forget(number, captured_at)
                    events += [self._action_event(a) for a in found]
        return events

    def reset(self) -> None:
        """Новая сессия (перезапуск видео): номера покупателей начнутся заново."""
        self._active.clear()
        if self._actions is not None:
            self._actions.reset()
        self.session_id = uuid.uuid4()

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _activate(person: TrackedPerson, frame: np.ndarray, at: datetime) -> _ActiveCustomer:
        assert person.customer_number is not None
        return _ActiveCustomer(
            number=person.customer_number,
            first_seen=at,
            last_seen=at,
            last_frame=frame,
            last_bbox=person.xyxy,
            last_confidence=person.confidence,
        )

    def _detected_event(
        self, person: TrackedPerson, frame: np.ndarray, at: datetime
    ) -> CustomerEvent:
        assert person.customer_number is not None
        return CustomerEvent(
            event_id=uuid.uuid4(),
            type=EventType.CUSTOMER_DETECTED,
            occurred_at=at,
            session_id=self.session_id,
            customer_number=person.customer_number,
            confidence=round(person.confidence, 3),
            bbox=person.xyxy,
            frame=frame,
        )

    def _role_event(
        self, event_type: EventType, active: _ActiveCustomer, dwell: bool = False
    ) -> CustomerEvent:
        details: dict[str, Any] = {}
        if dwell:
            details["dwell_seconds"] = round(
                (active.last_seen - active.first_seen).total_seconds(), 1
            )
        return CustomerEvent(
            event_id=uuid.uuid4(),
            type=event_type,
            occurred_at=active.last_seen,
            session_id=self.session_id,
            customer_number=active.number,
            confidence=round(active.last_confidence, 3),
            bbox=active.last_bbox,
            frame=active.last_frame,
            details=details,
        )

    def _action_event(self, action: ActionEvent) -> CustomerEvent:
        return CustomerEvent(
            event_id=uuid.uuid4(),
            type=action.type,
            occurred_at=action.occurred_at,
            session_id=self.session_id,
            customer_number=action.customer_number,
            confidence=None,
            bbox=action.bbox,
            frame=action.frame,
            details=dict(action.details),
        )

    def _left_event(self, active: _ActiveCustomer) -> CustomerEvent:
        dwell = (active.last_seen - active.first_seen).total_seconds()
        return CustomerEvent(
            event_id=uuid.uuid4(),
            type=EventType.CUSTOMER_LEFT_VIEW,
            # Время последнего появления в кадре, а не момент, когда мы это поняли
            occurred_at=active.last_seen,
            session_id=self.session_id,
            customer_number=active.number,
            confidence=round(active.last_confidence, 3),
            bbox=active.last_bbox,
            frame=active.last_frame,
            details={"dwell_seconds": round(dwell, 1)},
        )
