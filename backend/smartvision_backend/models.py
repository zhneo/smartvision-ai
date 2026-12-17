"""Таблицы базы данных.

Каждая бизнес-таблица содержит store_id: данные магазинов изолированы друг
от друга. Пользователи, роли и подписки Telegram появятся на этапах 3–4.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Float, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from smartvision_backend.db import Base, UTCDateTime, utcnow


class Store(Base):
    __tablename__ = "stores"

    #: Публичный store_id. UUID, чтобы ID магазинов нельзя было перебрать.
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    cameras: Mapped[list[Camera]] = relationship(back_populates="store")


class AgentCredential(Base):
    """Ключ SmartVision Agent. В БД только хеш: сам ключ показывается один раз."""

    __tablename__ = "agent_credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    #: Первые символы ключа — чтобы отличать ключи в списке, не раскрывая их
    key_prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Camera(Base):
    __tablename__ = "cameras"
    __table_args__ = (UniqueConstraint("store_id", "camera_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    #: Ключ камеры в настройках Agent (SV_CAMERA_KEY), например «cam-1»
    camera_key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_event_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    store: Mapped[Store] = relationship(back_populates="cameras")


class Customer(Base):
    """Временный покупатель: номер внутри одной сессии отслеживания одной камеры.

    Не связан с личностью. Удаляется вместе с событиями по сроку хранения.
    """

    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("camera_id", "session_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    number: Mapped[int] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_store_occurred", "store_id", "occurred_at"),)

    #: event_id, который сгенерировал Agent (повторная отправка не создаёт дубликат)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(40), index=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    confidence: Mapped[float | None] = mapped_column(Float)
    bbox: Mapped[dict[str, float] | None] = mapped_column(JSON)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    #: Путь к снимку относительно SVB_MEDIA_DIR
    snapshot_path: Mapped[str | None] = mapped_column(String(300))

    camera: Mapped[Camera] = relationship(lazy="joined")
    customer: Mapped[Customer] = relationship(lazy="joined")
