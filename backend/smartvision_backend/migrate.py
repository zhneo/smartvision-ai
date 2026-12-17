"""Миграции базы данных (Alembic) без alembic.ini — путь к миграциям берётся из пакета."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # «%» в пароле ломает ConfigParser — экранируем
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def upgrade(database_url: str, revision: str = "head") -> None:
    """Применяет миграции. Вызывать вне работающего event loop (или в отдельном потоке)."""
    command.upgrade(alembic_config(database_url), revision)


def make_migration(database_url: str, message: str) -> None:
    """Создаёт файл миграции по изменениям в models.py (для разработчиков)."""
    command.revision(alembic_config(database_url), message=message, autogenerate=True)
