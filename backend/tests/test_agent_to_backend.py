"""Сквозной тест: Core EventEngine → Agent EventSink/Outbox/Uploader → Backend API."""

from datetime import UTC, datetime, timedelta

import numpy as np
from conftest import admin_headers
from fastapi.testclient import TestClient
from smartvision_agent.event_sink import EventSink
from smartvision_agent.outbox import Outbox
from smartvision_agent.uploader import EventUploader
from smartvision_core.events import EventEngine
from smartvision_core.pipeline import FrameAnalysis, TrackedPerson


def test_events_flow_from_engine_to_backend(client, store_key, tmp_path):
    _, key = store_key()
    outbox = Outbox(tmp_path / "outbox.db")
    sink = EventSink("cam-1", "Камера №1", outbox)
    engine = EventEngine(left_view_after_seconds=3)

    frame = np.full((720, 1280, 3), 90, np.uint8)
    # Рамка частично за краем кадра — должна быть обрезана, а не отклонена
    person = TrackedPerson(5, 1, (-20.0, 100.0, 300.0, 700.0), 0.91)
    t0 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    sink.handle(engine.update(FrameAnalysis(frame, [person]), t0))
    sink.handle(engine.update(FrameAnalysis(frame, [person]), t0 + timedelta(seconds=8)))
    sink.handle(engine.update(FrameAnalysis(frame, []), t0 + timedelta(seconds=12)))
    assert outbox.count() == 2

    agent_client = TestClient(client.app, headers={"Authorization": f"Bearer {key}"})
    uploader = EventUploader(outbox, "http://testserver", key, client=agent_client)
    for item in outbox.due():
        assert uploader.send(item)
    assert outbox.count() == 0

    page = client.get("/api/v1/events", headers=admin_headers()).json()
    assert page["total"] == 2
    left, detected = page["items"]  # новые первыми
    assert detected["type"] == "customer_detected"
    assert left["type"] == "customer_left_view"
    assert left["details"] == {"dwell_seconds": 8.0}
    assert detected["customer_id"] == left["customer_id"]
    assert detected["bbox"]["x1"] == 0.0
    snap = client.get(detected["snapshot_url"], headers=admin_headers())
    assert snap.status_code == 200 and snap.content[:3] == b"\xff\xd8\xff"
    outbox.close()
