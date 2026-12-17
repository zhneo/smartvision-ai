"""Локальная очередь событий (SQLite) — события не теряются без интернета.

Событие сначала записывается в очередь, затем отдельный поток отправляет его
на Backend и удаляет из очереди только после подтверждения.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    event_id        TEXT PRIMARY KEY,
    payload         TEXT NOT NULL,
    snapshot        BLOB,
    created_at      REAL NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL NOT NULL,
    last_error      TEXT
);
CREATE INDEX IF NOT EXISTS ix_outbox_next ON outbox(next_attempt_at);
"""


@dataclass(frozen=True, slots=True)
class OutboxItem:
    event_id: str
    payload: str
    snapshot: bytes | None
    attempts: int


class Outbox:
    def __init__(self, path: Path, max_items: int = 5000) -> None:
        self.path = path
        self.max_items = max_items
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self.new_item = threading.Event()

    def put(self, event_id: str, payload: str, snapshot: bytes | None) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO outbox(event_id, payload, snapshot, created_at, "
                "next_attempt_at) VALUES (?, ?, ?, ?, ?)",
                (event_id, payload, snapshot, now, now),
            )
            self._enforce_limit()
        self.new_item.set()

    def due(self, limit: int = 20) -> list[OutboxItem]:
        """События, которые пора отправить (старые — первыми)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT event_id, payload, snapshot, attempts FROM outbox "
                "WHERE next_attempt_at <= ? ORDER BY created_at LIMIT ?",
                (time.time(), limit),
            ).fetchall()
        return [OutboxItem(r[0], r[1], r[2], r[3]) for r in rows]

    def remove(self, event_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM outbox WHERE event_id = ?", (event_id,))

    def retry_later(self, event_id: str, delay_s: float, error: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE outbox SET attempts = attempts + 1, next_attempt_at = ?, last_error = ? "
                "WHERE event_id = ?",
                (time.time() + delay_s, error[:500], event_id),
            )

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _enforce_limit(self) -> None:
        """Защита диска: при долгом отсутствии связи удаляются самые старые события."""
        total = self._conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        overflow = total - self.max_items
        if overflow > 0:
            self._conn.execute(
                "DELETE FROM outbox WHERE event_id IN "
                "(SELECT event_id FROM outbox ORDER BY created_at LIMIT ?)",
                (overflow,),
            )
            log.warning(
                "Очередь событий переполнена (%d): удалено %d самых старых. Нет связи с Backend?",
                self.max_items,
                overflow,
            )
