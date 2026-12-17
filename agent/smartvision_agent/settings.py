"""Настройки Agent из .env и переменных окружения (префикс SV_)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from smartvision_contracts import CameraRole, InsideSide
from smartvision_core.config import DetectorConfig, PipelineConfig, TrackerConfig
from smartvision_core.events import RoleConfig
from smartvision_core.video import SourceSpec, SourceType


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SV_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Источник
    source_type: SourceType = SourceType.WEBCAM
    camera_name: str = "Камера №1"
    #: Уникальный ключ камеры в магазине (латиница, цифры, - _ .)
    camera_key: str = Field("cam-1", pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    webcam_index: int = Field(0, ge=0)
    video_file: Path | None = None
    loop_video: bool = True
    rtsp_url: SecretStr | None = None
    capture_width: int | None = Field(1280, ge=160)
    capture_height: int | None = Field(720, ge=120)

    # Производительность
    max_frame_width: int | None = Field(1280, ge=320)
    target_fps: float = Field(8.0, gt=0, le=60)

    # Модель
    model: str = "yolo26n.pt"
    models_dir: Path = Path("models")
    device: str = "cpu"
    imgsz: int = Field(640, ge=160, le=1920)
    detector_confidence: float = Field(0.15, gt=0, lt=1)

    # Трекинг
    lost_track_seconds: float = Field(2.0, gt=0, le=30)
    min_frames_to_confirm: int = Field(3, ge=1, le=100)

    # События
    #: Через сколько секунд отсутствия в кадре фиксировать «покупатель пропал из кадра».
    #: Должно быть больше lost_track_seconds, иначе вернувшийся человек получит событие дважды.
    left_view_seconds: float = Field(3.0, gt=0, le=600)

    # Роль камеры (этап 5)
    #: floor — торговый зал, entrance — у входа, checkout — над кассой
    camera_role: CameraRole = CameraRole.FLOOR
    #: Камера у входа: с какой стороны кадра находится магазин (top/bottom/left/right)
    entrance_inside: InsideSide = InsideSide.TOP
    #: Камера у входа: на какую долю кадра человек должен пройти, чтобы засчитать вход/выход
    entrance_min_travel: float = Field(0.25, gt=0, lt=1)
    #: Камера над кассой: сколько секунд покупатель стоит у кассы, чтобы засчитать подход
    checkout_seconds: float = Field(5.0, gt=0, le=120)

    # Действия с товаром (этап 5, экспериментально)
    #: Включить определение «взял / положил в корзину / вернул» (только камера зала)
    actions_enabled: bool = False
    #: Модель позы: находит людей и точки тела (кисти рук) вместо обычного детектора
    pose_model: str = "yolo26n-pose.pt"
    #: Детектор корзин и тележек
    container_model: str = "yoloe-11s-seg-pf.pt"
    #: Запускать детектор корзин на каждом N-м анализируемом кадре (он медленнее)
    container_every: int = Field(4, ge=1, le=60)
    #: Сообщать «вернул товар». По умолчанию такие случаи — «не определено»:
    #: на тестовых записях это правило было ненадёжным
    actions_report_returns: bool = False

    # Связь с Backend
    #: Пусто — события только пишутся в лог, на сервер не отправляются
    backend_url: str | None = "http://127.0.0.1:8000"
    agent_key: SecretStr | None = None
    outbox_path: Path = Path("data/agent_outbox.db")
    outbox_max_items: int = Field(5000, ge=100)

    #: Как часто сообщать Backend состояние камеры (для страниц Cameras и Live)
    heartbeat_seconds: float = Field(5.0, ge=1, le=300)

    # Локальный просмотр (Live Monitoring). Видео не уходит на Backend: Dashboard
    # показывает его напрямую с этого компьютера.
    live_enabled: bool = True
    #: 127.0.0.1 — только этот компьютер. 0.0.0.0 — вся локальная сеть.
    live_host: str = "127.0.0.1"
    live_port: int = Field(8765, ge=1, le=65535)
    #: Адрес, по которому браузер достаёт до Agent, если Dashboard открыт с другого
    #: устройства, например http://192.168.1.20:8765. Пусто — http://127.0.0.1:<порт>.
    live_public_url: str | None = None
    #: Адреса Dashboard, которым разрешено управлять просмотром (через запятую)
    dashboard_origins: str = (
        "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173"
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator(
        "rtsp_url",
        "video_file",
        "capture_width",
        "capture_height",
        "backend_url",
        "agent_key",
        "live_public_url",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value):
        # В .env пустая строка «SV_RTSP_URL=» означает «не задано»
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _check_left_view(self) -> AgentSettings:
        if self.left_view_seconds <= self.lost_track_seconds:
            raise ValueError(
                f"SV_LEFT_VIEW_SECONDS ({self.left_view_seconds}) должно быть больше "
                f"SV_LOST_TRACK_SECONDS ({self.lost_track_seconds})"
            )
        return self

    def role_config(self) -> RoleConfig:
        return RoleConfig(
            role=self.camera_role,
            inside=self.entrance_inside,
            min_travel=self.entrance_min_travel,
            checkout_seconds=self.checkout_seconds,
        )

    def source_spec(self) -> SourceSpec:
        return SourceSpec(
            type=self.source_type,
            webcam_index=self.webcam_index,
            video_file=self.video_file,
            loop_video=self.loop_video,
            rtsp_url=self.rtsp_url,
            capture_width=self.capture_width,
            capture_height=self.capture_height,
        )

    def source_label(self) -> str:
        """Источник для Dashboard — без пароля и без полного пути к файлу."""
        from smartvision_core.video.security import mask_url

        match self.source_type:
            case SourceType.WEBCAM:
                return f"Веб-камера {self.webcam_index}"
            case SourceType.FILE:
                return self.video_file.name if self.video_file else "видеофайл"
            case SourceType.RTSP:
                url = self.rtsp_url.get_secret_value() if self.rtsp_url else ""
                # Параметры после «?» у некоторых камер содержат пароль — убираем целиком
                return mask_url(url.split("?", 1)[0])[:300]
        return str(self.source_type)

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.dashboard_origins.split(",") if o.strip()]

    @property
    def actions_active(self) -> bool:
        """Действия с товаром определяются только камерой торгового зала."""
        return self.actions_enabled and self.camera_role is CameraRole.FLOOR

    def pipeline_config(self) -> PipelineConfig:
        return PipelineConfig(
            detector=DetectorConfig(
                model=self.pose_model if self.actions_active else self.model,
                device=self.device,
                imgsz=self.imgsz,
                confidence=self.detector_confidence,
            ),
            tracker=TrackerConfig(
                lost_track_seconds=self.lost_track_seconds,
                min_frames_to_confirm=self.min_frames_to_confirm,
            ),
            target_fps=self.target_fps,
            max_frame_width=self.max_frame_width,
            container_model=self.container_model if self.actions_active else None,
            container_every=self.container_every,
        )
