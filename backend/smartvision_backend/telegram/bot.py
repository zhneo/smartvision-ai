"""Логика команд бота. Не зависит от библиотеки Telegram — легко тестировать.

Каждый ответ строится только по подпискам текущего чата: чужие магазины
боту в этом чате недоступны.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as dtime

from smartvision_contracts import EVENT_TYPE_INFO, EventType
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from smartvision_backend.db import utcnow
from smartvision_backend.models import Camera, Customer
from smartvision_backend.settings import BackendSettings
from smartvision_backend.telegram import linking, texts
from smartvision_backend.telegram.linking import ChatInfo, LinkStatus

#: Защита кодов от перебора: не больше 5 неверных попыток за 15 минут на чат
MAX_FAILED_ATTEMPTS = 5
FAILED_WINDOW_SECONDS = 15 * 60

CALLBACK_TOGGLE = "nt:"


@dataclass(slots=True)
class Reply:
    text: str
    #: Строки кнопок: (надпись, callback_data)
    buttons: list[list[tuple[str, str]]] = field(default_factory=list)


class BotLogic:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], settings: BackendSettings
    ) -> None:
        self.sessions = sessions
        self.settings = settings
        self._failures: dict[int, deque[float]] = defaultdict(deque)

    # --- команды

    async def start(self, chat: ChatInfo, args: list[str]) -> Reply:
        if args:
            return await self.link(chat, args)
        async with self.sessions() as session:
            subs = await linking.chat_subscriptions(session, chat.id)
        if not subs:
            return Reply(texts.WELCOME)
        names = ", ".join(f"«{s.store.name}»" for s in subs)
        return Reply(f"Этот чат подключён к магазину {names}.\n\n{texts.HELP}")

    async def help(self, chat: ChatInfo) -> Reply:
        return Reply(texts.WELCOME)

    async def link(self, chat: ChatInfo, args: list[str]) -> Reply:
        if not args:
            return Reply("Укажите код подключения: /link ABCD-2345")
        if self._blocked(chat.id):
            return Reply("Слишком много неверных попыток. Попробуйте через 15 минут.")
        code = linking.normalize_code("".join(args))
        if code is None:
            self._register_failure(chat.id)
            return Reply("❌ Неверный формат кода. Код выглядит так: ABCD-2345")
        async with self.sessions() as session:
            result = await linking.redeem_link_code(
                session, code, chat, self.settings.telegram_default_types
            )
        match result.status:
            case LinkStatus.INVALID:
                self._register_failure(chat.id)
                return Reply(
                    "❌ Код не найден, уже использован или истёк. "
                    "Попросите администратора выдать новый."
                )
            case LinkStatus.ALREADY_LINKED:
                return Reply(f"Этот чат уже подключён к магазину «{result.store_name}».")
        enabled = [texts.NOTIFY_LABELS.get(t, t) for t in result.notify_types]
        notify = ", ".join(enabled).lower() if enabled else "выключены"
        return Reply(
            f"✅ Чат подключён к магазину «{result.store_name}».\n\n"
            f"Уведомления: {notify}.\n"
            "Изменить: /settings\n\n" + texts.HELP
        )

    async def text(self, chat: ChatInfo, text: str) -> Reply | None:
        """Обычное сообщение в личном чате: если похоже на код — подключаем."""
        if linking.normalize_code(text) is not None:
            return await self.link(chat, [text])
        return Reply(texts.WELCOME)

    async def status(self, chat: ChatInfo) -> Reply:
        tz = self.settings.tz
        now = utcnow()
        day_start = datetime.combine(now.astimezone(tz).date(), dtime.min, tzinfo=tz)
        blocks = []
        async with self.sessions() as session:
            subs = await linking.chat_subscriptions(session, chat.id)
            if not subs:
                return Reply(texts.NOT_LINKED)
            for sub in subs:
                cameras = (
                    await session.scalars(
                        select(Camera).where(Camera.store_id == sub.store_id).order_by(Camera.id)
                    )
                ).all()
                today = await session.scalar(
                    select(func.count(Customer.id)).where(
                        Customer.store_id == sub.store_id, Customer.first_seen_at >= day_start
                    )
                )
                lines = [f"🏪 {sub.store.name}"]
                if cameras:
                    lines.append(f"📷 Камер: {len(cameras)}")
                    for cam in cameras:
                        last = (
                            texts.format_time(cam.last_event_at, tz, now)
                            if cam.last_event_at
                            else "событий ещё не было"
                        )
                        lines.append(f"   • {cam.name} — последнее событие: {last}")
                else:
                    lines.append("📷 Камеры ещё не присылали событий")
                lines.append(f"👥 Покупателей в кадре сегодня: {today or 0}")
                enabled = [texts.NOTIFY_LABELS.get(t, t) for t in sub.notify_types]
                lines.append(f"🔔 Уведомления: {', '.join(enabled).lower() or 'выключены'}")
                blocks.append("\n".join(lines))
        note = (
            "Покупатели считаются по временным номерам каждой камеры: "
            "один человек может быть посчитан несколько раз."
        )
        return Reply("\n\n".join(blocks) + "\n\n" + note)

    async def settings_menu(self, chat: ChatInfo) -> Reply:
        async with self.sessions() as session:
            subs = await linking.chat_subscriptions(session, chat.id)
        if not subs:
            return Reply(texts.NOT_LINKED)
        return self._settings_reply(subs[0].notify_types)

    async def toggle(self, chat: ChatInfo, data: str) -> Reply | None:
        """Нажатие кнопки в /settings. None — кнопка устарела или неизвестна."""
        if not data.startswith(CALLBACK_TOGGLE):
            return None
        event_type = data.removeprefix(CALLBACK_TOGGLE)
        if event_type not in texts.NOTIFY_LABELS:
            return None
        async with self.sessions() as session:
            subs = await linking.chat_subscriptions(session, chat.id)
            if not subs:
                return Reply(texts.NOT_LINKED)
            enabled = await linking.toggle_notify_type(session, chat.id, event_type)
        return self._settings_reply(enabled)

    async def stop(self, chat: ChatInfo) -> Reply:
        async with self.sessions() as session:
            names = await linking.unlink_chat(session, chat.id)
        if not names:
            return Reply(texts.NOT_LINKED)
        stores = ", ".join(f"«{n}»" for n in names)
        return Reply(
            f"🔕 Уведомления отключены. Чат отвязан от магазина {stores}.\n"
            "Чтобы подключить снова, нужен новый код подключения."
        )

    # --- вспомогательное

    def _settings_reply(self, enabled: list[str]) -> Reply:
        buttons = []
        for event_type, label in texts.NOTIFY_LABELS.items():
            mark = "✅" if event_type in enabled else "⬜"
            emoji = EVENT_TYPE_INFO[EventType(event_type)].emoji
            buttons.append([(f"{mark} {emoji} {label}", CALLBACK_TOGGLE + event_type)])
        return Reply(
            "🔔 Какие уведомления присылать в этот чат (нажмите, чтобы включить или выключить):"
            f"\n\n{texts.NOT_IMPLEMENTED_NOTE}",
            buttons,
        )

    def _recent_failures(self, chat_id: int) -> deque[float]:
        attempts = self._failures[chat_id]
        cutoff = time.monotonic() - FAILED_WINDOW_SECONDS
        while attempts and attempts[0] < cutoff:
            attempts.popleft()
        return attempts

    def _blocked(self, chat_id: int) -> bool:
        return len(self._recent_failures(chat_id)) >= MAX_FAILED_ATTEMPTS

    def _register_failure(self, chat_id: int) -> None:
        self._recent_failures(chat_id).append(time.monotonic())
