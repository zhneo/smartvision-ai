from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
import pytest
from smartvision_contracts import EventType
from smartvision_core.events import EventEngine, render_snapshot
from smartvision_core.pipeline import FrameAnalysis, TrackedPerson

T0 = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
FRAME = np.zeros((720, 1280, 3), np.uint8)


def _analysis(*numbers: int | None) -> FrameAnalysis:
    persons = [
        TrackedPerson(
            track_id=i + 10, customer_number=n, xyxy=(100.0, 100.0, 200.0, 400.0), confidence=0.9
        )
        for i, n in enumerate(numbers)
    ]
    return FrameAnalysis(frame=FRAME, persons=persons)


def test_detected_once_per_customer():
    engine = EventEngine(left_view_after_seconds=3)
    first = engine.update(_analysis(1), T0)
    second = engine.update(_analysis(1), T0 + timedelta(seconds=1))
    assert [e.type for e in first] == [EventType.CUSTOMER_DETECTED]
    assert first[0].customer_number == 1
    assert first[0].occurred_at == T0
    assert second == []


def test_unconfirmed_tracks_produce_no_events():
    engine = EventEngine()
    assert engine.update(_analysis(None, None), T0) == []


def test_left_view_after_threshold_with_dwell_time():
    engine = EventEngine(left_view_after_seconds=3)
    engine.update(_analysis(1), T0)
    engine.update(_analysis(1), T0 + timedelta(seconds=10))
    # Пропал на 2 с — события ещё нет
    assert engine.update(_analysis(), T0 + timedelta(seconds=12)) == []
    # Пропал больше чем на 3 с — событие с временем последнего появления
    events = engine.update(_analysis(), T0 + timedelta(seconds=14))
    assert [e.type for e in events] == [EventType.CUSTOMER_LEFT_VIEW]
    assert events[0].occurred_at == T0 + timedelta(seconds=10)
    assert events[0].details == {"dwell_seconds": 10.0}
    assert engine.active_customers == []


def test_several_customers_are_independent():
    engine = EventEngine(left_view_after_seconds=3)
    events = engine.update(_analysis(1, 2), T0)
    assert sorted(e.customer_number for e in events) == [1, 2]
    events = engine.update(_analysis(2), T0 + timedelta(seconds=5))
    assert [(e.type, e.customer_number) for e in events] == [(EventType.CUSTOMER_LEFT_VIEW, 1)]


def test_reset_starts_new_session_without_events():
    engine = EventEngine()
    engine.update(_analysis(1), T0)
    old_session = engine.session_id
    engine.reset()
    assert engine.session_id != old_session
    events = engine.update(_analysis(1), T0 + timedelta(seconds=1))
    assert events[0].session_id == engine.session_id


def test_naive_time_rejected():
    with pytest.raises(ValueError):
        EventEngine().update(_analysis(1), datetime(2026, 1, 1))


def test_snapshot_is_jpeg_and_scaled():
    frame = np.full((1080, 1920, 3), 120, np.uint8)
    data, bbox = render_snapshot(frame, (192.0, 108.0, 384.0, 540.0), customer_number=7)
    assert data[:2] == b"\xff\xd8"
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape[1] == 1280
    assert bbox == pytest.approx((128.0, 72.0, 256.0, 360.0))
    # Исходный кадр не изменился
    assert int(frame.max()) == 120
