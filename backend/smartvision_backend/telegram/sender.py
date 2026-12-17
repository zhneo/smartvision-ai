"""Фоновая отправка уведомлений из очереди (таблица notifications).

* Устаревшие уведомления (старше SVB_TELEGRAM_MAX_DELAY_MINUTES) не отправляются:
  после долгого обрыва связи чат не засыпает пачкой старых событий.
* Темп отправки учитывает лимиты Telegram: 1 сообщение в секунду в личный чат,
  20 в минуту в группу.
* Если бот заблокирован или удалён из группы — подписка удаляется.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from smartvision_backend.db import utcnow
from smartvision_backend.models import Notification, TelegramSubscription
from smartvision_backend.settings import BackendSettings
from smartvision_backend.storage import SnapshotError, SnapshotStorage
from smartvision_backend.telegram import linking
from smartvision_backend.telegram.texts import format_notification

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
PRIVATE_INTERVAL = 1.05
GROUP_INTERVAL = 3.1
_BATCH = 50


# --- Ошибки отправки (адаптер библиотеки Telegram переводит свои ошибки в эти)


class DeliveryError(Exception):
    pass


class RetryLater(DeliveryError):
    """Telegram просит подождать (превышен лимит)."""

    def __init__(self, seconds: float) -> None:
        super().__init__(f"повторить через {seconds:.0f} с")
        self.seconds = seconds


class ChatUnavailable(DeliveryError):
    """Бот заблокирован, удалён из группы или чат не существует."""


class ChatMoved(DeliveryError):
    """Группа стала супергруппой с новым chat_id."""

    def __init__(self, new_chat_id: int) -> None:
        super().__init__(f"чат перенесён в {new_chat_id}")
        self.new_chat_id = new_chat_id


class BadContent(DeliveryError):
    """Telegram отклонил сообщение (например, не смог обработать фото)."""


class TemporaryError(DeliveryError):
    """Сеть, таймаут, ошибка сервера Telegram."""


class TelegramGateway(Protocol):
    async def send(self, chat_id: int, text: str, photo: bytes | None) -> None: ...


class NotificationSender:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        storage: SnapshotStorage,
        gateway: TelegramGateway,
        settings: BackendSettings,
    ) -> None:
        self.sessions = sessions
        self.storage = storage
        self.gateway = gateway
        self.settings = settings
        self._wake = asyncio.Event()
        self._next_allowed: dict[int, float] = {}
        self._sent_times: dict[int, deque[float]] = defaultdict(deque)
        self._skipped: dict[int, int] = defaultdict(int)
        self._paused_until = 0.0

    def wake(self) -> None:
        """Сообщить о новых уведомлениях (вызывается после приёма события)."""
        self._wake.set()

    async def run(self) -> None:
        while True:
            try:
                await self.process_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Ошибка отправки уведомлений Telegram")
            self._wake.clear()
            # Короткий интервал: ждём темпа отправки или новых событий
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=1.0)

    async def process_once(self) -> int:
        """Отправляет всё, что можно отправить сейчас. Возвращает число отправленных."""
        if time.monotonic() < self._paused_until:
            return 0
        now = utcnow()
        sent = 0
        async with self.sessions() as session:
            items = (
                await session.scalars(
                    select(Notification)
                    .where(Notification.status == "pending", Notification.next_attempt_at <= now)
                    .order_by(Notification.created_at, Notification.id)
                    .limit(_BATCH)
                )
            ).all()
            stores_per_chat: dict[int, int] = {}
            removed: set[int] = set()
            for item in items:
                if time.monotonic() < self._paused_until:
                    break
                chat_id = item.subscription.chat_id
                if item.subscription_id in removed:
                    continue
                if time.monotonic() < self._next_allowed.get(chat_id, 0.0):
                    continue  # этот чат подождёт, отправляем в другие
                if chat_id not in stores_per_chat:
                    stores_per_chat[chat_id] = await session.scalar(
                        select(func.count(TelegramSubscription.id)).where(
                            TelegramSubscription.chat_id == chat_id
                        )
                    )
                try:
                    if await self._deliver(session, item, now, stores_per_chat[chat_id] > 1):
                        sent += 1
                except ChatUnavailable as exc:
                    log.warning("Чат %s недоступен (%s): подписка удалена", chat_id, exc)
                    removed.add(item.subscription_id)
                    session.expunge(item)
                    # Уведомления этой подписки удалятся каскадом
                    await session.execute(
                        delete(TelegramSubscription).where(
                            TelegramSubscription.id == item.subscription_id
                        )
                    )
                await session.commit()
        return sent

    async def _deliver(
        self, session: AsyncSession, item: Notification, now: datetime, many_stores: bool
    ) -> bool:
        event, sub = item.event, item.subscription
        chat_id = sub.chat_id
        max_delay = timedelta(minutes=self.settings.telegram_max_delay_minutes)
        if event.occurred_at < now - max_delay:
            item.status = "expired"
            return False
        if self._over_rate_limit(chat_id):
            item.status = "skipped"
            self._skipped[chat_id] += 1
            return False

        text = format_notification(
            event,
            self.settings.tz,
            now,
            store_name=sub.store.name if many_stores else None,
            skipped=self._skipped[chat_id],
        )
        photo = self._load_photo(event.snapshot_path)
        item.attempts += 1
        try:
            try:
                await self.gateway.send(chat_id, text, photo)
            except BadContent:
                if photo is None:
                    raise
                log.warning("Telegram не принял снимок, отправляем уведомление без фото")
                await self.gateway.send(chat_id, text, None)
        except RetryLater as exc:
            self._paused_until = time.monotonic() + exc.seconds
            item.next_attempt_at = now + timedelta(seconds=exc.seconds)
            item.attempts -= 1  # не наша ошибка — попытку не считаем
            log.warning("Telegram ограничил отправку, пауза %.0f с", exc.seconds)
            return False
        except ChatMoved as exc:
            await linking.move_chat(session, chat_id, exc.new_chat_id)
            item.attempts -= 1
            return False
        except ChatUnavailable:
            raise
        except DeliveryError as exc:
            item.last_error = str(exc)[:300]
            if item.attempts >= MAX_ATTEMPTS or isinstance(exc, BadContent):
                item.status = "failed"
                log.error("Уведомление %s не отправлено: %s", item.id, exc)
            else:
                item.next_attempt_at = now + timedelta(seconds=5 * 2**item.attempts)
            return False

        item.status = "sent"
        item.sent_at = utcnow()
        item.last_error = None
        self._skipped[chat_id] = 0
        self._sent_times[chat_id].append(time.monotonic())
        interval = PRIVATE_INTERVAL if chat_id > 0 else GROUP_INTERVAL
        self._next_allowed[chat_id] = time.monotonic() + interval
        return True

    def _over_rate_limit(self, chat_id: int) -> bool:
        sent = self._sent_times[chat_id]
        cutoff = time.monotonic() - 60
        while sent and sent[0] < cutoff:
            sent.popleft()
        return len(sent) >= self.settings.telegram_max_per_minute

    def _load_photo(self, relative: str | None) -> bytes | None:
        if not relative or not self.settings.telegram_send_photos:
            return None
        try:
            return self.storage.resolve(relative).read_bytes()
        except (OSError, SnapshotError):
            return None
