"""Таблицы базы данных.

Каждая бизнес-таблица содержит store_id: данные магазинов изолированы друг
от друга. Пользователь видит только магазины, к которым у него есть доступ.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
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

    # --- Состояние по сигналам Agent (раз в несколько секунд)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: streaming / connecting / reconnecting / paused / finished / error
    status: Mapped[str | None] = mapped_column(String(20))
    #: webcam / file / rtsp
    source_type: Mapped[str | None] = mapped_column(String(10))
    #: Источник без пароля: «Веб-камера 0», «demo.mp4», rtsp://***@10.0.0.5/...
    source_label: Mapped[str | None] = mapped_column(String(300))
    frame_width: Mapped[int | None] = mapped_column(Integer)
    frame_height: Mapped[int | None] = mapped_column(Integer)
    #: Фактическая скорость анализа, кадр/с
    fps: Mapped[float | None] = mapped_column(Float)
    #: Адрес локального просмотра на компьютере Agent (с токеном).
    #: Выдаётся только пользователям этого магазина.
    live_url: Mapped[str | None] = mapped_column(String(500))
    #: Роль камеры по данным Agent: floor / entrance / checkout (этап 5)
    role: Mapped[str | None] = mapped_column(String(16))
    #: Включено ли экспериментальное определение действий с товаром
    actions_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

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


class TelegramLinkCode(Base):
    """Одноразовый код подключения чата Telegram к магазину. В БД только хеш."""

    __tablename__ = "telegram_link_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class TelegramSubscription(Base):
    """Чат Telegram (личный или группа сотрудников), получающий уведомления магазина.

    Хранится только служебная информация о чате сотрудников, не о покупателях.
    """

    __tablename__ = "telegram_subscriptions"
    __table_args__ = (UniqueConstraint("store_id", "chat_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    #: private / group / supergroup
    chat_type: Mapped[str] = mapped_column(String(20))
    #: Название группы или имя пользователя — чтобы администратор видел, кто подключён
    chat_title: Mapped[str] = mapped_column(String(200))
    #: Типы событий, о которых присылать уведомления
    notify_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    store: Mapped[Store] = relationship(lazy="joined")


class Notification(Base):
    """Очередь уведомлений: одно событие → один чат.

    Отправка идёт фоновой задачей, поэтому медленный Telegram не задерживает
    приём событий от Agent, а сбой сети не теряет уведомления.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("event_id", "subscription_id"),
        Index("ix_notifications_pending", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("telegram_subscriptions.id", ondelete="CASCADE"), index=True
    )
    #: pending / sent / failed / expired / skipped
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(String(300))

    event: Mapped[Event] = relationship(lazy="joined")
    subscription: Mapped[TelegramSubscription] = relationship(lazy="joined")


class User(Base):
    """Пользователь Dashboard: владелец или сотрудник магазина, администратор системы."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Хранится в нижнем регистре
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(200))
    #: Администратор видит все магазины
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    #: Растёт при смене пароля — старые сессии перестают действовать
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    stores: Mapped[list[StoreUser]] = relationship(
        back_populates="user", lazy="selectin", cascade="all, delete-orphan"
    )


class StoreUser(Base):
    """Доступ пользователя к магазину. owner — управление, staff — только просмотр."""

    __tablename__ = "store_users"
    __table_args__ = (UniqueConstraint("store_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20), default="staff")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="stores")
    store: Mapped[Store] = relationship(lazy="joined")
