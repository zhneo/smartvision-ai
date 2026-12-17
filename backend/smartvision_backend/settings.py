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
    #: Временный токен администратора для чтения API (до появления пользователей на этапе 4)
    admin_token: SecretStr | None = None

    #: Срок хранения событий и снимков в днях
    retention_days: int = Field(30, ge=1, le=3650)
    retention_check_minutes: int = Field(60, ge=1)

    #: Часовой пояс для отображения времени (в БД всё хранится в UTC)
    timezone: str = "Asia/Almaty"
    max_snapshot_bytes: int = Field(3_000_000, ge=10_000)
    #: Применять миграции БД при запуске сервера
    auto_migrate: bool = True

    @field_validator("admin_token", mode="before")
    @classmethod
    def _empty_to_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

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
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> BackendSettings:
    return BackendSettings()
