"""Ответы API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EventOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    type: str
    type_title: str
    type_emoji: str
    #: UTC
    occurred_at: datetime
    #: В часовом поясе магазина (SVB_TIMEZONE), для отображения
    occurred_at_local: str
    camera_id: int
    camera_key: str
    camera_name: str
    customer_id: int
    customer_number: int
    customer_label: str
    session_id: uuid.UUID
    confidence: float | None
    bbox: dict[str, float] | None
    details: dict[str, Any]
    #: Цвета одежды по-русски («верх чёрный, низ синий»), приблизительно
    appearance: str | None = None
    snapshot_url: str | None


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    limit: int
    offset: int


class IngestResult(BaseModel):
    event_id: uuid.UUID
    created: bool


class StoreOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime


class CameraOut(BaseModel):
    id: int
    store_id: uuid.UUID
    camera_key: str
    name: str
    last_event_at: datetime | None


class AgentMe(BaseModel):
    store_id: uuid.UUID
    store_name: str
    key_name: str


class EventTypeOut(BaseModel):
    type: str
    title: str
    emoji: str
    implemented: bool


class LinkCodeOut(BaseModel):
    #: Код показывается один раз; в БД хранится только хеш
    code: str
    expires_at: datetime
    #: Ссылка t.me/<бот>?start=<код>, если бот запущен
    deep_link: str | None


class TelegramSubscriptionOut(BaseModel):
    id: int
    store_id: uuid.UUID
    chat_type: str
    chat_title: str
    notify_types: list[str]
    created_at: datetime
