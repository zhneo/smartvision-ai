"""Общий формат данных между Agent и Backend.

Пакет намеренно лёгкий (только pydantic), чтобы серверу не нужны были
torch и OpenCV.
"""

from smartvision_contracts.events import (
    EVENT_TYPE_INFO,
    BoundingBox,
    EventIn,
    EventType,
    EventTypeInfo,
)
from smartvision_contracts.heartbeat import CameraStatus, HeartbeatIn

__all__ = [
    "EVENT_TYPE_INFO",
    "BoundingBox",
    "CameraStatus",
    "EventIn",
    "EventType",
    "EventTypeInfo",
    "HeartbeatIn",
]
