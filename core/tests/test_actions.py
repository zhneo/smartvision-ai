"""Анализ действий с товаром: каждое действие проверяется отдельно (ТЗ, этап 5).

Точки тела задаются вручную: человек стоит прямо, рамка 200×400, плечи на
y=100, бёдра на y=250 (масштаб тела — 150 px). Корзина — у его ног.
"""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from smartvision_contracts import EventType
from smartvision_core.actions import ActionAnalyzer, ActionConfig, Container
from smartvision_core.actions.analyzer import HandState

T0 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
STEP = timedelta(seconds=0.125)  # 8 кадров в секунду
FRAME = np.zeros((480, 640, 3), np.uint8)
BOX = (200.0, 50.0, 400.0, 450.0)
BASKET = Container("basket", (370.0, 340.0, 470.0, 430.0), 0.8)

# Положения правой кисти (левая всё время висит вдоль тела)
DOWN = (335.0, 255.0)  # опущена вдоль туловища
SHELF = (520.0, 150.0)  # протянута в сторону полки
IN_BASKET = (420.0, 370.0)  # внутри корзины


def _keypoints(right_wrist: tuple[float, float] | None) -> np.ndarray:
    kp = np.zeros((17, 3), np.float32)
    points = {
        5: (260, 100),  # левое плечо
        6: (340, 100),  # правое плечо
        11: (270, 250),  # левое бедро
        12: (330, 250),  # правое бедро
        9: (260, 260),  # левая кисть — вдоль тела
    }
    if right_wrist is not None:
        points[10] = right_wrist
    for i, (x, y) in points.items():
        kp[i] = (x, y, 0.9)
    return kp


def _run(analyzer, script, containers=(BASKET,), number=1, start=T0):
    """script: список (положение правой кисти, число кадров)."""
    events, at = [], start
    for wrist, frames in script:
        for _ in range(frames):
            events += analyzer.observe(number, BOX, _keypoints(wrist), list(containers), FRAME, at)
            at += STEP
    return events, at


def _types(events):
    return [e.type for e in events]


def test_hand_states():
    analyzer = ActionAnalyzer()
    states = lambda wrist, c=(BASKET,): analyzer._hand_states(BOX, _keypoints(wrist), list(c))  # noqa: E731
    assert states(DOWN)[1] is HandState.BODY
    assert states(SHELF)[1] is HandState.REACH
    assert states(IN_BASKET)[1] is HandState.CONTAINER
    assert states((340.0, 20.0))[1] is HandState.REACH  # поднята к верхней полке
    assert states(None)[1] is None  # кисть не видна
    assert states(DOWN)[0] is HandState.BODY  # левая висит


def test_bending_to_low_shelf_counts_as_reach():
    # Человек наклонился к нижней полке: туловище наклонено, рука вытянута вниз-в сторону
    analyzer = ActionAnalyzer()
    kp = _keypoints((490.0, 320.0))
    assert analyzer._hand_states(BOX, kp, [])[1] is HandState.REACH


def test_took_from_shelf_and_put_in_basket():
    events, _ = _run(ActionAnalyzer(), [(DOWN, 3), (SHELF, 6), (DOWN, 3), (IN_BASKET, 4)])
    assert _types(events) == [EventType.TOOK_ITEM, EventType.PUT_IN_BASKET]
    took, put = events
    assert took.occurred_at < put.occurred_at
    assert took.customer_number == 1 and took.details["experimental"] is True
    assert took.details["reach_seconds"] >= 0.4


def test_short_touch_is_not_taking():
    # Коснулся полки на 2 кадра (0.25 с) и опустил руку в корзину — не взятие
    events, at = _run(ActionAnalyzer(), [(DOWN, 3), (SHELF, 3), (DOWN, 3), (IN_BASKET, 4)])
    assert events == []


def test_long_reach_without_basket_is_uncertain():
    analyzer = ActionAnalyzer()
    events, at = _run(analyzer, [(DOWN, 3), (SHELF, 14), (DOWN, 40)])
    assert _types(events) == [EventType.UNCERTAIN_ACTION]


def test_reach_then_leaving_view_is_uncertain():
    analyzer = ActionAnalyzer()
    events, at = _run(analyzer, [(DOWN, 3), (SHELF, 14), (DOWN, 3)])
    assert events == []
    assert _types(analyzer.forget(1, at)) == [EventType.UNCERTAIN_ACTION]


def test_returned_item_from_basket_to_shelf():
    analyzer = ActionAnalyzer(ActionConfig(report_returns=True))
    events, _ = _run(analyzer, [(IN_BASKET, 4), (DOWN, 2), (SHELF, 6), (DOWN, 40)])
    assert _types(events) == [EventType.RETURNED_ITEM]


