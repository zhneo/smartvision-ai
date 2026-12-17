"""Этап 4: вход пользователей, изоляция магазинов, статистика, покупатели, состояние камер."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from conftest import admin_headers, make_event
from fastapi.testclient import TestClient
from smartvision_backend.__main__ import _create_user, _set_password
from smartvision_backend.api import auth as auth_api
from smartvision_backend.auth import SESSION_COOKIE, hash_password, verify_password


def create_user(settings, email, store_id=None, role="staff", admin=False) -> str:
    return asyncio.run(_create_user(settings, email, email, admin, store_id, role))


def login(client: TestClient, email: str, password: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def post_event(client, key, jpeg=None, **overrides):
    files = {"snapshot": ("s.jpg", jpeg, "image/jpeg")} if jpeg else None
    resp = client.post(
        "/api/v1/agent/events",
        headers={"Authorization": f"Bearer {key}"},
        data={"event": json.dumps(make_event(**overrides))},
        files=files,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["event_id"]


def heartbeat(client, key, **overrides):
    body = {
        "camera_key": "cam-1",
        "camera_name": "Камера №1",
        "status": "streaming",
        "source_type": "webcam",
        "source_label": "Веб-камера 0",
        "frame_width": 1280,
        "frame_height": 720,
        "fps": 8.0,
        "live_url": "http://127.0.0.1:8765/?token=secret",
        "in_view": 1,
    }
    body.update(overrides)
    return client.post(
        "/api/v1/agent/heartbeat", headers={"Authorization": f"Bearer {key}"}, json=body
    )


@pytest.fixture(autouse=True)
def _reset_login_limits():
    auth_api._failed.clear()


def test_password_hashing():
    stored = hash_password("correct horse")
    assert stored.startswith("scrypt$") and "correct" not in stored
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("x", "garbage")


def test_login_me_logout(client, settings, store_key):
    store_id, _ = store_key("Магазин А")
    password = create_user(settings, "Anna@Shop.kz", store_id, role="owner")

    assert client.get("/api/v1/auth/me").status_code == 401
    assert login(client, "anna@shop.kz", "wrong").status_code == 401

    resp = login(client, " ANNA@shop.kz ", password)
    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"].lower()
    assert SESSION_COOKIE in cookie and "httponly" in cookie and "samesite=strict" in cookie
    me = client.get("/api/v1/auth/me").json()
    assert me["email"] == "anna@shop.kz" and not me["is_admin"]
    assert me["stores"] == [{"id": str(store_id), "name": "Магазин А", "role": "owner"}]

    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_rate_limit(client, settings, store_key):
    store_id, _ = store_key()
    password = create_user(settings, "bob", store_id)
    for _ in range(auth_api.MAX_FAILED_LOGINS):
        assert login(client, "bob", "nope").status_code == 401
    # Даже верный пароль не принимается, пока действует блокировка
    assert login(client, "bob", password).status_code == 429


def test_password_change_ends_other_sessions(client, settings, store_key):
    store_id, _ = store_key()
    password = create_user(settings, "olga", store_id)
    login(client, "olga", password)
    old_cookie = client.cookies.get(SESSION_COOKIE)

    resp = client.post(
        "/api/v1/auth/password",
        json={"current_password": password, "new_password": "new-password-123"},
    )
    assert resp.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 200  # текущая сессия обновлена

    other = TestClient(client.app)
    other.cookies.set(SESSION_COOKIE, old_cookie)
    assert other.get("/api/v1/auth/me").status_code == 401
    assert login(other, "olga", "new-password-123").status_code == 200

    # Сброс пароля из командной строки тоже завершает сессии
    asyncio.run(_set_password(settings, "olga"))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_store_isolation(client, settings, store_key, jpeg):
    store_a, key_a = store_key("Магазин А")
    store_b, key_b = store_key("Магазин Б")
    event_a = post_event(client, key_a, jpeg)
    event_b = post_event(client, key_b, jpeg, camera_key="cam-b", camera_name="Камера Б")
    heartbeat(client, key_b, camera_key="cam-b", camera_name="Камера Б")

    password = create_user(settings, "anna", store_a, role="staff")
    login(client, "anna", password)

    events = client.get("/api/v1/events").json()
    assert [e["id"] for e in events["items"]] == [event_a]
    assert client.get(f"/api/v1/events?store_id={store_b}").status_code == 404
    assert client.get(f"/api/v1/events/{event_b}").status_code == 404
    assert client.get(f"/api/v1/events/{event_b}/snapshot").status_code == 404
    assert client.get(f"/api/v1/events/{event_a}/snapshot").status_code == 200

    assert [s["name"] for s in client.get("/api/v1/stores").json()] == ["Магазин А"]
    assert [c["name"] for c in client.get("/api/v1/cameras").json()] == ["Камера №1"]
    assert client.get(f"/api/v1/cameras?store_id={store_b}").status_code == 404
    assert client.get(f"/api/v1/stats/summary?store_id={store_b}").status_code == 404
    assert client.get("/api/v1/stats/summary").json()["visitors"] == 1
    assert {c["camera_name"] for c in client.get("/api/v1/customers").json()} == {"Камера №1"}
    assert client.get(f"/api/v1/stores/{store_b}/telegram/subscriptions").status_code == 404

    # staff не управляет магазином
    resp = client.post(f"/api/v1/stores/{store_a}/telegram/link-codes")
    assert resp.status_code == 403


def test_owner_and_admin_rights(client, settings, store_key):
    store_a, _ = store_key("Магазин А")
    store_b, _ = store_key("Магазин Б")
    login(client, "owner", create_user(settings, "owner", store_a, role="owner"))
    assert client.post(f"/api/v1/stores/{store_a}/telegram/link-codes").status_code == 201
    assert client.post(f"/api/v1/stores/{store_b}/telegram/link-codes").status_code == 404

    admin = TestClient(client.app)
    login(admin, "root", create_user(settings, "root", admin=True))
    me = admin.get("/api/v1/auth/me").json()
    assert me["is_admin"] and {s["role"] for s in me["stores"]} == {"admin"}
    assert len(admin.get("/api/v1/stores").json()) == 2
    # Токен администратора для скриптов по-прежнему работает
    assert client.get("/api/v1/stores", headers=admin_headers()).status_code == 200


def test_heartbeat_and_camera_status(client, settings, store_key):
    store_id, key = store_key()
    assert heartbeat(client, "sva_wrong").status_code == 401
    assert heartbeat(client, key).status_code == 204

    camera = client.get("/api/v1/cameras", headers=admin_headers()).json()[0]
    assert camera["connection"] == "online" and camera["status"] == "streaming"
    assert (camera["frame_width"], camera["frame_height"], camera["fps"]) == (1280, 720, 8.0)
    assert camera["source_label"] == "Веб-камера 0"
    assert camera["live_url"].startswith("http://127.0.0.1:8765/")

    # Пароль RTSP в источнике не принимается даже от Agent
    bad = heartbeat(client, key, source_type="rtsp", source_label="rtsp://admin:pw@10.0.0.5/s")
    assert bad.status_code == 422
    ok = heartbeat(client, key, source_type="rtsp", source_label="rtsp://***:***@10.0.0.5/s")
    assert ok.status_code == 204
    assert heartbeat(client, key, live_url="javascript:alert(1)").status_code == 422


def test_offline_camera_hides_live_url(client, settings, store_key):
    store_id, key = store_key()
    heartbeat(client, key)
    settings.camera_online_seconds = 5

    async def age():
        from smartvision_backend.db import create_engine, create_session_factory
        from smartvision_backend.models import Camera
        from sqlalchemy import update

        engine = create_engine(settings.database_url)
        async with create_session_factory(engine)() as session:
            await session.execute(
                update(Camera).values(last_heartbeat_at=datetime.now(UTC) - timedelta(minutes=5))
            )
            await session.commit()
        await engine.dispose()

    asyncio.run(age())
    camera = client.get("/api/v1/cameras", headers=admin_headers()).json()[0]
    assert camera["connection"] == "offline" and camera["live_url"] is None
    summary = client.get("/api/v1/stats/summary", headers=admin_headers()).json()
    assert (summary["cameras_total"], summary["cameras_online"]) == (1, 0)


def test_summary_and_customers(client, settings, store_key, jpeg):
    store_id, key = store_key()
    now = datetime.now(UTC)
    old_session, current = str(uuid.uuid4()), str(uuid.uuid4())
    post_event(
        client, key, session_id=old_session, occurred_at=(now - timedelta(hours=1)).isoformat()
    )
    for number in (1, 2):
        post_event(
            client,
            key,
            jpeg,
            session_id=current,
            customer_number=number,
            occurred_at=now.isoformat(),
            details={"upper_color": "red"} if number == 1 else {},
        )
    post_event(
        client,
        key,
        type="customer_left_view",
        session_id=current,
        customer_number=1,
        occurred_at=(now + timedelta(seconds=30)).isoformat(),
        details={"dwell_seconds": 30},
    )

    summary = client.get("/api/v1/stats/summary", headers=admin_headers()).json()
    assert summary["visitors"] == 3 and summary["left_view"] == 1 and summary["events"] == 4
    assert summary["avg_dwell_seconds"] == 30.0
    assert summary["actions"] is None and summary["exits"] is None  # этап 5
    assert len(summary["hourly"]) == 24 and sum(p["visitors"] for p in summary["hourly"]) == 3
    assert summary["last_7_days"][-1]["visitors"] == 3

    customers = client.get("/api/v1/customers", headers=admin_headers()).json()
    assert [c["label"] for c in customers] == ["Покупатель №002", "Покупатель №001"]
    first = customers[1]
    assert not first["in_view"] and first["dwell_seconds"] == 30.0
    assert first["appearance"] == "верх красный" and first["events_count"] == 2
    assert first["snapshot_url"].endswith("/snapshot")
    # Agent не присылал сигнал — камера не на связи, поэтому «в кадре» никого не показываем
    assert not customers[0]["in_view"]

    heartbeat(client, key)
    customers = client.get("/api/v1/customers", headers=admin_headers()).json()
    assert customers[0]["in_view"] and not customers[1]["in_view"]
    assert customers[1]["left_view"] and not customers[0]["left_view"]


def test_frontend_fallback_without_build(client):
    resp = client.get("/")
    assert resp.status_code == 200 and "npm run build" in resp.text
    assert resp.headers["x-frame-options"] == "DENY"
