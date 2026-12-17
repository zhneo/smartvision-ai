"""Сигнал состояния камеры, который Agent отправляет на Backend каждые несколько секунд."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from smartvision_contracts.camera import CameraRole


class CameraStatus(StrEnum):
    CONNECTING = "connecting"
    STREAMING = "streaming"
    RECONNECTING = "reconnecting"
    PAUSED = "paused"
    FINISHED = "finished"
    ERROR = "error"


class HeartbeatIn(BaseModel):
    camera_key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    camera_name: str = Field(min_length=1, max_length=120)
    status: CameraStatus
    #: webcam / file / rtsp
    source_type: str = Field(max_length=10)
    #: Источник без пароля (Agent маскирует учётные данные RTSP)
    source_label: str = Field(max_length=300)
    frame_width: int | None = Field(default=None, ge=1, le=10000)
    frame_height: int | None = Field(default=None, ge=1, le=10000)
    #: Фактическая скорость анализа, кадр/с
    fps: float | None = Field(default=None, ge=0, le=1000)
    #: Локальный просмотр с рамками на компьютере Agent (адрес с одноразовым токеном)
    live_url: str | None = Field(default=None, max_length=500)
    #: Сколько подтверждённых покупателей сейчас в кадре
    in_view: int = Field(default=0, ge=0, le=10000)
    #: Роль камеры (этап 5): определяет, какие события она может фиксировать
    camera_role: CameraRole = CameraRole.FLOOR
    #: Включено ли экспериментальное определение действий с товаром
    actions_enabled: bool = False

    @field_validator("live_url")
    @classmethod
    def _http_only(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("live_url должен начинаться с http:// или https://")
        return value

    @field_validator("source_label")
    @classmethod
    def _no_credentials(cls, value: str) -> str:
        # Последняя линия защиты: пароль RTSP не должен попасть в базу
        if "://" in value and "@" in value.split("://", 1)[1].split("/", 1)[0]:
            userinfo = value.split("://", 1)[1].split("@", 1)[0]
            if userinfo not in ("***", "***:***", ""):
                raise ValueError("source_label не должен содержать логин и пароль")
        return value
