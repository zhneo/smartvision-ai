"""События по роли камеры: вошёл / вышел из магазина и подошёл к кассе.

Определяются только по траектории рамки человека — без зон и областей:

* **Камера у входа** знает лишь, с какой стороны кадра магазин. Положение
  человека переводится в число от 0 (край кадра со стороны улицы) до 1 (край
  со стороны магазина).

  - «Вошёл»: человек впервые замечен у края со стороны улицы и прошёл вглубь
    кадра не меньше, чем на ``min_travel``.
  - «Вышел»: человек шёл к улице не меньше ``min_travel`` и исчез из кадра у
    края со стороны улицы.

  Кто появился уже посреди кадра или просто постоял у двери, не получает ни
  того, ни другого события: система не создаёт событий, которых не видела.

* **Камера над кассой**: «подошёл к кассе», если покупатель пробыл в кадре
  ``checkout_seconds`` и всё это время оставался почти на месте. Прохождение
  мимо кассы событием не считается. Оплату система не определяет — для этого
  нужна интеграция с кассовой системой.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from smartvision_contracts import CameraRole, InsideSide

Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class RoleConfig:
    role: CameraRole = CameraRole.FLOOR
    #: Камера у входа: с какой стороны кадра магазин
    inside: InsideSide = InsideSide.TOP
    #: Положение (0…1) до которого человек считается «у края со стороны улицы»
    outside_max: float = 0.4
    #: На какую долю кадра человек должен пройти, чтобы засчитать вход или выход
    min_travel: float = 0.25
    #: Камера над кассой: сколько секунд покупатель должен оставаться у кассы
    checkout_seconds: float = 5.0
    #: Насколько (доля диагонали кадра) он может сместиться за это время
    checkout_max_motion: float = 0.2

    def __post_init__(self) -> None:
        if not 0 < self.outside_max < 1:
            raise ValueError("outside_max должен быть между 0 и 1")
        if not 0 < self.min_travel < 1:
            raise ValueError("min_travel должен быть между 0 и 1")
        if self.checkout_seconds <= 0:
            raise ValueError("checkout_seconds должен быть > 0")


def entrance_position(box: Box, width: int, height: int, inside: InsideSide) -> float:
    """Положение человека: 0 — край кадра со стороны улицы, 1 — со стороны магазина.

    По вертикали берутся ступни (нижний край рамки): они меньше всего зависят от
    роста и перспективы. По горизонтали — центр рамки.
    """
    x1, _, x2, y2 = box
    if inside in (InsideSide.TOP, InsideSide.BOTTOM):
        foot = min(max(y2 / height, 0.0), 1.0)
        return foot if inside is InsideSide.BOTTOM else 1.0 - foot
    center = min(max((x1 + x2) / 2 / width, 0.0), 1.0)
    return center if inside is InsideSide.RIGHT else 1.0 - center


@dataclass(slots=True)
class RoleTrack:
    """Траектория одного покупателя, нужная для событий по роли камеры."""

    start_pos: float | None = None
    min_pos: float = 1.0
    max_pos: float = 0.0
    last_pos: float | None = None
    entered: bool = False
    exited: bool = False
    at_checkout: bool = False
    #: (время, центр x, центр y) за последние checkout_seconds — для камеры над кассой
    recent: deque[tuple[datetime, float, float]] = field(default_factory=deque)


class RoleAnalyzer:
    """Решает, произошло ли событие роли камеры для конкретного покупателя."""

    def __init__(self, config: RoleConfig) -> None:
        self.config = config

    @property
    def role(self) -> CameraRole:
        return self.config.role

    def observe(
        self, track: RoleTrack, box: Box, width: int, height: int, at: datetime
    ) -> list[str]:
        """Учитывает новое положение покупателя. Возвращает «entered» / «checkout»."""
        cfg = self.config
        if cfg.role is CameraRole.ENTRANCE:
            pos = entrance_position(box, width, height, cfg.inside)
            if track.start_pos is None:
                track.start_pos = pos
            track.min_pos = min(track.min_pos, pos)
            track.max_pos = max(track.max_pos, pos)
            track.last_pos = pos
            if (
                not track.entered
                and track.start_pos <= cfg.outside_max
                and pos - track.min_pos >= cfg.min_travel
            ):
                track.entered = True
                return ["entered"]
            return []

        if cfg.role is CameraRole.CHECKOUT and not track.at_checkout:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            track.recent.append((at, cx, cy))
            window = timedelta(seconds=cfg.checkout_seconds)
            # Оставляем ровно одну точку старше окна — с неё окно и начинается
            while len(track.recent) > 1 and at - track.recent[1][0] >= window:
                track.recent.popleft()
            first_at = track.recent[0][0]
            if at - first_at < window:
                return []
            diagonal = (width**2 + height**2) ** 0.5
            xs = [p[1] for p in track.recent]
            ys = [p[2] for p in track.recent]
            spread = ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2) ** 0.5
            if spread <= cfg.checkout_max_motion * diagonal:
                track.at_checkout = True
                return ["checkout"]
        return []

    def left(self, track: RoleTrack) -> bool:
        """Покупатель пропал из кадра: был ли это выход из магазина."""
        cfg = self.config
        if cfg.role is not CameraRole.ENTRANCE or track.last_pos is None or track.exited:
            return False
        went_out = track.max_pos - track.last_pos >= cfg.min_travel
        if went_out and track.last_pos <= cfg.outside_max:
            track.exited = True
            return True
        return False
