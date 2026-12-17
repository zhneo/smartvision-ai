"""Настройки Backend (префикс SVB_ в .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BackendSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SVB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    #: SQLite для локальной работы. Для PostgreSQL:
    #: postgresql+asyncpg://user:password@host:5432/smartvision
    database_url: str = "sqlite+aiosqlite:///./data/smartvision.db"
    #: Папка для снимков событий
    media_dir: Path = Path("data/media")
    #: Токен администратора для скриптов и API (Bearer). Люди входят в Dashboard по паролю.
    admin_token: SecretStr | None = None

    # --- Dashboard (этап 4)
    #: Ключ подписи сессий. Пусто — случайный при каждом запуске (все выйдут после перезапуска).
    jwt_secret: SecretStr | None = None
    #: Сколько часов действует вход
    session_hours: int = Field(12, ge=1, le=24 * 30)
    #: true, если Dashboard открывается по HTTPS (на сервере). Локально — false.
    cookie_secure: bool = False
    #: Собранный интерфейс (npm run build). Пусто или нет папки — интерфейс не раздаётся.
    frontend_dir: Path = Path("frontend/dist")
    #: Камера «в сети», если Agent присылал сигнал не позже N секунд назад
    camera_online_seconds: int = Field(20, ge=5, le=600)

    #: Срок хранения событий и снимков в днях
    retention_days: int = Field(30, ge=1, le=3650)
    retention_check_minutes: int = Field(60, ge=1)

    #: Часовой пояс для отображения времени (в БД всё хранится в UTC)
    timezone: str = "Asia/Almaty"
    max_snapshot_bytes: int = Field(3_000_000, ge=10_000)
    #: Применять миграции БД при запуске сервера
    auto_migrate: bool = True

    # --- Telegram (этап 3)
    #: Токен бота от @BotFather. Пусто — бот выключен.
    telegram_bot_token: SecretStr | None = None
    #: Адрес Bot API. Менять только для собственного сервера Bot API или тестов.
    telegram_api_url: str = "https://api.telegram.org/bot"
    #: Срок действия кода подключения
    telegram_link_code_hours: int = Field(24, ge=1, le=24 * 30)
    #: Уведомления, включённые в новом чате (через запятую). Изменить в чате: /settings
    telegram_default_notify: str = "customer_detected"
    #: Прикладывать снимок к уведомлению
    telegram_send_photos: bool = True
    #: Не отправлять устаревшие уведомления (например, после долгого обрыва связи)
    telegram_max_delay_minutes: int = Field(10, ge=1, le=24 * 60)
    #: Не больше N уведомлений в минуту в один чат, остальные пропускаются
    telegram_max_per_minute: int = Field(20, ge=1, le=60)

    @field_validator("admin_token", "telegram_bot_token", "jwt_secret", mode="before")
    @classmethod
    def _empty_to_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("telegram_default_notify")
    @classmethod
    def _check_notify(cls, value: str) -> str:
        from smartvision_contracts import EventType

        allowed = {t.value for t in EventType}
        unknown = [t.strip() for t in value.split(",") if t.strip() and t.strip() not in allowed]
        if unknown:
            raise ValueError(f"Неизвестные типы событий: {', '.join(unknown)}")
        return value

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Неизвестный часовой пояс: {value}") from exc
        return value

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def telegram_default_types(self) -> list[str]:
        return [t.strip() for t in self.telegram_default_notify.split(",") if t.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> BackendSettings:
    return BackendSettings()
