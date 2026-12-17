import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from smartvision_backend.__main__ import _create_store, _new_key
from smartvision_backend.main import create_app
from smartvision_backend.settings import BackendSettings

ADMIN = "svadm_test-token"


@pytest.fixture
def settings(tmp_path: Path) -> BackendSettings:
    return BackendSettings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        media_dir=tmp_path / "media",
        admin_token=ADMIN,
        retention_days=30,
        jwt_secret="test-jwt-secret-" + "x" * 32,
        frontend_dir=tmp_path / "no-frontend",
    )


@pytest.fixture
def client(settings):
    app = create_app(settings, run_background_jobs=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def store_key(client, settings):
    """(store_id, ключ Agent) нового магазина."""

    def make(name: str = "Тестовый магазин") -> tuple[uuid.UUID, str]:
        store = asyncio.run(_create_store(settings, name))
        key = asyncio.run(_new_key(settings, store.id, "test"))
        return store.id, key

    return make


@pytest.fixture
def jpeg() -> bytes:
    ok, buf = cv2.imencode(".jpg", np.full((90, 160, 3), 128, np.uint8))
    assert ok
    return buf.tobytes()


def make_event(**overrides) -> dict:
    event = {
        "event_id": str(uuid.uuid4()),
        "type": "customer_detected",
        "occurred_at": datetime(2026, 12, 17, 9, 30, tzinfo=UTC).isoformat(),
        "camera_key": "cam-1",
        "camera_name": "Камера №1",
        "session_id": str(uuid.uuid4()),
        "customer_number": 1,
        "confidence": 0.87,
        "bbox": {"x1": 10, "y1": 20, "x2": 60, "y2": 90},
        "details": {},
    }
    event.update(overrides)
    return event


def admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {ADMIN}"}
