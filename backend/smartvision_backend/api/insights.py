"""Данные для Dashboard: статистика за день и покупатели текущей сессии."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from smartvision_contracts import CameraRole, EventType
from smartvision_contracts.appearance import describe_clothing
from sqlalchemy import func, select

from smartvision_backend.api.deps import PrincipalDep, SessionDep, SettingsDep, ensure_can_view
from smartvision_backend.auth import Principal
from smartvision_backend.db import utcnow
from smartvision_backend.models import Camera, Customer, Event

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


class HourPoint(BaseModel):
    hour: int
    visitors: int


class DayPoint(BaseModel):
    date: date
    visitors: int


class SummaryOut(BaseModel):
    day: date
    #: Покупатели, появившиеся в кадре за день (временные номера, возможны повторы)
    visitors: int
    left_view: int
    events: int
    #: Среднее время в кадре по событиям «пропал из кадра», секунды
    avg_dwell_seconds: float | None
    cameras_total: int
    cameras_online: int
    #: Метрики этапа 5 — пока не определяются, поэтому None
    #: None — у магазина нет камеры, которая умеет это определять
    actions: int | None = None
    checkout_approaches: int | None = None
    entered: int | None = None
    exits: int | None = None
    hourly: list[HourPoint]
    last_7_days: list[DayPoint]


class CustomerOut(BaseModel):
    id: int
    number: int
    label: str
    camera_id: int
    camera_name: str
    session_id: uuid.UUID
    first_seen_at: datetime
    last_seen_at: datetime
    #: Сколько секунд покупатель был в кадре (по событиям)
    dwell_seconds: float
    #: Ещё в кадре: нет события «пропал из кадра»
    in_view: bool
    #: Было событие «пропал из кадра»; если нет ни того, ни другого — камера не на связи
    left_view: bool = False
    appearance: str | None
    events_count: int
    snapshot_url: str | None
    #: Рамка покупателя на снимке — чтобы обрезать миниатюру по нему
    snapshot_bbox: dict[str, float] | None = None


def _scope(principal: Principal, store_id: uuid.UUID | None, column) -> list:
    conditions = []
    if (allowed := principal.store_filter()) is not None:
        conditions.append(column.in_(allowed))
    if store_id:
        ensure_can_view(principal, store_id)
        conditions.append(column == store_id)
    return conditions


@router.get("/stats/summary", response_model=SummaryOut, summary="Статистика за день")
async def summary(
    principal: PrincipalDep,
    session: SessionDep,
    settings: SettingsDep,
    store_id: uuid.UUID | None = None,
    day: Annotated[date | None, Query(description="День по местному времени")] = None,
) -> SummaryOut:
    tz = settings.tz
    day = day or utcnow().astimezone(tz).date()
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)

    store_cond = _scope(principal, store_id, Customer.store_id)
    week_start = start - timedelta(days=6)
    first_seen = (
        await session.scalars(
            select(Customer.first_seen_at).where(
                *store_cond, Customer.first_seen_at >= week_start, Customer.first_seen_at < end
            )
        )
    ).all()
    local = [moment.astimezone(tz) for moment in first_seen]
    hours = Counter(m.hour for m in local if m.date() == day)
    days = Counter(m.date() for m in local)

    event_cond = _scope(principal, store_id, Event.store_id)
    day_events = (
        await session.execute(
            select(Event.type, Event.details).where(
                *event_cond, Event.occurred_at >= start, Event.occurred_at < end
            )
        )
    ).all()
    dwell = [
        float(details["dwell_seconds"])
        for type_, details in day_events
        if type_ == EventType.CUSTOMER_LEFT_VIEW.value
        and isinstance((details or {}).get("dwell_seconds"), int | float)
    ]

    camera_cond = _scope(principal, store_id, Camera.store_id)
    cameras_total = await session.scalar(select(func.count(Camera.id)).where(*camera_cond))
    roles = set((await session.scalars(select(Camera.role).where(*camera_cond).distinct())).all())
    actions_on = bool(
        await session.scalar(
            select(func.count(Camera.id)).where(*camera_cond, Camera.actions_enabled.is_(True))
        )
    )
    counts = Counter(t for t, _ in day_events)

    def count_if(available: bool, *types: EventType) -> int | None:
        return sum(counts.get(t.value, 0) for t in types) if available else None

    cameras_online = await session.scalar(
        select(func.count(Camera.id)).where(
            *camera_cond,
            Camera.last_heartbeat_at
            >= utcnow() - timedelta(seconds=settings.camera_online_seconds),
        )
    )
    return SummaryOut(
        day=day,
        visitors=sum(hours.values()),
        left_view=sum(1 for t, _ in day_events if t == EventType.CUSTOMER_LEFT_VIEW.value),
        events=len(day_events),
        avg_dwell_seconds=round(sum(dwell) / len(dwell), 1) if dwell else None,
        cameras_total=cameras_total or 0,
        cameras_online=cameras_online or 0,
        actions=count_if(
            actions_on or bool(counts.get(EventType.TOOK_ITEM.value)),
            EventType.TOOK_ITEM,
            EventType.RETURNED_ITEM,
            EventType.PUT_IN_BASKET,
            EventType.UNCERTAIN_ACTION,
        ),
        checkout_approaches=count_if(
            CameraRole.CHECKOUT.value in roles, EventType.APPROACHED_CHECKOUT
        ),
        entered=count_if(CameraRole.ENTRANCE.value in roles, EventType.ENTERED_STORE),
        exits=count_if(CameraRole.ENTRANCE.value in roles, EventType.EXITED_STORE),
        hourly=[HourPoint(hour=h, visitors=hours.get(h, 0)) for h in range(24)],
        last_7_days=[
            DayPoint(date=d, visitors=days.get(d, 0))
            for d in (day - timedelta(days=i) for i in range(6, -1, -1))
        ],
    )


@router.get(
    "/customers",
    response_model=list[CustomerOut],
    summary="Временные покупатели текущей сессии каждой камеры",
)
async def list_customers(
    principal: PrincipalDep,
    session: SessionDep,
    settings: SettingsDep,
    store_id: uuid.UUID | None = None,
    camera_id: int | None = None,
) -> list[CustomerOut]:
    """Текущая сессия камеры — та, в которой покупатель был виден позже всего.

    Номера покупателей уникальны только внутри сессии: после перезапуска Agent
    или видео нумерация начинается заново.
    """
    conditions = _scope(principal, store_id, Customer.store_id)
    if camera_id:
        conditions.append(Customer.camera_id == camera_id)

    latest = (
        select(Customer.camera_id, func.max(Customer.last_seen_at).label("last"))
        .where(*conditions)
        .group_by(Customer.camera_id)
        .subquery()
    )
    current_sessions = (
        await session.execute(
            select(Customer.camera_id, Customer.session_id).join(
                latest,
                (Customer.camera_id == latest.c.camera_id)
                & (Customer.last_seen_at == latest.c.last),
            )
        )
    ).all()
    if not current_sessions:
        return []

    pairs = {(row.camera_id, row.session_id) for row in current_sessions}
    customers = (
        await session.scalars(
            select(Customer)
            .where(
                *conditions,
                Customer.camera_id.in_({c for c, _ in pairs}),
                Customer.session_id.in_({s for _, s in pairs}),
            )
            .order_by(Customer.camera_id, Customer.number.desc())
            .limit(500)
        )
    ).all()
    customers = [c for c in customers if (c.camera_id, c.session_id) in pairs]
    if not customers:
        return []

    events = (
        await session.scalars(
            select(Event)
            .where(Event.customer_id.in_([c.id for c in customers]))
            .order_by(Event.occurred_at)
        )
    ).all()
    by_customer: dict[int, list[Event]] = {}
    for event in events:
        by_customer.setdefault(event.customer_id, []).append(event)

    cameras = {
        c.id: c
        for c in await session.scalars(
            select(Camera).where(Camera.id.in_({c.camera_id for c in customers}))
        )
    }
    now = utcnow()
    fresh_after = now - timedelta(seconds=settings.camera_online_seconds)

    result = []
    for customer in customers:
        own = by_customer.get(customer.id, [])
        camera = cameras.get(customer.camera_id)
        camera_online = bool(
            camera and camera.last_heartbeat_at and camera.last_heartbeat_at >= fresh_after
        )
        detected = next((e for e in own if e.type == EventType.CUSTOMER_DETECTED.value), None)
        left = next((e for e in own if e.type == EventType.CUSTOMER_LEFT_VIEW.value), None)
        dwell = (left.details or {}).get("dwell_seconds") if left else None
        if not isinstance(dwell, int | float):
            # Ещё в кадре и камера на связи — считаем до текущего момента
            until = now if left is None and camera_online else customer.last_seen_at
            dwell = max(0.0, (until - customer.first_seen_at).total_seconds())
        photo = detected or next((e for e in own if e.snapshot_path), None)
        result.append(
            CustomerOut(
                id=customer.id,
                number=customer.number,
                label=f"Покупатель №{customer.number:03d}",
                camera_id=customer.camera_id,
                camera_name=camera.name if camera else "",
                session_id=customer.session_id,
                first_seen_at=customer.first_seen_at,
                last_seen_at=customer.last_seen_at,
                dwell_seconds=round(float(dwell), 1),
                in_view=left is None and camera_online,
                left_view=left is not None,
                appearance=describe_clothing(detected.details or {}) if detected else None,
                events_count=len(own),
                snapshot_url=(
                    f"/api/v1/events/{photo.id}/snapshot" if photo and photo.snapshot_path else None
                ),
                snapshot_bbox=photo.bbox if photo else None,
            )
        )
    return result


class SystemOut(BaseModel):
    version: str
    retention_days: int
    timezone: str
    telegram_enabled: bool
    #: @username бота, если он запущен
    telegram_bot: str | None


@router.get("/system", response_model=SystemOut, summary="Настройки системы для Dashboard")
async def system(principal: PrincipalDep, settings: SettingsDep, request: Request) -> SystemOut:
    from smartvision_backend import __version__

    telegram = getattr(request.app.state, "telegram", None)
    return SystemOut(
        version=__version__,
        retention_days=settings.retention_days,
        timezone=settings.timezone,
        telegram_enabled=telegram is not None,
        telegram_bot=getattr(telegram, "username", None),
    )
