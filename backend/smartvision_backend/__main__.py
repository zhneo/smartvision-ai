"""Командная строка Backend.

python -m smartvision_backend bootstrap-local      # всё для локальной работы одной командой
python -m smartvision_backend serve                # запустить сервер (http://127.0.0.1:8000/docs)
python -m smartvision_backend create-store "Магазин на Абая"
python -m smartvision_backend stores
python -m smartvision_backend new-agent-key <store_id> [--name "ПК у кассы"]
python -m smartvision_backend revoke-key <префикс ключа>
python -m smartvision_backend users                # пользователи Dashboard
python -m smartvision_backend create-user anna@shop.kz --name "Анна" --store <store_id> --role owner
python -m smartvision_backend set-password admin   # новый пароль (покажет один раз)
python -m smartvision_backend telegram-check       # проверить токен бота и подключённые чаты
python -m smartvision_backend telegram-code [store_id]  # код подключения чата к магазину
python -m smartvision_backend purge                # удалить данные старше срока хранения
python -m smartvision_backend migrate
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid
from pathlib import Path

from sqlalchemy import select

from smartvision_backend import migrate
from smartvision_backend.auth import generate_jwt_secret, generate_password, hash_password
from smartvision_backend.db import create_engine, create_session_factory, utcnow
from smartvision_backend.envfile import read_env_value, set_env_value
from smartvision_backend.models import AgentCredential, Store, StoreUser, User
from smartvision_backend.security import (
    generate_admin_token,
    generate_agent_key,
    hash_key,
    key_prefix,
)
from smartvision_backend.settings import BackendSettings, get_settings

ENV_PATH = Path(".env")


def _setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("alembic").setLevel(logging.WARNING)
    # httpx пишет в лог адреса запросов, а в адресе Telegram API есть токен бота
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def _create_store(settings: BackendSettings, name: str) -> Store:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            store = Store(name=name)
            session.add(store)
            await session.commit()
            return store
    finally:
        await engine.dispose()


async def _new_key(settings: BackendSettings, store_id: uuid.UUID, name: str) -> str:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            if await session.get(Store, store_id) is None:
                raise SystemExit(f"Магазин {store_id} не найден")
            key = generate_agent_key()
            session.add(
                AgentCredential(
                    store_id=store_id, name=name, key_prefix=key_prefix(key), key_hash=hash_key(key)
                )
            )
            await session.commit()
            return key
    finally:
        await engine.dispose()


async def _list_stores(settings: BackendSettings) -> None:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            stores = (await session.scalars(select(Store).order_by(Store.created_at))).all()
            if not stores:
                print(
                    'Магазинов нет. Создайте: python -m smartvision_backend create-store "Название"'
                )
            for store in stores:
                print(f"{store.id}  {store.name}")
                keys = (
                    await session.scalars(
                        select(AgentCredential).where(AgentCredential.store_id == store.id)
                    )
                ).all()
                for key in keys:
                    state = "отозван" if key.revoked_at else "активен"
                    used = (
                        key.last_used_at.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M")
                        if key.last_used_at
                        else "—"
                    )
                    print(
                        f"    ключ {key.key_prefix}…  {key.name}  [{state}, последний раз: {used}]"
                    )
    finally:
        await engine.dispose()


async def _revoke(settings: BackendSettings, prefix: str) -> None:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            keys = (
                await session.scalars(
                    select(AgentCredential).where(
                        AgentCredential.key_prefix.startswith(prefix),
                        AgentCredential.revoked_at.is_(None),
                    )
                )
            ).all()
            if len(keys) != 1:
                raise SystemExit(f"Найдено активных ключей с префиксом '{prefix}': {len(keys)}")
            keys[0].revoked_at = utcnow()
            await session.commit()
            print(f"Ключ {keys[0].key_prefix}… отозван")
    finally:
        await engine.dispose()


async def _agent_key_valid(settings: BackendSettings, key: str) -> bool:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            found = await session.scalar(
                select(AgentCredential.id).where(
                    AgentCredential.key_hash == hash_key(key), AgentCredential.revoked_at.is_(None)
                )
            )
            return found is not None
    finally:
        await engine.dispose()


async def _first_store(settings: BackendSettings) -> Store | None:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await session.scalar(select(Store).order_by(Store.created_at).limit(1))
    finally:
        await engine.dispose()


def cmd_bootstrap_local() -> int:
    """Готовит локальную установку: БД, токен администратора, демо-магазин, ключ Agent в .env."""
    if not ENV_PATH.is_file():
        example = Path(".env.example")
        if not example.is_file():
            raise SystemExit("Не найден .env. Запустите команду из папки проекта.")
        ENV_PATH.write_text(example.read_text(encoding="utf-8-sig"), encoding="utf-8")
        print("Создан .env из .env.example")

    if not read_env_value(ENV_PATH, "SVB_ADMIN_TOKEN"):
        set_env_value(ENV_PATH, "SVB_ADMIN_TOKEN", generate_admin_token())
        print("Создан токен администратора (SVB_ADMIN_TOKEN в .env)")
    if not read_env_value(ENV_PATH, "SVB_JWT_SECRET"):
        set_env_value(ENV_PATH, "SVB_JWT_SECRET", generate_jwt_secret())
        print("Создан ключ подписи сессий Dashboard (SVB_JWT_SECRET в .env)")
    get_settings.cache_clear()
    settings = get_settings()

    migrate.upgrade(settings.database_url)
    print("База данных готова")

    store = asyncio.run(_first_store(settings))
    if store is None:
        store = asyncio.run(_create_store(settings, "Демо-магазин"))
        print(f"Создан магазин «{store.name}» ({store.id})")
    else:
        print(f"Магазин: «{store.name}» ({store.id})")

    current = read_env_value(ENV_PATH, "SV_AGENT_KEY")
    if current and asyncio.run(_agent_key_valid(settings, current)):
        print("Ключ Agent в .env действителен")
    else:
        key = asyncio.run(_new_key(settings, store.id, "Локальный Agent"))
        set_env_value(ENV_PATH, "SV_AGENT_KEY", key)
        print("Создан ключ Agent (SV_AGENT_KEY в .env)")

    if not asyncio.run(_has_users(settings)):
        password = asyncio.run(
            _create_user(settings, "admin", "Администратор", True, None, "owner")
        )
        print("Создан пользователь admin (администратор)")
        _print_password("admin", password)

    print("Готово. Запустите сервер:  python -m smartvision_backend serve")
    print("Dashboard:                 http://127.0.0.1:8000")
    print("Документация API:          http://127.0.0.1:8000/docs")
    return 0


async def _create_user(
    settings: BackendSettings,
    email: str,
    name: str,
    is_admin: bool,
    store_id: uuid.UUID | None,
    role: str,
) -> str:
    """Создаёт пользователя со случайным паролем. Возвращает пароль."""
    email = email.strip().lower()
    password = generate_password()
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            if await session.scalar(select(User.id).where(User.email == email)):
                raise SystemExit(f"Пользователь {email} уже существует")
            if store_id is not None and await session.get(Store, store_id) is None:
                raise SystemExit(f"Магазин {store_id} не найден")
            user = User(
                email=email, name=name, password_hash=hash_password(password), is_admin=is_admin
            )
            session.add(user)
            await session.flush()
            if store_id is not None:
                session.add(StoreUser(store_id=store_id, user_id=user.id, role=role))
            await session.commit()
    finally:
        await engine.dispose()
    return password


async def _set_password(settings: BackendSettings, email: str) -> str:
    password = generate_password()
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            user = await session.scalar(select(User).where(User.email == email.strip().lower()))
            if user is None:
                raise SystemExit(f"Пользователь {email} не найден")
            user.password_hash = hash_password(password)
            user.token_version += 1  # завершить все текущие сессии
            user.is_active = True
            await session.commit()
    finally:
        await engine.dispose()
    return password


async def _list_users(settings: BackendSettings) -> None:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            users = (await session.scalars(select(User).order_by(User.created_at))).all()
            if not users:
                print("Пользователей нет. Выполните: python -m smartvision_backend bootstrap-local")
            for user in users:
                roles = (
                    "администратор (все магазины)"
                    if user.is_admin
                    else ", ".join(f"{link.store.name}: {link.role}" for link in user.stores)
                    or "нет доступа к магазинам"
                )
                state = "" if user.is_active else " [отключён]"
                print(f"{user.email}  {user.name}  — {roles}{state}")
    finally:
        await engine.dispose()


async def _has_users(settings: BackendSettings) -> bool:
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await session.scalar(select(User.id).limit(1)) is not None
    finally:
        await engine.dispose()


def _print_password(login: str, password: str) -> None:
    print("\n" + "=" * 60)
    print("  Вход в Dashboard:  http://127.0.0.1:8000")
    print(f"  Логин:   {login}")
    print(f"  Пароль:  {password}")
    print("  Пароль показывается один раз — сохраните его.")
    print("  Забыли: python -m smartvision_backend set-password " + login)
    print("=" * 60 + "\n")


async def _bot_username(settings: BackendSettings) -> str | None:
    """@username бота по токену или None (токен не задан, неверный, нет сети)."""
    if settings.telegram_bot_token is None:
        return None
    from telegram import Bot
    from telegram.error import TelegramError

    try:
        token = settings.telegram_bot_token.get_secret_value()
        async with Bot(token, base_url=settings.telegram_api_url) as bot:
            return bot.username
    except TelegramError as exc:
        print(f"Не удалось подключиться к Telegram: {exc}")
        return None


async def _telegram_code(settings: BackendSettings, store_id: uuid.UUID | None) -> int:
    from smartvision_backend.telegram.linking import create_link_code, format_code

    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            if store_id is None:
                stores = (await session.scalars(select(Store).limit(2))).all()
                if len(stores) != 1:
                    raise SystemExit(
                        "Укажите store_id (список: python -m smartvision_backend stores)"
                    )
                store_id = stores[0].id
            store = await session.get(Store, store_id)
            if store is None:
                raise SystemExit(f"Магазин {store_id} не найден")
            code, expires_at = await create_link_code(
                session, store_id, settings.telegram_link_code_hours
            )
            store_name = store.name
    finally:
        await engine.dispose()

    expires = expires_at.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M")
    print(f"Код подключения к магазину «{store_name}»:  {format_code(code)}")
    print(f"Одноразовый, действует до {expires}.")
    username = await _bot_username(settings)
    if username:
        print(f"Откройте ссылку в Telegram:  https://t.me/{username}?start={code}")
        print(f"или отправьте код боту @{username}. В группе: /link {format_code(code)}")
    elif settings.telegram_bot_token is None:
        print("SVB_TELEGRAM_BOT_TOKEN не задан — сначала создайте бота (см. README).")
    return 0


async def _telegram_check(settings: BackendSettings) -> int:
    from smartvision_backend.models import TelegramSubscription

    if settings.telegram_bot_token is None:
        print("SVB_TELEGRAM_BOT_TOKEN не задан в .env. Как получить токен — см. README.")
        return 1
    username = await _bot_username(settings)
    if not username:
        return 1
    print(f"Бот работает: @{username}  (https://t.me/{username})")
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            subs = (
                await session.scalars(
                    select(TelegramSubscription).order_by(TelegramSubscription.created_at)
                )
            ).all()
            if not subs:
                print("Подключённых чатов нет. Код: python -m smartvision_backend telegram-code")
            for sub in subs:
                print(
                    f"  [{sub.id}] «{sub.store.name}» → {sub.chat_title} ({sub.chat_type}), "
                    f"уведомления: {', '.join(sub.notify_types) or 'выключены'}"
                )
    finally:
        await engine.dispose()
    return 0


def cmd_serve(host: str, port: int, reload: bool) -> int:
    import uvicorn

    uvicorn.run(
        "smartvision_backend.main:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    _setup_console()
    parser = argparse.ArgumentParser(
        prog="smartvision_backend", description="SmartVision AI Backend"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="запустить сервер")
    # 127.0.0.1 — доступен только с этого компьютера. 0.0.0.0 — из локальной сети.
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true", help="перезапуск при изменении кода")

    sub.add_parser("bootstrap-local", help="подготовить всё для локальной работы")
    sub.add_parser("migrate", help="применить миграции БД")
    sub.add_parser("purge", help="удалить данные старше срока хранения")
    sub.add_parser("stores", help="список магазинов и ключей")

    create = sub.add_parser("create-store", help="создать магазин и ключ Agent")
    create.add_argument("name")

    new_key = sub.add_parser("new-agent-key", help="выпустить ключ Agent для магазина")
    new_key.add_argument("store_id", type=uuid.UUID)
    new_key.add_argument("--name", default="Agent")

    sub.add_parser("users", help="пользователи Dashboard")
    new_user = sub.add_parser("create-user", help="создать пользователя Dashboard")
    new_user.add_argument("email", help="e-mail или логин")
    new_user.add_argument("--name", default="", help="имя для отображения")
    new_user.add_argument("--admin", action="store_true", help="доступ ко всем магазинам")
    new_user.add_argument("--store", type=uuid.UUID, help="магазин (store_id)")
    new_user.add_argument(
        "--role",
        choices=["owner", "staff"],
        default="staff",
        help="owner — управление магазином, staff — только просмотр",
    )
    set_pw = sub.add_parser("set-password", help="выдать пользователю новый пароль")
    set_pw.add_argument("email")

    sub.add_parser("telegram-check", help="проверить токен бота и подключённые чаты")
    tg_code = sub.add_parser("telegram-code", help="код подключения чата Telegram к магазину")
    tg_code.add_argument(
        "store_id", type=uuid.UUID, nargs="?", help="можно не указывать, если магазин один"
    )

    revoke = sub.add_parser("revoke-key", help="отозвать ключ Agent")
    revoke.add_argument("prefix", help="начало ключа, как в списке stores")

    args = parser.parse_args(argv)
    settings = get_settings()

    match args.command:
        case "serve":
            return cmd_serve(args.host, args.port, args.reload)
        case "bootstrap-local":
            return cmd_bootstrap_local()
        case "migrate":
            migrate.upgrade(settings.database_url)
            print("Миграции применены")
        case "purge":
            from smartvision_backend.services.retention import purge_expired
            from smartvision_backend.storage import SnapshotStorage

            async def run_purge():
                engine = create_engine(settings.database_url)
                try:
                    return await purge_expired(
                        create_session_factory(engine),
                        SnapshotStorage(settings.media_dir),
                        settings.retention_days,
                    )
                finally:
                    await engine.dispose()

            migrate.upgrade(settings.database_url)
            result = asyncio.run(run_purge())
            print(
                f"Удалено событий: {result.events}, снимков: {result.snapshots}, "
                f"покупателей: {result.customers}"
            )
        case "stores":
            migrate.upgrade(settings.database_url)
            asyncio.run(_list_stores(settings))
        case "create-store":
            migrate.upgrade(settings.database_url)
            store = asyncio.run(_create_store(settings, args.name))
            key = asyncio.run(_new_key(settings, store.id, "Agent"))
            print(f"Магазин «{store.name}» создан. store_id: {store.id}")
            print("Ключ Agent (показывается один раз, сохраните в .env Agent как SV_AGENT_KEY):")
            print(key)
        case "new-agent-key":
            migrate.upgrade(settings.database_url)
            key = asyncio.run(_new_key(settings, args.store_id, args.name))
            print(f"Ключ Agent (показывается один раз):\n{key}")
        case "revoke-key":
            asyncio.run(_revoke(settings, args.prefix))
        case "users":
            migrate.upgrade(settings.database_url)
            asyncio.run(_list_users(settings))
        case "create-user":
            if not args.admin and args.store is None:
                raise SystemExit("Укажите --store <store_id> или --admin")
            migrate.upgrade(settings.database_url)
            password = asyncio.run(
                _create_user(
                    settings, args.email, args.name or args.email, args.admin, args.store, args.role
                )
            )
            print(f"Пользователь {args.email.strip().lower()} создан")
            _print_password(args.email.strip().lower(), password)
        case "set-password":
            migrate.upgrade(settings.database_url)
            password = asyncio.run(_set_password(settings, args.email))
            print("Пароль изменён, все сессии пользователя завершены")
            _print_password(args.email.strip().lower(), password)
        case "telegram-check":
            migrate.upgrade(settings.database_url)
            return asyncio.run(_telegram_check(settings))
        case "telegram-code":
            migrate.upgrade(settings.database_url)
            return asyncio.run(_telegram_code(settings, args.store_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
