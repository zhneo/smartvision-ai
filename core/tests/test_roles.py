"""События по роли камеры: каждое действие проверяется отдельно (вход, выход, касса)."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from smartvision_contracts import CameraRole, EventType, InsideSide
from smartvision_core.events import EventEngine, RoleConfig
from smartvision_core.events.roles import entrance_position
from smartvision_core.pipeline import FrameAnalysis, TrackedPerson

T0 = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
W, H = 1280, 720
FRAME = np.zeros((H, W, 3), np.uint8)
STEP = timedelta(seconds=0.25)


def _frame(person: tuple[float, float, float, float] | None, number: int = 1) -> FrameAnalysis:
    persons = [] if person is None else [TrackedPerson(7, number, person, 0.9)]
    return FrameAnalysis(frame=FRAME, persons=persons)


def _feet_at(y: float, x: float = 600) -> tuple[float, float, float, float]:
    """Рамка человека ростом 300 px, ступни на высоте y."""
    return (x, max(0.0, y - 300), x + 120, y)


def _walk(engine: EventEngine, ys: list[float], start: datetime = T0) -> list:
    events, at = [], start
    for y in ys:
        events += engine.update(_frame(_feet_at(y)), at)
        at += STEP
    # Пропал из кадра — ждём дольше порога «пропал»
    for _ in range(20):
        events += engine.update(_frame(None), at)
        at += STEP
    return events


def _types(events) -> list[EventType]:
    return [e.type for e in events]


def _entrance(inside=InsideSide.TOP) -> EventEngine:
    return EventEngine(
        left_view_after_seconds=3,
        roles=RoleConfig(role=CameraRole.ENTRANCE, inside=inside, min_travel=0.25),
    )


# ---------------------------------------------------------------- положение


@pytest.mark.parametrize(
    ("inside", "box", "expected"),
    [
        (InsideSide.TOP, (0, 0, 10, 720), 0.0),  # ступни у нижнего края — улица
        (InsideSide.TOP, (0, 0, 10, 0), 1.0),
        (InsideSide.BOTTOM, (0, 0, 10, 720), 1.0),
        (InsideSide.RIGHT, (1270, 0, 1280, 10), pytest.approx(0.996, abs=0.01)),
        (InsideSide.LEFT, (0, 0, 10, 10), pytest.approx(0.996, abs=0.01)),
    ],
)
def test_entrance_position(inside, box, expected):
    assert entrance_position(box, W, H, inside) == expected


# ---------------------------------------------------------------- вход


def test_entered_when_walking_from_street_side_inward():
    # Магазин сверху: человек появляется у нижнего края и уходит вверх по кадру
    events = _walk(_entrance(), [710, 650, 580, 500, 420, 350])
    assert _types(events) == [
        EventType.CUSTOMER_DETECTED,
        EventType.ENTERED_STORE,
        EventType.CUSTOMER_LEFT_VIEW,
    ]
    entered = events[1]
    assert entered.customer_number == 1 and entered.frame is not None


def test_entered_only_once():
    events = _walk(_entrance(), [710, 500, 600, 400, 600, 300])
    assert _types(events).count(EventType.ENTERED_STORE) == 1


def test_no_entry_for_person_first_seen_inside():
    # Появился уже посреди кадра (пришёл из зала) и ушёл вглубь — входа не было
    events = _walk(_entrance(), [400, 350, 300, 200, 150])
    assert EventType.ENTERED_STORE not in _types(events)


def test_no_entry_for_person_standing_at_door():
    events = _walk(_entrance(), [700, 690, 705, 680, 700, 695, 690])
    assert EventType.ENTERED_STORE not in _types(events)
    assert EventType.EXITED_STORE not in _types(events)


def test_entrance_side_matters():
    # Магазин снизу: движение снизу вверх — это выход, а не вход
    events = _walk(_entrance(InsideSide.BOTTOM), [710, 600, 500, 400, 300, 200])
    assert EventType.ENTERED_STORE not in _types(events)
    assert EventType.EXITED_STORE in _types(events)


# ---------------------------------------------------------------- выход


def test_exited_when_walking_to_street_side_and_disappearing():
    events = _walk(_entrance(), [300, 380, 460, 560, 650, 715])
    assert _types(events) == [
        EventType.CUSTOMER_DETECTED,
        EventType.CUSTOMER_LEFT_VIEW,
        EventType.EXITED_STORE,
    ]
    exited = events[-1]
    assert exited.occurred_at == T0 + 5 * STEP  # время последнего появления в кадре
    assert exited.details["dwell_seconds"] == 1.2


def test_no_exit_when_lost_in_the_middle_of_frame():
    # Шёл к двери, но пропал посреди кадра (перекрыли) — выход не подтверждён
    events = _walk(_entrance(), [200, 260, 320, 380])
    assert EventType.EXITED_STORE not in _types(events)


def test_entered_and_turned_back_gives_both_events():
    events = _walk(_entrance(), [710, 600, 450, 400, 500, 620, 715])
    assert _types(events).count(EventType.ENTERED_STORE) == 1
    assert _types(events).count(EventType.EXITED_STORE) == 1


def test_floor_camera_has_no_entry_or_exit():
    engine = EventEngine(left_view_after_seconds=3)
    events = _walk(engine, [710, 600, 450, 300, 450, 715])
    assert _types(events) == [EventType.CUSTOMER_DETECTED, EventType.CUSTOMER_LEFT_VIEW]


# ---------------------------------------------------------------- касса


def _checkout(seconds: float = 5.0) -> EventEngine:
    return EventEngine(
        left_view_after_seconds=3,
        roles=RoleConfig(role=CameraRole.CHECKOUT, checkout_seconds=seconds),
    )


def _stay(engine: EventEngine, boxes: list, step: timedelta = STEP) -> list:
    events, at = [], T0
    for box in boxes:
        events += engine.update(_frame(box), at)
        at += step
    return events


def test_approached_checkout_after_standing_long_enough():
    box = (600.0, 200.0, 720.0, 600.0)
    # 5 с при шаге 0.25 с — 21 кадр; небольшое покачивание не мешает
    boxes = [(box[0] + (i % 3) * 5, box[1], box[2] + (i % 3) * 5, box[3]) for i in range(24)]
    events = _stay(_checkout(), boxes)
    assert _types(events) == [EventType.CUSTOMER_DETECTED, EventType.APPROACHED_CHECKOUT]
    approached = events[1]
    assert approached.occurred_at == T0 + 20 * STEP


def test_no_checkout_event_before_time():
    events = _stay(_checkout(), [(600.0, 200.0, 720.0, 600.0)] * 15)  # 3.5 с
    assert EventType.APPROACHED_CHECKOUT not in _types(events)


def test_walking_past_checkout_is_not_an_approach():
    # Идёт через весь кадр за 6 с, не останавливаясь
    boxes = [(50.0 + i * 45, 200.0, 170.0 + i * 45, 600.0) for i in range(25)]
    events = _stay(_checkout(), boxes)
    assert EventType.APPROACHED_CHECKOUT not in _types(events)


def test_walks_then_stops_at_checkout():
    walk = [(50.0 + i * 60, 200.0, 170.0 + i * 60, 600.0) for i in range(10)]
    stand = [(650.0, 200.0, 770.0, 600.0)] * 22
    events = _stay(_checkout(), walk + stand)
    assert _types(events).count(EventType.APPROACHED_CHECKOUT) == 1


def test_checkout_event_once_per_customer():
    events = _stay(_checkout(seconds=2), [(600.0, 200.0, 720.0, 600.0)] * 60)
    assert _types(events).count(EventType.APPROACHED_CHECKOUT) == 1


def test_role_config_validation():
    with pytest.raises(ValueError):
        RoleConfig(min_travel=0)
    with pytest.raises(ValueError):
        RoleConfig(checkout_seconds=0)
