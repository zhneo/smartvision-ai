"""Запуск Telegram-бота внутри Backend на python-telegram-bot.

Бот получает обновления методом long polling: не нужен публичный адрес и
HTTPS — подходит для домашней проверки и для сервера за NAT. На одном токене
может работать только один экземпляр Backend.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.error import (
    BadRequest,
    ChatMigrated,
    Conflict,
    Forbidden,
    InvalidToken,
    NetworkError,
    RetryAfter,
    TelegramError,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from smartvision_backend.settings import BackendSettings
from smartvision_backend.storage import SnapshotStorage
from smartvision_backend.telegram.bot import BotLogic, Reply
from smartvision_backend.telegram.linking import ChatInfo
from smartvision_backend.telegram.sender import (
    BadContent,
    ChatMoved,
    ChatUnavailable,
    NotificationSender,
    RetryLater,
    TemporaryError,
)

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand("status", "Состояние магазина"),
    BotCommand("settings", "Какие уведомления присылать"),
    BotCommand("link", "Подключить магазин по коду"),
    BotCommand("stop", "Отключить уведомления"),
    BotCommand("help", "Справка"),
]


def _seconds(value: int | float | timedelta) -> float:
    return value.total_seconds() if isinstance(value, timedelta) else float(value)


class PTBGateway:
    """Отправка сообщений через python-telegram-bot с переводом ошибок."""

    def __init__(self, bot) -> None:
        self.bot = bot

    async def send(self, chat_id: int, text: str, photo: bytes | None) -> None:
        try:
            if photo:
                await self.bot.send_photo(chat_id, photo=photo, caption=text)
            else:
                await self.bot.send_message(chat_id, text)
        except RetryAfter as exc:
            raise RetryLater(_seconds(exc.retry_after)) from exc
        except ChatMigrated as exc:
            raise ChatMoved(exc.new_chat_id) from exc
        except Forbidden as exc:
            raise ChatUnavailable(exc.message) from exc
        except BadRequest as exc:  # BadRequest наследует NetworkError — ловим раньше
            if "chat not found" in exc.message.lower():
                raise ChatUnavailable(exc.message) from exc
            raise BadContent(exc.message) from exc
        except TelegramError as exc:
            raise TemporaryError(str(exc)) from exc


def _chat(update: Update) -> ChatInfo:
    chat = update.effective_chat
    return ChatInfo(id=chat.id, type=chat.type, title=chat.effective_name or str(chat.id))


def _markup(reply: Reply) -> InlineKeyboardMarkup | None:
    if not reply.buttons:
        return None
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text, callback_data=data) for text, data in row]
            for row in reply.buttons
        ]
    )


async def _answer(message: Message | None, reply: Reply | None) -> None:
    if message is not None and reply is not None:
        await message.reply_text(reply.text, reply_markup=_markup(reply))


class TelegramService:
    def __init__(
        self,
        token: str,
        sessions: async_sessionmaker[AsyncSession],
        storage: SnapshotStorage,
        settings: BackendSettings,
    ) -> None:
        self._token = token
        self.sessions = sessions
        self.storage = storage
        self.settings = settings
        self.logic = BotLogic(sessions, settings)
        self.sender: NotificationSender | None = None
        self.username: str | None = None
        self._task: asyncio.Task | None = None
        self._last_poll_warning = 0.0

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="telegram")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def wake(self) -> None:
        if self.sender:
            self.sender.wake()

    def deep_link(self, code: str) -> str | None:
        return f"https://t.me/{self.username}?start={code}" if self.username else None

    # --- работа бота

    def _build(self) -> Application:
        app = (
            Application.builder()
            .token(self._token)
            .base_url(self.settings.telegram_api_url)
            .build()
        )
        logic = self.logic

        async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.start(_chat(update), context.args))

        async def link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.link(_chat(update), context.args))

        async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.status(_chat(update)))

        async def settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.settings_menu(_chat(update)))

        async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.stop(_chat(update)))

        async def help_(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            await _answer(update.effective_message, await logic.help(_chat(update)))

        async def text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            message = update.effective_message
            await _answer(message, await logic.text(_chat(update), message.text or ""))

        async def button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            query = update.callback_query
            reply = await logic.toggle(_chat(update), query.data or "")
            await query.answer()
            if reply is not None:
                with contextlib.suppress(BadRequest):  # «message is not modified»
                    await query.edit_message_text(reply.text, reply_markup=_markup(reply))

        async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
            # Содержимое сообщений не логируем — только ошибку
            if isinstance(context.error, NetworkError):
                log.warning("Telegram: ошибка сети: %s", context.error)
            else:
                log.error("Ошибка обработки команды бота", exc_info=context.error)

        app.add_handler(CommandHandler("start", start))
        app.add_handler(CommandHandler("link", link))
        app.add_handler(CommandHandler("status", status))
        app.add_handler(CommandHandler("settings", settings_menu))
        app.add_handler(CommandHandler("stop", stop))
        app.add_handler(CommandHandler("help", help_))
        app.add_handler(CallbackQueryHandler(button))
        app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, text)
        )
        app.add_error_handler(on_error)
        return app

    def _polling_error(self, exc: TelegramError) -> None:
        """Ошибки получения обновлений: одна строка в минуту вместо трассировки каждые 3 с."""
        now = time.monotonic()
        if now - self._last_poll_warning < 60:
            return
        self._last_poll_warning = now
        if isinstance(exc, Conflict):
            log.error(
                "Этот токен бота уже используется другим запущенным Backend. "
                "Остановите второй экземпляр."
            )
        else:
            log.warning("Нет связи с Telegram (%s), бот повторяет попытки", exc)

    async def _run(self) -> None:
        delay = 5.0
        while True:
            app = self._build()
            try:
                await app.initialize()
                break
            except InvalidToken:
                log.error("Неверный SVB_TELEGRAM_BOT_TOKEN: Telegram-бот выключен")
                return
            except TelegramError as exc:
                log.warning("Telegram недоступен (%s), повтор через %.0f с", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 300)

        self.username = app.bot.username
        try:
            with contextlib.suppress(TelegramError):
                await app.bot.set_my_commands(COMMANDS)
            await app.start()
            await app.updater.start_polling(
                allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY],
                error_callback=self._polling_error,
            )
            self.sender = NotificationSender(
                self.sessions, self.storage, PTBGateway(app.bot), self.settings
            )
            log.info("Telegram-бот @%s запущен", self.username)
            await self.sender.run()
        finally:
            self.sender = None
            with contextlib.suppress(Exception):
                if app.updater and app.updater.running:
                    await app.updater.stop()
                if app.running:
                    await app.stop()
                await app.shutdown()
