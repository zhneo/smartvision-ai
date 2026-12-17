"""Чтение и обновление значений в файле .env (для локальной настройки)."""

from __future__ import annotations

import os
from pathlib import Path


def read_env_value(path: Path, key: str) -> str | None:
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            return value.strip().strip('"').strip("'")
    return None


def set_env_value(path: Path, key: str, value: str) -> None:
    """Заменяет KEY=... или добавляет строку в конец. Остальной файл не трогает."""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    replaced = False
    for i, line in enumerate(lines):
        name, sep, _ = line.partition("=")
        if sep and name.strip() == key:
            lines[i] = f"{key}={value}"
            replaced = True
    if not replaced:
        lines.append(f"{key}={value}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
