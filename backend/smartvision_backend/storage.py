"""Хранение снимков событий на диске.

Структура: <media_dir>/snapshots/<store_id>/<ГГГГ-ММ-ДД>/<event_id>.jpg
В БД хранится путь относительно media_dir.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from datetime import datetime
from pathlib import Path

JPEG_MAGIC = b"\xff\xd8\xff"


class SnapshotError(ValueError):
    pass


class SnapshotStorage:
    def __init__(self, media_dir: Path) -> None:
        self.root = media_dir.expanduser().resolve()

    def save(self, store_id: uuid.UUID, event_id: uuid.UUID, at: datetime, data: bytes) -> str:
        if not data.startswith(JPEG_MAGIC):
            raise SnapshotError("Снимок должен быть в формате JPEG")
        relative = Path("snapshots") / str(store_id) / at.strftime("%Y-%m-%d") / f"{event_id}.jpg"
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)  # атомарно: читатель не увидит половину файла
        return relative.as_posix()

    def resolve(self, relative: str) -> Path:
        """Абсолютный путь с защитой от выхода за пределы media_dir."""
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise SnapshotError("Недопустимый путь к снимку")
        return path

    def delete(self, relative: str) -> None:
        with contextlib.suppress(OSError, SnapshotError):
            self.resolve(relative).unlink(missing_ok=True)

    def remove_empty_dirs(self) -> None:
        snapshots = self.root / "snapshots"
        if not snapshots.is_dir():
            return
        for directory in sorted(snapshots.glob("*/*"), reverse=True):
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
