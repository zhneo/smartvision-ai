"""Анализ последовательности движений рук: взял с полки, положил в корзину, вернул.

Как это работает (экспериментально)
-----------------------------------
Для каждой кисти покупателя на каждом кадре определяется одно из состояний:

* **тянется** — рука вытянута (кисть далеко от плеча) и отведена от оси
  туловища и от вертикали, или кисть поднята выше плеча. Так руку протягивают
  к полке, в том числе наклонившись к нижней;
* **в корзине** — кисть внутри рамки корзины или тележки этого покупателя или
  чуть выше края (товар опускают через край, держа за верх);
* **у тела** — всё остальное.

Состояние засчитывается, только если держится ``min_state_frames`` кадров
подряд — одиночные ошибки модели позы не дают событий.

События — по последовательности, а не по одному кадру:

* рука тянулась к полке ≥ ``min_reach_seconds``, а затем в течение
  ``link_seconds`` опустилась в корзину → «взял товар с полки» и «положил
  товар в корзину»;
* рука вышла из корзины, в течение ``link_seconds`` тянулась к полке
  ≥ ``min_reach_seconds`` и в корзину больше не вернулась → «вернул товар на
  полку» (только при ``report_returns``, иначе — «не определено»: на записях
  магазина это правило ненадёжно). Решение откладывается: если рука снова опустилась в корзину, это
  следующий товар, а не возврат;
* рука долго тянулась к полке (≥ ``uncertain_reach_seconds``), но в корзину не
  опустилась → «действие не удалось определить уверенно»: покупатель мог взять
  товар в руку, а мог только посмотреть;
* короткое касание полки событий не создаёт.

Конкретный товар не определяется. Система не делает выводов о краже и не
определяет оплату.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

import numpy as np
from smartvision_contracts import EventType

from smartvision_core.actions.containers import Container

# Индексы точек тела COCO
L_SHOULDER, R_SHOULDER, L_WRIST, R_WRIST, L_HIP, R_HIP = 5, 6, 9, 10, 11, 12
WRISTS = ((L_WRIST, L_SHOULDER), (R_WRIST, R_SHOULDER))

Box = tuple[float, float, float, float]


class HandState(Enum):
    BODY = "body"
    REACH = "reach"
    CONTAINER = "container"


@dataclass(frozen=True, slots=True)
class ActionConfig:
    #: Минимальная уверенность точки тела
    keypoint_confidence: float = 0.35
    #: Рука протянута: кисть дальше от плеча, чем эта доля «масштаба тела» (длины туловища)…
    reach_extension: float = 0.6
    #: …и рука отклонена от оси туловища больше чем на столько градусов (опущенная рука
    #: идёт вдоль туловища, даже если человек наклонился к нижней полке)
    reach_angle_degrees: float = 30.0
    #: Кисть выше плеча на эту долю масштаба — рука поднята к верхней полке
    raise_offset: float = 0.15
    #: Сколько кадров подряд должно держаться состояние руки
    min_state_frames: int = 2
    #: Минимальная длительность «тянется к полке» для взятия или возврата
    min_reach_seconds: float = 0.4
    #: За сколько секунд полка и корзина должны смениться, чтобы связать их в одно действие
    link_seconds: float = 4.0
    #: Долгое протягивание без корзины → «действие не определено»
    uncertain_reach_seconds: float = 1.2
    #: Не чаще одного «не определено» на покупателя за это время
    uncertain_cooldown_seconds: float = 15.0
    #: Сообщать «вернул товар на полку». На записях магазина это правило ошибалось чаще,
    #: чем срабатывало верно, поэтому по умолчанию такие случаи — «не определено»
    report_returns: bool = False
    #: Человек ниже этой доли высоты кадра — слишком далеко, точки рук ненадёжны
    min_person_height: float = 0.4
    #: За время протягивания человек сместился больше чем на эту долю своего роста —
    #: он шёл (например, толкал тележку), а не брал товар с полки
    max_reach_motion: float = 0.25
    #: Две руки кладут один товар — не считать это двумя взятиями
    took_cooldown_seconds: float = 1.5
    #: Насколько выше корзины или тележки ещё считается «у корзины»: товар держат за верх
    #: и опускают через край, поэтому кисть бывает выше края на длину бутылки
    #: (доля масштаба тела). Корзину и тележку детектор путает, поэтому правило общее.
    container_margin: float = 0.55


@dataclass(frozen=True, slots=True)
class ActionEvent:
    type: EventType
    customer_number: int
    occurred_at: datetime
    #: Кадр для снимка (только чтение)
    frame: np.ndarray = field(repr=False, compare=False)
    bbox: Box
    details: dict = field(default_factory=dict)


@dataclass(slots=True)
class _Moment:
    at: datetime
    frame: np.ndarray = field(repr=False)
    bbox: Box


@dataclass(slots=True)
class _Hand:
    state: HandState = HandState.BODY
    candidate: HandState = HandState.BODY
    candidate_frames: int = 0
    #: Когда рука начала тянуться к полке (для длительности протягивания)
    reach_started: datetime | None = None
    #: Где стоял человек, когда рука начала тянуться
    reach_box: Box | None = None


@dataclass(slots=True)
class _Reach:
    start: datetime
    end: _Moment
    used: bool = False
    #: Перед протягиванием рука была в корзине — возможно, это возврат товара
    from_container: bool = False

    @property
    def seconds(self) -> float:
        return (self.end.at - self.start).total_seconds()


@dataclass(slots=True)
class _Customer:
    hands: list[_Hand] = field(default_factory=lambda: [_Hand(), _Hand()])
    #: Последнее завершённое протягивание к полке, ещё не связанное с корзиной
    reach: _Reach | None = None
    #: Когда рука последний раз вышла из корзины (и это ещё не связано с возвратом)
    container_left: datetime | None = None
    last_uncertain: datetime | None = None
    last_took: datetime | None = None


class ActionAnalyzer:
    """Состояние рук покупателей одной камеры внутри сессии."""

    def __init__(self, config: ActionConfig | None = None) -> None:
        self.config = config or ActionConfig()
        self._customers: dict[int, _Customer] = {}

    def observe(
        self,
        number: int,
        box: Box,
        keypoints: np.ndarray | None,
        containers: list[Container],
        frame: np.ndarray,
        at: datetime,
    ) -> list[ActionEvent]:
        customer = self._customers.setdefault(number, _Customer())
        events: list[ActionEvent] = []
        if (box[3] - box[1]) < self.config.min_person_height * frame.shape[0]:
            keypoints = None  # далеко от камеры: руки не анализируем
        states = self._hand_states(box, keypoints, containers)
        moment = _Moment(at, frame, box)
        for hand, state in zip(customer.hands, states, strict=True):
            if state is None:  # кисть не видна — состояние не меняем
                continue
            changed_from = self._debounce(hand, state, at)
            if changed_from is None:
                continue
            events += self._on_change(number, customer, hand, changed_from, moment)
        events += self._expire(number, customer, at)
        return events

    def forget(self, number: int, at: datetime) -> list[ActionEvent]:
        """Покупатель пропал из кадра: незавершённые протягивания → «не определено»."""
        customer = self._customers.pop(number, None)
        if customer is None:
            return []
        far_future = at + timedelta(seconds=self.config.link_seconds + 1)
        return self._expire(number, customer, far_future)

    def reset(self) -> None:
        self._customers.clear()

    # ------------------------------------------------------------------ состояния рук

    def _hand_states(
        self, box: Box, keypoints: np.ndarray | None, containers: list[Container]
    ) -> list[HandState | None]:
        cfg = self.config
        if keypoints is None:
            return [None, None]
        kp = np.asarray(keypoints, dtype=np.float32)
        visible = kp[:, 2] >= cfg.keypoint_confidence

        def point(i: int) -> np.ndarray | None:
            return kp[i, :2] if visible[i] else None

        shoulders = [p for p in (point(L_SHOULDER), point(R_SHOULDER)) if p is not None]
        if not shoulders:
            return [None, None]
        shoulder_mid = np.mean(shoulders, axis=0)
        hips = [p for p in (point(L_HIP), point(R_HIP)) if p is not None]
        box_height = box[3] - box[1]
        if hips:
            hip_mid = np.mean(hips, axis=0)
            scale = max(float(np.linalg.norm(hip_mid - shoulder_mid)), 0.15 * box_height)
            axis = (hip_mid - shoulder_mid) / max(
                float(np.linalg.norm(hip_mid - shoulder_mid)), 1.0
            )
        else:
            scale = 0.3 * box_height
            axis = np.array([0.0, 1.0], np.float32)  # туловище не видно — считаем вертикальным
        mine = [c for c in containers if _belongs_to(c.xyxy, box)]

        result: list[HandState | None] = []
        for wrist_i, shoulder_i in WRISTS:
            wrist = point(wrist_i)
            if wrist is None:
                result.append(None)
                continue
            wx, wy = float(wrist[0]), float(wrist[1])
            if any(self._inside(wx, wy, c, scale) for c in mine):
                result.append(HandState.CONTAINER)
                continue
            shoulder = point(shoulder_i)
            sx, sy = (
                (float(shoulder[0]), float(shoulder[1]))
                if shoulder is not None
                else (float(shoulder_mid[0]), float(shoulder_mid[1]))
            )
            dx, dy = wx - sx, wy - sy
            length = math.hypot(dx, dy)
            extension = length / scale
            cos = (dx * float(axis[0]) + dy * float(axis[1])) / max(length, 1e-6)
            along_torso = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
            from_vertical = math.degrees(math.atan2(abs(dx), dy))
            # Наклонившись к нижней полке, человек наклоняет и туловище — поэтому
            # засчитываем отклонение и от оси туловища, и от вертикали
            angle = max(along_torso, from_vertical)
            extended = extension >= cfg.reach_extension and angle >= cfg.reach_angle_degrees
            raised = wy <= sy - cfg.raise_offset * scale
            result.append(HandState.REACH if extended or raised else HandState.BODY)
        return result

    def _inside(self, x: float, y: float, container: Container, scale: float) -> bool:
        x1, y1, x2, y2 = container.xyxy
        top = y1 - self.config.container_margin * scale
        return x1 <= x <= x2 and top <= y <= y2

    def _debounce(self, hand: _Hand, state: HandState, at: datetime) -> HandState | None:
        """Обновляет состояние руки. Возвращает прежнее состояние, если оно сменилось."""
        if state is hand.state:
            hand.candidate, hand.candidate_frames = state, 0
            return None
        if state is hand.candidate:
            hand.candidate_frames += 1
        else:
            hand.candidate, hand.candidate_frames = state, 1
        if hand.candidate_frames < self.config.min_state_frames:
            return None
        previous = hand.state
        hand.state, hand.candidate_frames = state, 0
        return previous

    # ------------------------------------------------------------------ события

    def _stood_still(self, start: Box | None, now: _Moment) -> bool:
        if start is None:
            return True
        height = max(start[3] - start[1], now.bbox[3] - now.bbox[1], 1.0)
        dx = (start[0] + start[2] - now.bbox[0] - now.bbox[2]) / 2
        dy = start[3] - now.bbox[3]  # по ногам: человек мог наклониться
        return math.hypot(dx, dy) <= self.config.max_reach_motion * height

    def _on_change(
        self,
        number: int,
        customer: _Customer,
        hand: _Hand,
        previous: HandState,
        now: _Moment,
    ) -> list[ActionEvent]:
        cfg = self.config
        link = timedelta(seconds=cfg.link_seconds)
        events: list[ActionEvent] = []

        if previous is HandState.REACH and hand.reach_started is not None:
            # Рука вернулась от полки
            reach = _Reach(start=hand.reach_started, end=now)
            hand.reach_started = None
            if reach.seconds >= cfg.min_reach_seconds and self._stood_still(hand.reach_box, now):
                left = customer.container_left
                reach.from_container = left is not None and reach.start - left <= link
                # Решение откладываем: если рука снова опустится в корзину — это взятие
                # следующего товара, если нет — возврат (или неопределённое действие)
                events += self._resolve(number, customer)
                customer.reach = reach

        if hand.state is HandState.REACH:
            hand.reach_started = now.at
            hand.reach_box = now.bbox

        if hand.state is HandState.CONTAINER:
            pending = customer.reach
            if pending and not pending.used and now.at - pending.end.at <= link:
                pending.used = True
                customer.reach = None
                cooldown = timedelta(seconds=cfg.took_cooldown_seconds)
                if customer.last_took is None or now.at - customer.last_took > cooldown:
                    customer.last_took = now.at
                    events.append(self._event(EventType.TOOK_ITEM, number, pending.end, pending))
                    events.append(self._event(EventType.PUT_IN_BASKET, number, now, None))

        if previous is HandState.CONTAINER:
            customer.container_left = now.at
        return events

    def _expire(self, number: int, customer: _Customer, at: datetime) -> list[ActionEvent]:
        pending = customer.reach
        if pending is None or pending.used:
            return []
        if at - pending.end.at <= timedelta(seconds=self.config.link_seconds):
            return []
        return self._resolve(number, customer)

    def _resolve(self, number: int, customer: _Customer) -> list[ActionEvent]:
        """Протягивание к полке, после которого рука не опустилась в корзину."""
        cfg = self.config
        pending = customer.reach
        customer.reach = None
        if pending is None or pending.used:
            return []
        if pending.from_container:
            customer.container_left = None
            if cfg.report_returns:
                return [self._event(EventType.RETURNED_ITEM, number, pending.end, pending)]
        elif pending.seconds < cfg.uncertain_reach_seconds:
            return []  # короткое касание полки — не событие
        cooldown = timedelta(seconds=cfg.uncertain_cooldown_seconds)
        if customer.last_uncertain and pending.end.at - customer.last_uncertain < cooldown:
            return []
        customer.last_uncertain = pending.end.at
        return [self._event(EventType.UNCERTAIN_ACTION, number, pending.end, pending)]

    @staticmethod
    def _event(
        event_type: EventType, number: int, moment: _Moment, reach: _Reach | None
    ) -> ActionEvent:
        details: dict = {"experimental": True}
        if reach is not None:
            details["reach_seconds"] = round(reach.seconds, 1)
        return ActionEvent(event_type, number, moment.at, moment.frame, moment.bbox, details)


def _belongs_to(container: Box, person: Box) -> bool:
    """Корзина или тележка рядом с этим покупателем (перекрывает расширенную рамку)."""
    px1, py1, px2, py2 = person
    width, height = px2 - px1, py2 - py1
    ex1, ex2 = px1 - 0.6 * width, px2 + 0.6 * width
    ey1, ey2 = py1 + 0.25 * height, py2 + 0.2 * height
    cx1, cy1, cx2, cy2 = container
    return cx1 < ex2 and cx2 > ex1 and cy1 < ey2 and cy2 > ey1
