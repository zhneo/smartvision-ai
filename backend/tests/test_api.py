import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

from conftest import admin_headers, make_event
from smartvision_backend.db import create_engine, create_session_factory
from smartvision_backend.models import Event
from smartvision_backend.services.retention import purge_expired
from smartvision_backend.storage import SnapshotStorage


def post_event(client, key, event, snapshot=None):
    files = {"snapshot": ("s.jpg", snapshot, "image/jpeg")} if snapshot else None
    return client.post(
        "/api/v1/agent/events",
        data={"event": json.dumps(event)},
        files=files,
        headers={"Authorization": f"Bearer {key}"},
    )


def test_health_and_event_types(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    types = {t["type"]: t for t in client.get("/api/v1/event-types").json()}
    assert types["customer_detected"]["implemented"] is True
    assert types["took_item"]["experimental"] is True  # этап 5, экспериментально


def test_agent_auth_required(client, store_key):
    assert post_event(client, "sva_wrong", make_event()).status_code == 401
    assert client.post("/api/v1/agent/events", data={"event": "{}"}).status_code == 401
    _, key = store_key()
    me = client.get("/api/v1/agent/me", headers={"Authorization": f"Bearer {key}"})
    assert me.status_code == 200
    assert me.json()["store_name"] == "Тестовый магазин"


def test_ingest_with_snapshot_and_read_back(client, store_key, jpeg):
    store_id, key = store_key()
    event = make_event(details={"note": "x"})
    response = post_event(client, key, event, jpeg)
    assert response.status_code == 201, response.text
    assert response.json() == {"event_id": event["event_id"], "created": True}

    page = client.get("/api/v1/events", headers=admin_headers()).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["store_id"] == str(store_id)
    assert item["customer_label"] == "Покупатель №001"
    assert item["type_title"] == "Покупатель появился в кадре"
    assert item["camera_name"] == "Камера №1"
    # 09:30 UTC = 14:30 в Алматы (UTC+5)
    assert item["occurred_at_local"] == "17.12.2026 14:30:00"

    snap = client.get(item["snapshot_url"], headers=admin_headers())
    assert snap.status_code == 200
    assert snap.headers["content-type"] == "image/jpeg"
    assert snap.content == jpeg


def test_duplicate_event_is_idempotent(client, store_key, jpeg):
    _, key = store_key()
    event = make_event()
    assert post_event(client, key, event, jpeg).status_code == 201
    again = post_event(client, key, event, jpeg)
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert client.get("/api/v1/events", headers=admin_headers()).json()["total"] == 1


def test_same_customer_session_reuses_customer(client, store_key):
    _, key = store_key()
    session_id = str(uuid.uuid4())
    post_event(client, key, make_event(session_id=session_id))
    post_event(
        client,
        key,
        make_event(
            session_id=session_id, type="customer_left_view", details={"dwell_seconds": 12.5}
        ),
    )
    items = client.get("/api/v1/events", headers=admin_headers()).json()["items"]
    assert len({i["customer_id"] for i in items}) == 1


def test_admin_token_required_for_history(client):
    assert client.get("/api/v1/events").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.get("/api/v1/events", headers=bad).status_code == 401


def test_stores_are_isolated(client, store_key):
    store_a, key_a = store_key("Магазин А")
    store_b, key_b = store_key("Магазин Б")
    post_event(client, key_a, make_event())
    post_event(client, key_b, make_event())
    post_event(client, key_b, make_event(customer_number=2))

    only_a = client.get(f"/api/v1/events?store_id={store_a}", headers=admin_headers()).json()
    assert only_a["total"] == 1
    assert only_a["items"][0]["store_id"] == str(store_a)

    # У каждого магазина своя камера cam-1
    cameras = client.get("/api/v1/cameras", headers=admin_headers()).json()
    assert len(cameras) == 2

    # Чужой event_id нельзя перезаписать
    event = make_event()
    post_event(client, key_a, event)
    assert post_event(client, key_b, event).status_code == 409


def test_invalid_payload_and_snapshot_rejected(client, store_key):
    _, key = store_key()
    assert post_event(client, key, make_event(customer_number=0)).status_code == 422
    assert post_event(client, key, make_event(type="stole_item")).status_code == 422
    naive_time = make_event(occurred_at="2026-12-17T09:30:00")
    assert post_event(client, key, naive_time).status_code == 422
    assert post_event(client, key, make_event(), b"GIF89a not a jpeg").status_code == 422
    assert client.get("/api/v1/events", headers=admin_headers()).json()["total"] == 0


def test_filters(client, store_key):
    _, key = store_key()
    base = datetime(2026, 12, 17, 4, 0, tzinfo=UTC)  # 09:00 по Алматы
    for i in range(3):
        post_event(client, key, make_event(occurred_at=(base + timedelta(hours=i)).isoformat()))
    post_event(client, key, make_event(type="customer_left_view"))

    by_type = client.get("/api/v1/events?type=customer_left_view", headers=admin_headers()).json()
    assert by_type["total"] == 1
    # Время без пояса в фильтре — местное время магазина
    window = client.get(
        "/api/v1/events?date_from=2026-12-17T10:00:00&date_to=2026-12-17T11:00:00",
        headers=admin_headers(),
    ).json()
    assert window["total"] == 1


def test_retention_deletes_old_events_and_files(client, store_key, settings, jpeg):
    _, key = store_key()
    old = datetime.now(UTC) - timedelta(days=31)
    old_event = make_event(occurred_at=old.isoformat())
    fresh_event = make_event()
    fresh_event["occurred_at"] = datetime.now(UTC).isoformat()
    post_event(client, key, old_event, jpeg)
    post_event(client, key, fresh_event, jpeg)
    snapshots = list((settings.media_dir / "snapshots").rglob("*.jpg"))
    assert len(snapshots) == 2

    async def run():
        engine = create_engine(settings.database_url)
        try:
            sessions = create_session_factory(engine)
            result = await purge_expired(sessions, SnapshotStorage(settings.media_dir), 30)
            async with sessions() as s:
                remaining = await s.get(Event, uuid.UUID(fresh_event["event_id"]))
            return result, remaining
        finally:
            await engine.dispose()

    result, remaining = asyncio.run(run())
    assert result.events == 1 and result.snapshots == 1 and result.customers == 1
    assert remaining is not None
    assert len(list((settings.media_dir / "snapshots").rglob("*.jpg"))) == 1
