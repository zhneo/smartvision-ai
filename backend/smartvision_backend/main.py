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
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from smartvision_backend import __version__, migrate
from smartvision_backend.api import agent, auth, events, insights, meta, telegram
from smartvision_backend.auth import generate_jwt_secret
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
        if settings.jwt_secret is not None:
            app.state.jwt_secret = settings.jwt_secret.get_secret_value()
        else:
            app.state.jwt_secret = generate_jwt_secret()
            log.warning(
                "SVB_JWT_SECRET не задан: после перезапуска сервера всем придётся войти заново. "
                "Выполните: python -m smartvision_backend bootstrap-local"
            )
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
            "* **auth** — вход в Dashboard (cookie сессии)\n"
            "* **events**, **dashboard** — история, статистика, покупатели, камеры\n"
            "* **telegram** — коды подключения и подписки чатов"
        ),
        lifespan=lifespan,
        default_response_class=UTF8JSONResponse,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    app.include_router(meta.router)
    app.include_router(auth.router)
    app.include_router(agent.router)
    app.include_router(events.router)
    app.include_router(telegram.router)
    app.include_router(insights.router)
    _mount_frontend(app, settings.frontend_dir)
    return app


_NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>SmartVision AI</title>
<body style="font-family:system-ui;max-width:640px;margin:60px auto;line-height:1.5">
<h1>SmartVision AI Backend работает</h1>
<p>Интерфейс Dashboard ещё не собран. В папке проекта выполните:</p>
<pre>cd frontend
npm install
npm run build</pre>
<p>или <code>.\\scripts\\setup.ps1</code>. Документация API: <a href="/docs">/docs</a></p>"""


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Раздаёт собранный React-интерфейс; любые неизвестные адреса — index.html (SPA)."""
    root = dist.expanduser().resolve()
    index = root / "index.html"
    if not index.is_file():

        @app.get("/", include_in_schema=False)
        async def no_frontend() -> HTMLResponse:
            return HTMLResponse(_NO_FRONTEND)

        return

    if (root / "assets").is_dir():
        # Имена файлов в assets содержат хеш — их можно кэшировать надолго
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
