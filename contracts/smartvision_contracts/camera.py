"""Роль камеры: от неё зависит, какие события камера может определять.

Роль — свойство камеры целиком, а не нарисованная зона: в Dashboard зоны и
виртуальные области не создаются (требование ТЗ), а в уведомлениях указывается
только номер камеры.
"""

from __future__ import annotations

from enum import StrEnum


class CameraRole(StrEnum):
    #: Торговый зал: появился / пропал из кадра, действия с товаром (экспериментально)
    FLOOR = "floor"
    #: Камера у входа: вошёл / вышел из магазина
    ENTRANCE = "entrance"
    #: Камера над кассой: подошёл к кассе
    CHECKOUT = "checkout"


class InsideSide(StrEnum):
    """С какой стороны кадра камеры у входа находится магазин (а с противоположной — улица)."""

    TOP = "top"
    BOTTOM = "bottom"
    LEFT = "left"
    RIGHT = "right"


CAMERA_ROLE_TITLES: dict[CameraRole, str] = {
    CameraRole.FLOOR: "Торговый зал",
    CameraRole.ENTRANCE: "У входа",
    CameraRole.CHECKOUT: "Над кассой",
}
