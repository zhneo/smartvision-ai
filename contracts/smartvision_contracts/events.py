"""Типы событий и формат события, которое Agent отправляет на Backend."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, Field, field_validator


class EventType(StrEnum):
    # --- Реализовано (этап 2): определяется по трекингу людей
    CUSTOMER_DETECTED = "customer_detected"
    CUSTOMER_LEFT_VIEW = "customer_left_view"

    # --- Этап 5: определяются по роли камеры (вход, касса) и анализу действий
    ENTERED_STORE = "entered_store"
    TOOK_ITEM = "took_item"
    RETURNED_ITEM = "returned_item"
    PUT_IN_BASKET = "put_in_basket"
    APPROACHED_CHECKOUT = "approached_checkout"
    EXITED_STORE = "exited_store"
    UNCERTAIN_ACTION = "uncertain_action"


@dataclass(frozen=True, slots=True)
class EventTypeInfo:
    title: str
    emoji: str
    #: Умеет ли система уже определять это событие
    implemented: bool
    #: Экспериментальное: точность не проверена на записях конкретного магазина
    experimental: bool = False


EVENT_TYPE_INFO: dict[EventType, EventTypeInfo] = {
    EventType.CUSTOMER_DETECTED: EventTypeInfo("Покупатель появился в кадре", "🟢", True),
    EventType.CUSTOMER_LEFT_VIEW: EventTypeInfo("Покупатель пропал из кадра", "⚪", True),
    EventType.ENTERED_STORE: EventTypeInfo("Покупатель вошёл в магазин", "🚶", True),
    EventType.TOOK_ITEM: EventTypeInfo("Покупатель взял товар с полки", "🛒", True, True),
    EventType.RETURNED_ITEM: EventTypeInfo("Покупатель вернул товар на полку", "↩️", True, True),
    EventType.PUT_IN_BASKET: EventTypeInfo("Покупатель положил товар в корзину", "🧺", True, True),
    EventType.APPROACHED_CHECKOUT: EventTypeInfo("Покупатель подошёл к кассе", "🛒", True),
    EventType.EXITED_STORE: EventTypeInfo("Покупатель вышел из магазина", "🚪", True),
    EventType.UNCERTAIN_ACTION: EventTypeInfo(
        "Действие не удалось определить уверенно", "❔", True, True
    ),
}


class BoundingBox(BaseModel):
    """Рамка человека в пикселях снимка."""

    x1: float = Field(ge=0)
    y1: float = Field(ge=0)
    x2: float = Field(ge=0)
    y2: float = Field(ge=0)


class EventIn(BaseModel):
    """Событие от Agent. Отправляется вместе с JPEG-снимком (если он есть)."""

    #: Генерирует Agent. Повторная отправка того же события не создаёт дубликат.
    event_id: uuid.UUID
    type: EventType
    occurred_at: AwareDatetime

    #: Ключ камеры внутри магазина, например «cam-1». Магазин определяется по ключу Agent.
    camera_key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    camera_name: str = Field(min_length=1, max_length=120)

    #: Сессия отслеживания: номера покупателей уникальны только внутри неё
    session_id: uuid.UUID
    customer_number: int = Field(ge=1)

    confidence: float | None = Field(default=None, ge=0, le=1)
    bbox: BoundingBox | None = None
    #: Дополнительные данные события (например, длительность пребывания)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def _limit_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 32:
            raise ValueError("Слишком много полей в details")
        return value
