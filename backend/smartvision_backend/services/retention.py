"""Автоматическое удаление старых событий, снимков и временных покупателей."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from smartvision_backend.db import utcnow
from smartvision_backend.models import Customer, Event
from smartvision_backend.storage import SnapshotStorage

log = logging.getLogger(__name__)
_BATCH = 500


@dataclass(slots=True)
class PurgeResult:
    events: int = 0
    snapshots: int = 0
    customers: int = 0


async def purge_expired(
    sessions: async_sessionmaker[AsyncSession], storage: SnapshotStorage, retention_days: int
) -> PurgeResult:
    """Удаляет всё, что старше retention_days. Работает порциями, чтобы не блокировать БД."""
    cutoff = utcnow() - timedelta(days=retention_days)
    result = PurgeResult()

    while True:
        async with sessions() as session:
            rows = (
                await session.execute(
                    select(Event.id, Event.snapshot_path)
                    .where(Event.occurred_at < cutoff)
                    .limit(_BATCH)
                )
            ).all()
            if not rows:
                break
            await session.execute(delete(Event).where(Event.id.in_([r.id for r in rows])))
            await session.commit()
        paths = [r.snapshot_path for r in rows if r.snapshot_path]
        await asyncio.to_thread(_delete_files, storage, paths)
        result.events += len(rows)
        result.snapshots += len(paths)

    async with sessions() as session:
        deleted = await session.execute(
            delete(Customer).where(
                Customer.last_seen_at < cutoff,
                ~exists().where(Event.customer_id == Customer.id),
            )
        )
        result.customers = deleted.rowcount or 0
        await session.commit()

    await asyncio.to_thread(storage.remove_empty_dirs)
    if result.events or result.customers:
        log.info(
            "Автоудаление (старше %d дн.): событий %d, снимков %d, покупателей %d",
            retention_days,
            result.events,
            result.snapshots,
            result.customers,
        )
    return result


def _delete_files(storage: SnapshotStorage, paths: list[str]) -> None:
    for path in paths:
        storage.delete(path)


async def retention_loop(
    sessions: async_sessionmaker[AsyncSession],
    storage: SnapshotStorage,
    retention_days: int,
    interval_minutes: int,
) -> None:
    """Фоновая задача сервера: проверка раз в interval_minutes."""
    while True:
        try:
            await purge_expired(sessions, storage, retention_days)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Ошибка автоудаления старых данных")
        await asyncio.sleep(interval_minutes * 60)
