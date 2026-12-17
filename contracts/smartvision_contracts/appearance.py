"""Описание внешности покупателя: только цвета одежды.

Это не биометрия и не идентификация: цвет верха и низа помогает сотруднику
найти человека в зале на снимке. Хранится вместе с событием и удаляется по
сроку хранения. Значения в событии — английские ключи, перевод — здесь.
"""

from __future__ import annotations

from enum import StrEnum


class ClothingColor(StrEnum):
    BLACK = "black"
    WHITE = "white"
    GRAY = "gray"
    RED = "red"
    ORANGE = "orange"
    YELLOW = "yellow"
    GREEN = "green"
    LIGHT_BLUE = "light_blue"
    BLUE = "blue"
    PURPLE = "purple"
    PINK = "pink"
    BROWN = "brown"
    BEIGE = "beige"


#: Мужской род: «верх чёрный», «низ синий»
CLOTHING_COLOR_RU: dict[ClothingColor, str] = {
    ClothingColor.BLACK: "чёрный",
    ClothingColor.WHITE: "белый",
    ClothingColor.GRAY: "серый",
    ClothingColor.RED: "красный",
    ClothingColor.ORANGE: "оранжевый",
    ClothingColor.YELLOW: "жёлтый",
    ClothingColor.GREEN: "зелёный",
    ClothingColor.LIGHT_BLUE: "голубой",
    ClothingColor.BLUE: "синий",
    ClothingColor.PURPLE: "фиолетовый",
    ClothingColor.PINK: "розовый",
    ClothingColor.BROWN: "коричневый",
    ClothingColor.BEIGE: "бежевый",
}

#: Ключи в EventIn.details
UPPER_COLOR_KEY = "upper_color"
LOWER_COLOR_KEY = "lower_color"


def describe_clothing(details: dict) -> str | None:
    """«верх чёрный, низ синий» или None, если цвета не определены."""
    parts = []
    for key, label in ((UPPER_COLOR_KEY, "верх"), (LOWER_COLOR_KEY, "низ")):
        try:
            color = ClothingColor(details.get(key))
        except ValueError:
            continue
        parts.append(f"{label} {CLOTHING_COLOR_RU[color]}")
    return ", ".join(parts) or None