def test_return_is_uncertain_by_default():
    # Правило возврата ненадёжно на записях — по умолчанию это «не определено»
    events, _ = _run(ActionAnalyzer(), [(IN_BASKET, 4), (DOWN, 2), (SHELF, 6), (DOWN, 40)])
    assert _types(events) == [EventType.UNCERTAIN_ACTION]


def test_basket_then_shelf_then_basket_is_next_item_not_return():
    # Обычные покупки: положил товар, потянулся за следующим и тоже положил в корзину
    events, _ = _run(
        ActionAnalyzer(),
        [
            (DOWN, 3),
            (SHELF, 6),
            (DOWN, 2),
            (IN_BASKET, 4),
            (DOWN, 2),
            (SHELF, 6),
            (DOWN, 2),
            (IN_BASKET, 4),
            (DOWN, 40),
        ],
    )
    assert _types(events) == [
        EventType.TOOK_ITEM,
        EventType.PUT_IN_BASKET,
        EventType.TOOK_ITEM,
        EventType.PUT_IN_BASKET,
    ]


def test_reach_and_basket_too_far_apart_are_not_linked():
    cfg = ActionConfig(link_seconds=2.0)
    events, _ = _run(ActionAnalyzer(cfg), [(SHELF, 6), (DOWN, 30), (IN_BASKET, 4)])
    assert EventType.TOOK_ITEM not in _types(events)


def test_single_frame_glitch_ignored():
    # Модель позы ошиблась на одном кадре — состояние руки не меняется
    events, _ = _run(ActionAnalyzer(), [(DOWN, 4), (SHELF, 1), (DOWN, 4), (IN_BASKET, 4)])
    assert events == []


def test_hidden_wrist_keeps_state():
    events, _ = _run(
        ActionAnalyzer(), [(DOWN, 3), (SHELF, 4), (None, 3), (SHELF, 2), (IN_BASKET, 4)]
    )
    assert _types(events) == [EventType.TOOK_ITEM, EventType.PUT_IN_BASKET]


def test_basket_of_another_person_is_ignored():
    far_basket = Container("basket", (600.0, 330.0, 640.0, 420.0), 0.8)
    analyzer = ActionAnalyzer()
    state = analyzer._hand_states(BOX, _keypoints((620.0, 360.0)), [far_basket])[1]
    assert state is not HandState.CONTAINER


def test_customers_are_independent():
    analyzer = ActionAnalyzer()
    a, _ = _run(analyzer, [(DOWN, 3), (SHELF, 6), (DOWN, 2)], number=1)
    b, _ = _run(analyzer, [(IN_BASKET, 4)], number=2)
    assert a == [] and b == []  # покупатель 2 не «положил» то, что взял покупатель 1


def test_no_events_without_keypoints():
    analyzer = ActionAnalyzer()
    events = [
        e for i in range(30) for e in analyzer.observe(1, BOX, None, [BASKET], FRAME, T0 + i * STEP)
    ]
    assert events == []


@pytest.mark.parametrize("event_type", [EventType.TOOK_ITEM, EventType.PUT_IN_BASKET])
def test_events_carry_snapshot_frame(event_type):
    events, _ = _run(ActionAnalyzer(), [(DOWN, 3), (SHELF, 6), (DOWN, 3), (IN_BASKET, 4)])
    event = next(e for e in events if e.type is event_type)
    assert event.frame is FRAME and event.bbox == BOX


def test_far_person_is_not_analyzed():
    # Человек далеко (рамка меньше 40 % высоты кадра) — точки рук ненадёжны
    tall = np.zeros((1200, 1600, 3), np.uint8)
    analyzer = ActionAnalyzer()
    events, at = [], T0
    for wrist, frames in [(DOWN, 3), (SHELF, 6), (DOWN, 3), (IN_BASKET, 4)]:
        for _ in range(frames):
            events += analyzer.observe(1, BOX, _keypoints(wrist), [BASKET], tall, at)
            at += STEP
    assert events == []


def test_walking_with_arms_forward_is_not_reach():
    # Человек идёт, толкая тележку: рука «вытянута», но он сместился на полроста
    analyzer = ActionAnalyzer()
    events, at = [], T0
    script = [(DOWN, 3)] + [(SHELF, 1)] * 6 + [(DOWN, 3), (IN_BASKET, 4)]
    shift = 0.0
    for wrist, frames in script:
        for _ in range(frames):
            box = (BOX[0] + shift, BOX[1], BOX[2] + shift, BOX[3])
            kp = _keypoints(wrist)
            kp[:, 0] += shift
            basket = Container(
                "basket",
                (BASKET.xyxy[0] + shift, *BASKET.xyxy[1:2], BASKET.xyxy[2] + shift, BASKET.xyxy[3]),
                0.8,
            )
            events += analyzer.observe(1, box, kp, [basket], FRAME, at)
            at += STEP
            if wrist == SHELF:
                shift += 25.0
    assert events == []
