import numpy as np
import pytest
from smartvision_contracts.appearance import ClothingColor, describe_clothing
from smartvision_core.appearance import Appearance, estimate_appearance

BGR = {
    ClothingColor.RED: (30, 30, 210),
    ClothingColor.BLUE: (170, 60, 20),
    ClothingColor.BLACK: (20, 20, 20),
    ClothingColor.WHITE: (235, 235, 235),
    ClothingColor.GREEN: (40, 170, 40),
    ClothingColor.YELLOW: (30, 220, 230),
    ClothingColor.GRAY: (128, 128, 128),
    ClothingColor.BROWN: (30, 70, 120),
    ClothingColor.BEIGE: (170, 205, 225),
}


def person(upper, lower, size=(480, 640)) -> tuple[np.ndarray, tuple]:
    h, w = size
    frame = np.full((h, w, 3), 90, np.uint8)
    x1, y1, x2, y2 = 200, 60, 300, 400
    ph = y2 - y1
    frame[y1 : y1 + int(ph * 0.55), x1:x2] = upper
    frame[y1 + int(ph * 0.55) : y2, x1:x2] = lower
    return frame, (x1, y1, x2, y2)


@pytest.mark.parametrize("color", list(BGR))
def test_detects_solid_colors(color):
    frame, bbox = person(BGR[color], BGR[color])
    result = estimate_appearance(frame, bbox)
    assert result == Appearance(color, color)


def test_upper_and_lower_differ():
    frame, bbox = person(BGR[ClothingColor.RED], BGR[ClothingColor.BLUE])
    assert estimate_appearance(frame, bbox).as_details() == {
        "upper_color": "red",
        "lower_color": "blue",
    }


def test_mixed_pattern_gives_no_color():
    frame, bbox = person(BGR[ClothingColor.RED], BGR[ClothingColor.BLUE])
    x1, y1, x2, y2 = bbox
    palette = [
        BGR[c]
        for c in (ClothingColor.RED, ClothingColor.GREEN, ClothingColor.YELLOW, ClothingColor.WHITE)
    ]
    for row in range(y1, y1 + 190, 16):  # клетка 16 px из четырёх цветов, по 25%
        for col in range(x1, x2, 16):
            frame[row : row + 16, col : col + 16] = palette[(row // 16 + col // 16) % 4]
    assert estimate_appearance(frame, bbox).upper is None


def test_small_or_cut_person_is_skipped():
    frame, _ = person(BGR[ClothingColor.RED], BGR[ClothingColor.BLUE])
    assert estimate_appearance(frame, (200, 300, 240, 360)) == Appearance()
    # Обрезан снизу краем кадра — цвет низа неизвестен
    cut = estimate_appearance(frame, (200, 60, 300, 480))
    assert cut.upper is ClothingColor.RED and cut.lower is None
    # Обрезан сбоку — в рамку попадает фон, цвета не указываем
    assert estimate_appearance(frame, (560, 60, 640, 400)) == Appearance()


def test_describe_clothing_texts():
    assert describe_clothing({"upper_color": "black", "lower_color": "blue"}) == (
        "верх чёрный, низ синий"
    )
    assert describe_clothing({"lower_color": "light_blue"}) == "низ голубой"
    assert describe_clothing({"upper_color": "nonsense"}) is None
    assert describe_clothing({}) is None
