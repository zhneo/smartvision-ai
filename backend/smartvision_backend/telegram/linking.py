"""Коды подключения и подписки чатов Telegram на магазины.

Чат видит только магазины, к которым его подключили кодом: все запросы бота
фильтруются по chat_id через подписки.
"""

from __future__ import annotations

import enum
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from smartvision_contracts import EventType
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from smartvision_backend.db import utcnow
from smartvision_backend.models import (
    Event,
    Notification,
    Store,
    TelegramLinkCode,
    TelegramSubscription,
)
from smartvision_backend.security import hash_key

#: Без похожих символов (0/O, 1/I), чтобы код легко продиктовать. 32^8 ≈ 10^12 вариантов.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


@dataclass(frozen=True, slots=True)
class ChatInfo:
    id: int
    type: str
    title: str


def generate_link_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def format_code(code: str) -> str:
    """ABCD2345 → ABCD-2345 (так удобнее читать)."""
    return f"{code[:4]}-{code[4:]}"


def normalize_code(text: str) -> str | None:
    """Код из сообщения пользователя: регистр, пробелы и дефисы не важны."""
    code = text.strip().upper().replace("-", "").replace(" ", "")
    if len(code) != CODE_LENGTH or any(ch not in CODE_ALPHABET for ch in code):
        return None
    return code


async def create_link_code(
    session: AsyncSession, store_id: uuid.UUID, valid_hours: int
) -> tuple[str, datetime]:
    """Новый одноразовый код. Сам код возвращается один раз, в БД — только хеш."""
    if await session.get(Store, store_id) is None:
        raise LookupError(f"Магазин {store_id} не найден")
    code = generate_link_code()
    expires_at = utcnow() + timedelta(hours=valid_hours)
    session.add(
        TelegramLinkCode(store_id=store_id, code_hash=hash_key(code), expires_at=expires_at)
    )
    await session.commit()
    return code, expires_at


class LinkStatus(enum.Enum):
    LINKED = "linked"
    ALREADY_LINKED = "already_linked"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class LinkResult:
    status: LinkStatus
    store_name: str | None = None
    notify_types: tuple[str, ...] = ()


async def redeem_link_code(
    session: AsyncSession, code: str, chat: ChatInfo, default_notify: list[str]
) -> LinkResult:
    now = utcnow()
    link = await session.scalar(
        select(TelegramLinkCode).where(TelegramLinkCode.code_hash == hash_key(code))
    )
    if link is None or link.used_at is not None or link.expires_at <= now:
        return LinkResult(LinkStatus.INVALID)

    store = await session.get(Store, link.store_id)
    if store is None:
        return LinkResult(LinkStatus.INVALID)
    existing = await session.scalar(
        select(TelegramSubscription).where(
            TelegramSubscription.store_id == store.id, TelegramSubscription.chat_id == chat.id
        )
    )
    if existing is not None:
        # Код не тратим: его можно отдать другому сотруднику
        return LinkResult(LinkStatus.ALREADY_LINKED, store.name, tuple(existing.notify_types))

    # Отмечаем код использованным условным UPDATE: два одновременных запроса
    # с одним кодом не смогут оба его потратить
    claimed = await session.execute(
        update(TelegramLinkCode)
        .where(TelegramLinkCode.id == link.id, TelegramLinkCode.used_at.is_(None))
        .values(used_at=now)
    )
    if claimed.rowcount != 1:
        await session.rollback()
        return LinkResult(LinkStatus.INVALID)

    # Новые чаты наследуют настройки уже подключённых магазинов этого чата
    other = await session.scalar(
        select(TelegramSubscription).where(TelegramSubscription.chat_id == chat.id).limit(1)
    )
    notify = list(other.notify_types) if other else list(default_notify)
    session.add(
        TelegramSubscription(
            store_id=store.id,
            chat_id=chat.id,
            chat_type=chat.type,
            chat_title=chat.title[:200],
            notify_types=notify,
        )
    )
    await session.commit()
    return LinkResult(LinkStatus.LINKED, store.name, tuple(notify))


async def chat_subscriptions(session: AsyncSession, chat_id: int) -> list[TelegramSubscription]:
    return list(
        (
            await session.scalars(
                select(TelegramSubscription)
                .where(TelegramSubscription.chat_id == chat_id)
                .order_by(TelegramSubscription.created_at)
            )
        ).all()
    )


async def unlink_chat(session: AsyncSession, chat_id: int) -> list[str]:
    """Отключает чат от всех магазинов. Возвращает названия магазинов."""
    subs = await chat_subscriptions(session, chat_id)
    names = [s.store.name for s in subs]
    if subs:
        await session.execute(
            delete(TelegramSubscription).where(TelegramSubscription.chat_id == chat_id)
        )
        await session.commit()
    return names


async def toggle_notify_type(session: AsyncSession, chat_id: int, event_type: str) -> list[str]:
    """Включает/выключает тип уведомлений во всех подписках чата. Возвращает новый список."""
    EventType(event_type)  # ValueError для неизвестного типа
    subs = await chat_subscriptions(session, chat_id)
    if not subs:
        return []
    current = set(subs[0].notify_types)
    current.symmetric_difference_update({event_type})
    ordered = [t.value for t in EventType if t.value in current]
    for sub in subs:
        sub.notify_types = ordered
    await session.commit()
    return ordered


async def move_chat(session: AsyncSession, old_chat_id: int, new_chat_id: int) -> None:
    """Группа Telegram превратилась в супергруппу и получила новый chat_id."""
    await session.execute(
        update(TelegramSubscription)
        .where(TelegramSubscription.chat_id == old_chat_id)
        .values(chat_id=new_chat_id, chat_type="supergroup")
    )
    await session.commit()


async def enqueue_notifications(session: AsyncSession, event: Event) -> int:
    """Ставит уведомления о событии в очередь для всех подписанных чатов магазина.

    Вызывается в той же транзакции, что и сохранение события.
    """
    subs = (
        await session.scalars(
            select(TelegramSubscription).where(TelegramSubscription.store_id == event.store_id)
        )
    ).all()
    count = 0
    for sub in subs:
        if event.type in sub.notify_types:
            session.add(Notification(event_id=event.id, subscription_id=sub.id))
            count += 1
    return count
