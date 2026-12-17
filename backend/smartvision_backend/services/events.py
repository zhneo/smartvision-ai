"""Приём событий от Agent."""

from __future__ import annotations

import asyncio
import logging
import uuid

from smartvision_contracts import EventIn
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from smartvision_backend.models import Camera, Customer, Event
from smartvision_backend.storage import SnapshotStorage
from smartvision_backend.telegram.linking import enqueue_notifications

log = logging.getLogger(__name__)


class EventConflictError(Exception):
    """event_id уже занят событием другого магазина."""


async def ingest_event(
    session: AsyncSession,
    storage: SnapshotStorage,
    store_id: uuid.UUID,
    payload: EventIn,
    snapshot: bytes | None,
    notify: bool = False,
) -> tuple[Event, bool]:
    """Сохраняет событие. Возвращает (событие, создано ли новое).

    Повторная отправка того же event_id (Agent не получил ответ и отправил снова)
    возвращает уже сохранённое событие. notify — поставить уведомления Telegram
    в очередь (в той же транзакции, что и событие).
    """
    existing = await session.get(Event, payload.event_id)
    if existing is not None:
        if existing.store_id != store_id:
            raise EventConflictError(str(payload.event_id))
        return existing, False

    camera = await _get_or_create_camera(session, store_id, payload)
    customer = await _get_or_create_customer(session, store_id, camera, payload)
    camera.last_event_at = max(filter(None, [camera.last_event_at, payload.occurred_at]))

    snapshot_path = None
    if snapshot:
        snapshot_path = await asyncio.to_thread(
            storage.save, store_id, payload.event_id, payload.occurred_at, snapshot
        )

    event = Event(
        id=payload.event_id,
        store_id=store_id,
        camera_id=camera.id,
        customer_id=customer.id,
        type=payload.type.value,
        occurred_at=payload.occurred_at,
        confidence=payload.confidence,
        bbox=payload.bbox.model_dump() if payload.bbox else None,
        details=payload.details,
        snapshot_path=snapshot_path,
    )
    session.add(event)
    try:
        if notify:
            await session.flush()
            await enqueue_notifications(session, event)
        await session.commit()
    except IntegrityError:
        # Тот же event_id пришёл параллельно двумя запросами
        await session.rollback()
        if snapshot_path:
            storage.delete(snapshot_path)
        existing = await session.get(Event, payload.event_id)
        if existing is None:
            raise
        return existing, False
    except Exception:
        await session.rollback()
        if snapshot_path:
            storage.delete(snapshot_path)
        raise

    await session.refresh(event, ["camera", "customer"])
    return event, True


async def _get_or_create_camera(
    session: AsyncSession, store_id: uuid.UUID, payload: EventIn
) -> Camera:
    camera = await session.scalar(
        select(Camera).where(Camera.store_id == store_id, Camera.camera_key == payload.camera_key)
    )
    if camera is None:
        camera = Camera(store_id=store_id, camera_key=payload.camera_key, name=payload.camera_name)
        session.add(camera)
        await session.flush()
        log.info("Новая камера %s (%s) в магазине %s", camera.name, camera.camera_key, store_id)
    elif camera.name != payload.camera_name:
        camera.name = payload.camera_name
    return camera


async def _get_or_create_customer(
    session: AsyncSession, store_id: uuid.UUID, camera: Camera, payload: EventIn
) -> Customer:
    customer = await session.scalar(
        select(Customer).where(
            Customer.camera_id == camera.id,
            Customer.session_id == payload.session_id,
            Customer.number == payload.customer_number,
        )
    )
    if customer is None:
        customer = Customer(
            store_id=store_id,
            camera_id=camera.id,
            session_id=payload.session_id,
            number=payload.customer_number,
            first_seen_at=payload.occurred_at,
            last_seen_at=payload.occurred_at,
        )
        session.add(customer)
        await session.flush()
    else:
        customer.first_seen_at = min(customer.first_seen_at, payload.occurred_at)
        customer.last_seen_at = max(customer.last_seen_at, payload.occurred_at)
    return customer
