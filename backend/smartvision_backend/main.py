"""FastAPI-приложение SmartVision AI Backend.

Запуск: python -m smartvision_backend serve
Документация API: http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from smartvision_backend import __version__, migrate
from smartvision_backend.api import agent, events, meta, telegram
from smartvision_backend.db import create_engine, create_session_factory
from smartvision_backend.services.retention import retention_loop
from smartvision_backend.settings import BackendSettings, get_settings
from smartvision_backend.storage import SnapshotStorage
from smartvision_backend.telegram.service import TelegramService

log = logging.getLogger(__name__)
# httpx пишет в лог адреса запросов, а в адресе Telegram API есть токен бота
logging.getLogger("httpx").setLevel(logging.WARNING)


class UTF8JSONResponse(JSONResponse):
    """Явный charset: Windows PowerShell 5.1 без него читает русский текст как Latin-1."""

    media_type = "application/json; charset=utf-8"


def create_app(
    settings: BackendSettings | None = None, run_background_jobs: bool = True
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.auto_migrate:
            # Alembic запускает свой event loop — выполняем в отдельном потоке
            await asyncio.to_thread(migrate.upgrade, settings.database_url)
        engine = create_engine(settings.database_url)
        app.state.settings = settings
        app.state.sessions = create_session_factory(engine)
        app.state.storage = SnapshotStorage(settings.media_dir)
        if settings.admin_token is None:
            log.warning("SVB_ADMIN_TOKEN не задан: API истории событий недоступно")

        telegram = None
        if settings.telegram_bot_token is not None and run_background_jobs:
            telegram = TelegramService(
                settings.telegram_bot_token.get_secret_value(),
                app.state.sessions,
                app.state.storage,
                settings,
            )
            telegram.start()
        elif settings.telegram_bot_token is None:
            log.info("SVB_TELEGRAM_BOT_TOKEN не задан: Telegram-бот выключен")
        app.state.telegram = telegram

        task = None
        if run_background_jobs:
            task = asyncio.create_task(
                retention_loop(
                    app.state.sessions,
                    app.state.storage,
                    settings.retention_days,
                    settings.retention_check_minutes,
                ),
                name="retention",
            )
        log.info(
            "Backend запущен: БД %s, снимки в %s, хранение %d дн.",
            "SQLite" if settings.is_sqlite else "PostgreSQL",
            app.state.storage.root,
            settings.retention_days,
        )
        try:
            yield
        finally:
            if telegram:
                await telegram.stop()
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await engine.dispose()

    app = FastAPI(
        title="SmartVision AI Backend",
        version=__version__,
        description=(
            "API системы видеоаналитики SmartVision AI.\n\n"
            "* **agent** — приём событий от Agent (ключ магазина `sva_...`)\n"
            "* **events** — история событий и снимки (токен администратора `svadm_...`)\n"
            "* **telegram** — коды подключения и подписки чатов (токен администратора)"
        ),
        lifespan=lifespan,
        default_response_class=UTF8JSONResponse,
    )
    app.include_router(meta.router)
    app.include_router(agent.router)
    app.include_router(events.router)
    app.include_router(telegram.router)
    return app
