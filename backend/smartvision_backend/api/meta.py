"""Служебные эндпоинты без авторизации."""

from __future__ import annotations

from fastapi import APIRouter
from smartvision_contracts import EVENT_TYPE_INFO

from smartvision_backend import __version__
from smartvision_backend.schemas import EventTypeOut

router = APIRouter(prefix="/api/v1", tags=["meta"])


@router.get("/health", summary="Проверка, что сервер работает")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/event-types", response_model=list[EventTypeOut], summary="Типы событий")
async def event_types() -> list[EventTypeOut]:
    """Все типы событий. implemented=false — система пока не умеет их определять."""
    return [
        EventTypeOut(
            type=t.value,
            title=i.title,
            emoji=i.emoji,
            implemented=i.implemented,
            experimental=i.experimental,
        )
        for t, i in EVENT_TYPE_INFO.items()
    ]
