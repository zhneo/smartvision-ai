"""Этап 5 на стороне Backend: роль камеры, счётчики в статистике, тексты уведомлений."""

from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from smartvision_backend.telegram.texts import NOTIFY_LABELS, format_notification
from test_dashboard import admin_headers, heartbeat, post_event

NOW = datetime(2026, 12, 17, 9, 33, 20, tzinfo=UTC)
TZ = ZoneInfo("Asia/Almaty")


def _summary(client):
    return client.get("/api/v1/stats/summary", headers=admin_headers()).json()


def test_counts_unavailable_without_suitable_cameras(client, store_key):
    _, key = store_key()
    heartbeat(client, key)  # обычная камера зала
    summary = _summary(client)
    assert summary["entered"] is None and summary["exits"] is None
    assert summary["checkout_approaches"] is None and summary["actions"] is None


def test_counts_by_camera_role(client, store_key):
    _, key = store_key()
    assert heartbeat(client, key, camera_key="door", camera_role="entrance").status_code == 204
    assert heartbeat(client, key, camera_key="till", camera_role="checkout").status_code == 204
    now = datetime.now(UTC).isoformat()
    post_event(client, key, camera_key="door", type="entered_store", occurred_at=now)
    post_event(
        client, key, camera_key="door", type="entered_store", customer_number=2, occurred_at=now
    )
    post_event(client, key, camera_key="door", type="exited_store", occurred_at=now)
    post_event(client, key, camera_key="till", type="approached_checkout", occurred_at=now)

    summary = _summary(client)
    assert (summary["entered"], summary["exits"], summary["checkout_approaches"]) == (2, 1, 1)
    assert summary["actions"] is None  # действия с товаром не включены

    cameras = {
        c["camera_key"]: c for c in client.get("/api/v1/cameras", headers=admin_headers()).json()
    }
    assert cameras["door"]["role"] == "entrance" and cameras["till"]["role"] == "checkout"
    assert cameras["door"]["actions_enabled"] is False


def test_actions_counted_when_enabled(client, store_key):
    _, key = store_key()
    heartbeat(client, key, actions_enabled=True)
    assert _summary(client)["actions"] == 0
    cameras = client.get("/api/v1/cameras", headers=admin_headers()).json()
    assert cameras[0]["actions_enabled"] is True


def test_unknown_role_rejected(client, store_key):
    _, key = store_key()
    assert heartbeat(client, key, camera_role="kitchen").status_code == 422


def _event(type_: str, details=None):
    return SimpleNamespace(
        type=type_,
        details=details or {},
        customer=SimpleNamespace(number=1),
        camera=SimpleNamespace(name="Камера №1"),
        occurred_at=NOW,
    )


def test_notification_texts_follow_spec():
    took = format_notification(_event("took_item"), TZ, NOW)
    assert took.startswith("🛒 SMARTVISION AI")
    assert "Покупатель №001 взял товар с полки." in took
    assert "⏳ Ожидаем покупателя на кассе." in took
    assert "📷 Камера №1" in took and "🕒 Время: 14:33:20" in took

    checkout = format_notification(_event("approached_checkout"), TZ, NOW)
    assert checkout.startswith("🛒 SMARTVISION AI")
    assert "Покупатель №001 подошёл к кассе." in checkout
    assert "Ожидаем" not in checkout

    exited = format_notification(_event("exited_store", {"dwell_seconds": 12}), TZ, NOW)
    assert exited.startswith("🚪 SMARTVISION AI")
    assert "Покупатель №001 вышел из магазина." in exited

    entered = format_notification(_event("entered_store"), TZ, NOW)
    assert "Покупатель №001 вошёл в магазин." in entered

    for text in (took, checkout, exited, entered):
        assert "зон" not in text.lower() and "отдел" not in text.lower()
        assert "краж" not in text.lower() and "оплат" not in text.lower()


def test_experimental_actions_are_marked():
    took = format_notification(_event("took_item"), TZ, NOW)
    assert "🧪 Экспериментальное определение, возможна ошибка." in took
    uncertain = format_notification(_event("uncertain_action"), TZ, NOW)
    assert "не удалось определить уверенно" in uncertain and "🧪" in uncertain
    assert "🧪" not in format_notification(_event("exited_store"), TZ, NOW)


def test_event_types_flag_experimental(client):
    types = {t["type"]: t for t in client.get("/api/v1/event-types").json()}
    assert types["took_item"]["implemented"] and types["took_item"]["experimental"]
    assert types["exited_store"]["implemented"] and not types["exited_store"]["experimental"]


def test_new_event_types_can_be_enabled_in_telegram():
    for type_ in ("entered_store", "exited_store", "approached_checkout"):
        assert type_ in NOTIFY_LABELS
