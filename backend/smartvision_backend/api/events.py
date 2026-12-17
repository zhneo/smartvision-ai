"""История событий, магазины и камеры (только для администратора на этапе 2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from smartvision_contracts import EVENT_TYPE_INFO, EventType
from smartvision_contracts.appearance import describe_clothing
from sqlalchemy import func, select

from smartvision_backend.api.deps import SessionDep, SettingsDep, StorageDep, require_admin
from smartvision_backend.models import Camera, Customer, Event, Store
from smartvision_backend.schemas import CameraOut, EventOut, EventPage, StoreOut
from smartvision_backend.settings import BackendSettings
from smartvision_backend.storage import SnapshotError

router = APIRouter(prefix="/api/v1", tags=["events"], dependencies=[Depends(require_admin)])


def event_to_out(event: Event, settings: BackendSettings) -> EventOut:
    try:
        info = EVENT_TYPE_INFO[EventType(event.type)]
        title, emoji = info.title, info.emoji
    except ValueError:
        title, emoji = event.type, "•"
    number = event.customer.number
    return EventOut(
        id=event.id,
        store_id=event.store_id,
        type=event.type,
        type_title=title,
        type_emoji=emoji,
        occurred_at=event.occurred_at,
        occurred_at_local=event.occurred_at.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M:%S"),
        camera_id=event.camera_id,
        camera_key=event.camera.camera_key,
        camera_name=event.camera.name,
        customer_id=event.customer_id,
        customer_number=number,
        customer_label=f"Покупатель №{number:03d}",
        session_id=event.customer.session_id,
        confidence=event.confidence,
        bbox=event.bbox,
        details=event.details or {},
        appearance=describe_clothing(event.details or {}),
        snapshot_url=f"/api/v1/events/{event.id}/snapshot" if event.snapshot_path else None,
    )


def _as_utc(value: datetime | None, settings: BackendSettings) -> datetime | None:
    """Время без часового пояса в фильтрах считается местным временем магазина."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=settings.tz)


@router.get("/events", response_model=EventPage, summary="История событий")
async def list_events(
    session: SessionDep,
    settings: SettingsDep,
    store_id: uuid.UUID | None = None,
    camera_id: int | None = None,
    customer_id: int | None = None,
    session_id: Annotated[uuid.UUID | None, Query(description="Сессия отслеживания")] = None,
    type: Annotated[EventType | None, Query(description="Тип события")] = None,  # noqa: A002
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EventPage:
    conditions = []
    if store_id:
        conditions.append(Event.store_id == store_id)
    if camera_id:
        conditions.append(Event.camera_id == camera_id)
    if customer_id:
        conditions.append(Event.customer_id == customer_id)
    if session_id:
        conditions.append(Event.customer.has(Customer.session_id == session_id))
    if type:
        conditions.append(Event.type == type.value)
    if (start := _as_utc(date_from, settings)) is not None:
        conditions.append(Event.occurred_at >= start)
    if (end := _as_utc(date_to, settings)) is not None:
        conditions.append(Event.occurred_at < end)

    total = await session.scalar(select(func.count()).select_from(Event).where(*conditions))
    events = (
        await session.scalars(
            select(Event)
            .where(*conditions)
            .order_by(Event.occurred_at.desc(), Event.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return EventPage(
        items=[event_to_out(e, settings) for e in events],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/events/{event_id}", response_model=EventOut, summary="Одно событие")
async def get_event(event_id: uuid.UUID, session: SessionDep, settings: SettingsDep) -> EventOut:
    event = await session.get(Event, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Событие не найдено")
    return event_to_out(event, settings)


@router.get(
    "/events/{event_id}/snapshot",
    response_class=FileResponse,
    summary="Снимок события (JPEG)",
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def get_snapshot(event_id: uuid.UUID, session: SessionDep, storage: StorageDep):
    event = await session.get(Event, event_id)
    if event is None or not event.snapshot_path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Снимок не найден")
    try:
        path = storage.resolve(event.snapshot_path)
    except SnapshotError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Снимок не найден") from exc
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Файл снимка удалён")
    # Снимки людей не должны оседать в кэше браузера и прокси
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/stores", response_model=list[StoreOut], summary="Магазины")
async def list_stores(session: SessionDep) -> list[StoreOut]:
    stores = (await session.scalars(select(Store).order_by(Store.created_at))).all()
    return [StoreOut(id=s.id, name=s.name, created_at=s.created_at) for s in stores]


@router.get("/cameras", response_model=list[CameraOut], summary="Камеры")
async def list_cameras(session: SessionDep, store_id: uuid.UUID | None = None) -> list[CameraOut]:
    query = select(Camera).order_by(Camera.store_id, Camera.camera_key)
    if store_id:
        query = query.where(Camera.store_id == store_id)
    cameras = (await session.scalars(query)).all()
    return [
        CameraOut(
            id=c.id,
            store_id=c.store_id,
            camera_key=c.camera_key,
            name=c.name,
            last_event_at=c.last_event_at,
        )
        for c in cameras
    ]
