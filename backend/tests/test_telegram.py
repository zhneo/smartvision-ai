"""Telegram: коды подключения, изоляция магазинов, очередь и отправка уведомлений.

Настоящий Telegram не нужен: вместо него FakeGateway записывает сообщения.
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from conftest import admin_headers, make_event
from smartvision_backend.db import create_engine, create_session_factory, utcnow
from smartvision_backend.models import Notification, TelegramLinkCode, TelegramSubscription
from smartvision_backend.storage import SnapshotStorage
from smartvision_backend.telegram import linking
from smartvision_backend.telegram.bot import MAX_FAILED_ATTEMPTS, BotLogic
from smartvision_backend.telegram.linking import ChatInfo, format_code, normalize_code
from smartvision_backend.telegram.sender import (
    BadContent,
    ChatUnavailable,
    NotificationSender,
    RetryLater,
)
from sqlalchemy import select, update

OWNER = ChatInfo(id=1001, type="private", title="Владелец")
STRANGER = ChatInfo(id=2002, type="private", title="Посторонний")
GROUP = ChatInfo(id=-3003, type="group", title="Сотрудники")


class FakeTelegram:
    """Подменяет TelegramService в app.state: только сигнал «есть новые уведомления»."""

    def __init__(self):
        self.wakes = 0

    def wake(self):
        self.wakes += 1

    def deep_link(self, code):
        return f"https://t.me/test_bot?start={code}"


class FakeGateway:
    def __init__(self, errors=None):
        self.sent: list[tuple[int, str, bytes | None]] = []
        self.errors = list(errors or [])

    async def send(self, chat_id, text, photo):
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        self.sent.append((chat_id, text, photo))


def db(settings, fn):
    """Выполнить async fn(sessions) с отдельным движком БД."""

    async def main():
        engine = create_engine(settings.database_url)
        try:
            return await fn(create_session_factory(engine))
        finally:
            await engine.dispose()

    return asyncio.run(main())


def new_code(settings, store_id, hours=24):
    async def fn(sessions):
        async with sessions() as session:
            code, _ = await linking.create_link_code(session, store_id, hours)
            return code

    return db(settings, fn)


def bot_call(settings, method, *args):
    async def fn(sessions):
        return await getattr(BotLogic(sessions, settings), method)(*args)

    return db(settings, fn)


def post(client, key, jpeg=None, **overrides):
    files = {"snapshot": ("s.jpg", jpeg, "image/jpeg")} if jpeg else None
    return client.post(
        "/api/v1/agent/events",
        headers={"Authorization": f"Bearer {key}"},
        data={"event": json.dumps(make_event(**overrides))},
        files=files,
    )


def now_iso(delta_seconds=0):
    return (datetime.now(UTC) + timedelta(seconds=delta_seconds)).isoformat()


# --- коды


def test_normalize_code():
    assert normalize_code("abcd-2345") == "ABCD2345"
    assert normalize_code(" ABCD 2345 ") == "ABCD2345"
    assert normalize_code("ABCD-234") is None
    assert normalize_code("ABCD-2340") is None  # 0 нет в алфавите
    assert normalize_code("привет") is None
    assert format_code("ABCD2345") == "ABCD-2345"


def test_link_flow_and_one_time_code(client, settings, store_key):
    store_id, _ = store_key("Магазин на Абая")
    code = new_code(settings, store_id)

    reply = bot_call(settings, "start", OWNER, [format_code(code).lower()])
    assert "✅" in reply.text and "Магазин на Абая" in reply.text
    assert "новый покупатель" in reply.text

    # Код одноразовый
    again = bot_call(settings, "link", STRANGER, [code])
    assert "❌" in again.text
    # Повторное подключение того же чата новым кодом не тратит код
    code2 = new_code(settings, store_id)
    assert "уже подключён" in bot_call(settings, "link", OWNER, [code2]).text
    assert "✅" in bot_call(settings, "text", STRANGER, code2).text


def test_expired_code_is_rejected(client, settings, store_key):
    store_id, _ = store_key()
    code = new_code(settings, store_id)

    async def expire(sessions):
        async with sessions() as session:
            await session.execute(
                update(TelegramLinkCode).values(expires_at=utcnow() - timedelta(minutes=1))
            )
            await session.commit()

    db(settings, expire)
    assert "❌" in bot_call(settings, "link", OWNER, [code]).text


def test_code_stored_only_as_hash(client, settings, store_key):
    store_id, _ = store_key()
    code = new_code(settings, store_id)

    async def hashes(sessions):
        async with sessions() as session:
            return (await session.scalars(select(TelegramLinkCode.code_hash))).all()

    stored = db(settings, hashes)
    assert stored and code not in stored[0]


def test_bruteforce_protection(client, settings, store_key):
    store_id, _ = store_key()

    async def fn(sessions):
        logic = BotLogic(sessions, settings)
        for _ in range(MAX_FAILED_ATTEMPTS):
            assert "❌" in (await logic.link(STRANGER, ["ZZZZ-ZZZZ"])).text
        async with sessions() as session:
            code, _ = await linking.create_link_code(session, store_id, 24)
        # Даже правильный код не принимается, пока действует блокировка
        blocked = await logic.link(STRANGER, [code])
        ok_other_chat = await logic.link(OWNER, [code])
        return blocked, ok_other_chat

    blocked, ok_other_chat = db(settings, fn)
    assert "Слишком много" in blocked.text
    assert "✅" in ok_other_chat.text


# --- команды и изоляция магазинов


def test_status_settings_stop_and_isolation(client, settings, store_key):
    store_a, key_a = store_key("Магазин А")
    store_b, _ = store_key("Магазин Б")
    bot_call(settings, "link", OWNER, [new_code(settings, store_a)])
    assert post(client, key_a, occurred_at=now_iso()).status_code == 201

    status = bot_call(settings, "status", OWNER).text
    assert "Магазин А" in status and "Магазин Б" not in status
    assert "Камера №1" in status and "сегодня: 1" in status
    # Чат без подписки не видит ничего
    assert "не подключён" in bot_call(settings, "status", STRANGER).text

    menu = bot_call(settings, "settings_menu", OWNER)
    labels = [row[0][0] for row in menu.buttons]
    assert labels[0].startswith("✅") and labels[1].startswith("⬜")
    assert "экспериментальная" in menu.text and "камера" in menu.text

    toggled = bot_call(settings, "toggle", OWNER, "nt:customer_left_view")
    assert all(row[0][0].startswith("✅") for row in toggled.buttons[:2])
    assert "nt:exited_store" in [row[0][1] for row in toggled.buttons]
    assert bot_call(settings, "toggle", OWNER, "nt:uncertain_action") is None  # нет кнопки

    stop = bot_call(settings, "stop", OWNER).text
    assert "Магазин А" in stop
    assert "не подключён" in bot_call(settings, "status", OWNER).text


# --- очередь уведомлений и отправка


def subscribe(settings, chat, store_id, notify=("customer_detected",)):
    bot_call(settings, "link", chat, [new_code(settings, store_id)])

    async def fn(sessions):
        async with sessions() as session:
            await session.execute(
                update(TelegramSubscription)
                .where(TelegramSubscription.chat_id == chat.id)
                .values(notify_types=list(notify))
            )
            await session.commit()

    db(settings, fn)


def notifications(settings):
    async def fn(sessions):
        async with sessions() as session:
            return [
                (n.subscription.chat_id, n.event.type, n.status)
                for n in (await session.scalars(select(Notification).order_by(Notification.id)))
            ]

    return db(settings, fn)


def send_all(settings, gateway, rounds=1):
    async def fn(sessions):
        sender = NotificationSender(
            sessions, SnapshotStorage(settings.media_dir), gateway, settings
        )
        total = 0
        for _ in range(rounds):
            sender._next_allowed.clear()  # в тесте не ждём темп отправки
            total += await sender.process_once()
        return total

    return db(settings, fn)


@pytest.fixture
def telegram(client):
    fake = FakeTelegram()
    client.app.state.telegram = fake
    return fake


def test_events_reach_only_their_store_chats(client, settings, store_key, telegram, jpeg):
    store_a, key_a = store_key("Магазин А")
    store_b, key_b = store_key("Магазин Б")
    subscribe(settings, OWNER, store_a)
    subscribe(settings, GROUP, store_a, notify=("customer_detected", "customer_left_view"))
    subscribe(settings, STRANGER, store_b)

    details = {"upper_color": "black", "lower_color": "blue"}
    assert post(client, key_a, jpeg, occurred_at=now_iso(), details=details).status_code == 201
    assert (
        post(
            client,
            key_a,
            type="customer_left_view",
            occurred_at=now_iso(),
            details={"dwell_seconds": 65},
        ).status_code
        == 201
    )
    assert telegram.wakes == 2

    queued = notifications(settings)
    assert sorted(queued) == sorted(
        [
            (OWNER.id, "customer_detected", "pending"),
            (GROUP.id, "customer_detected", "pending"),
            (GROUP.id, "customer_left_view", "pending"),
        ]
    )

    gateway = FakeGateway()
    assert send_all(settings, gateway, rounds=2) == 3
    chats = [chat for chat, _, _ in gateway.sent]
    assert STRANGER.id not in chats  # чат магазина Б ничего не получил

    chat_id, text, photo = gateway.sent[0]
    assert photo == jpeg
    assert text.startswith("🟢 SMARTVISION AI")
    assert "Новый покупатель!" in text and "👤 Покупатель №001" in text
    assert "Описание (примерно): верх чёрный, низ синий." in text
    assert "📷 Камера №1" in text and "🕒 Время: " in text
    assert "зон" not in text.lower()

    left = next(t for _, t, _ in gateway.sent if "пропал" in t)
    assert "Покупатель №001 пропал из кадра." in left and "1 мин 5 с" in left
    assert {status for *_, status in notifications(settings)} == {"sent"}


def test_late_events_are_not_queued(client, settings, store_key, telegram):
    store_id, key = store_key()
    subscribe(settings, OWNER, store_id)
    # Agent был без связи час: событие сохраняется, но в Telegram не идёт
    assert post(client, key, occurred_at=now_iso(-3600)).status_code == 201
    assert notifications(settings) == []
    assert client.get("/api/v1/events", headers=admin_headers()).json()["total"] == 1


def test_stale_pending_notifications_expire(client, settings, store_key, telegram):
    store_id, key = store_key()
    subscribe(settings, OWNER, store_id)
    post(client, key, occurred_at=now_iso())

    async def age(sessions):
        async with sessions() as session:
            from smartvision_backend.models import Event

            await session.execute(update(Event).values(occurred_at=utcnow() - timedelta(hours=1)))
            await session.commit()

    db(settings, age)
    gateway = FakeGateway()
    assert send_all(settings, gateway) == 0
    assert gateway.sent == [] and notifications(settings)[0][2] == "expired"


def test_retry_after_and_bad_photo_fallback(client, settings, store_key, telegram, jpeg):
    store_id, key = store_key()
    subscribe(settings, OWNER, store_id)
    post(client, key, jpeg, occurred_at=now_iso())

    gateway = FakeGateway(errors=[RetryLater(0)])
    assert send_all(settings, gateway) == 0
    assert notifications(settings)[0][2] == "pending"

    # Telegram не принял фото — уходит текст без фото
    gateway = FakeGateway(errors=[BadContent("IMAGE_PROCESS_FAILED")])
    assert send_all(settings, gateway) == 1
    assert gateway.sent[0][2] is None


def test_blocked_bot_removes_subscription(client, settings, store_key, telegram):
    store_id, key = store_key()
    subscribe(settings, OWNER, store_id)
    post(client, key, occurred_at=now_iso())
    post(client, key, occurred_at=now_iso(), customer_number=2)

    gateway = FakeGateway(errors=[ChatUnavailable("Forbidden: bot was blocked by the user")])
    assert send_all(settings, gateway) == 0
    assert notifications(settings) == []  # подписка и её уведомления удалены
    assert "не подключён" in bot_call(settings, "status", OWNER).text


def test_flood_is_capped_per_chat(client, settings, store_key, telegram):
    settings.telegram_max_per_minute = 2
    store_id, key = store_key()
    subscribe(settings, OWNER, store_id)
    session_id = str(uuid.uuid4())
    for number in range(1, 5):
        post(client, key, occurred_at=now_iso(), customer_number=number, session_id=session_id)

    gateway = FakeGateway()

    async def fn(sessions):
        sender = NotificationSender(
            sessions, SnapshotStorage(settings.media_dir), gateway, settings
        )
        for _ in range(4):
            sender._next_allowed.clear()
            await sender.process_once()
        # Минута прошла: следующее уведомление сообщает о пропущенных
        sender._sent_times.clear()
        async with sessions() as session:
            await linking.enqueue_notifications(session, await _last_event(session))
            await session.commit()
        await sender.process_once()

    db(settings, fn)
    statuses = [s for *_, s in notifications(settings)]
    assert statuses.count("sent") == 3 and statuses.count("skipped") == 2
    assert "пропущено уведомлений" in gateway.sent[-1][1]


async def _last_event(session):
    from smartvision_backend.models import Event

    event = await session.scalar(select(Event).order_by(Event.received_at.desc()).limit(1))
    # Новое событие той же камеры (копия последнего с новым id)
    clone = Event(
        id=uuid.uuid4(),
        store_id=event.store_id,
        camera_id=event.camera_id,
        customer_id=event.customer_id,
        type=event.type,
        occurred_at=utcnow(),
        details={},
    )
    session.add(clone)
    await session.flush()
    return clone


# --- API администратора


def test_admin_api_link_codes_and_subscriptions(client, settings, store_key, telegram):
    store_id, _ = store_key()
    assert client.post(f"/api/v1/stores/{store_id}/telegram/link-codes").status_code == 401
    resp = client.post(f"/api/v1/stores/{store_id}/telegram/link-codes", headers=admin_headers())
    assert resp.status_code == 201
    body = resp.json()
    assert len(body["code"]) == 9 and body["deep_link"].endswith(body["code"].replace("-", ""))
    missing = client.post(
        f"/api/v1/stores/{uuid.uuid4()}/telegram/link-codes", headers=admin_headers()
    )
    assert missing.status_code == 404

    bot_call(settings, "link", GROUP, [body["code"]])
    subs = client.get(
        f"/api/v1/stores/{store_id}/telegram/subscriptions", headers=admin_headers()
    ).json()
    assert [(s["chat_title"], s["chat_type"]) for s in subs] == [("Сотрудники", "group")]
    assert "chat_id" not in subs[0]

    url = f"/api/v1/telegram/subscriptions/{subs[0]['id']}"
    assert client.delete(url, headers=admin_headers()).status_code == 204
    assert client.delete(url, headers=admin_headers()).status_code == 404


def test_event_api_shows_appearance(client, store_key):
    _, key = store_key()
    post(client, key, details={"upper_color": "beige", "lower_color": "black"})
    item = client.get("/api/v1/events", headers=admin_headers()).json()["items"][0]
    assert item["appearance"] == "верх бежевый, низ чёрный"
