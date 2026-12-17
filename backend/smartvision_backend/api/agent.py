"""API для SmartVision Agent (авторизация ключом магазина)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import ValidationError
from smartvision_contracts import EventIn, HeartbeatIn
from sqlalchemy import select

from smartvision_backend.api.deps import AgentDep, SessionDep, SettingsDep, StorageDep
from smartvision_backend.db import utcnow
from smartvision_backend.models import Camera
from smartvision_backend.schemas import AgentMe, IngestResult
from smartvision_backend.services.events import EventConflictError, ingest_event
from smartvision_backend.storage import SnapshotError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


@router.get("/me", response_model=AgentMe, summary="Проверить ключ Agent")
async def agent_me(agent: AgentDep) -> AgentMe:
    return AgentMe(store_id=agent.store_id, store_name=agent.store_name, key_name=agent.key_name)


@router.post(
    "/events",
    response_model=IngestResult,
    status_code=status.HTTP_201_CREATED,
    summary="Принять событие со снимком",
    responses={200: {"description": "Событие уже было принято ранее (повторная отправка)"}},
)
async def post_event(
    request: Request,
    response: Response,
    agent: AgentDep,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
    event: Annotated[str, Form(description="Событие в формате JSON (EventIn)")],
    snapshot: Annotated[UploadFile | None, File(description="Снимок JPEG")] = None,
) -> IngestResult:
    try:
        payload = EventIn.model_validate_json(event)
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(include_url=False, include_context=False),
        ) from exc

    data = None
    if snapshot is not None:
        data = await snapshot.read(settings.max_snapshot_bytes + 1)
        if len(data) > settings.max_snapshot_bytes:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Снимок слишком большой")

    telegram = getattr(request.app.state, "telegram", None)
    # События, пришедшие с большим опозданием (Agent был без связи), в Telegram не шлём
    fresh = payload.occurred_at >= utcnow() - timedelta(minutes=settings.telegram_max_delay_minutes)
    try:
        stored, created = await ingest_event(
            session, storage, agent.store_id, payload, data, notify=telegram is not None and fresh
        )
    except SnapshotError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except EventConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "event_id уже используется") from exc

    if not created:
        response.status_code = status.HTTP_200_OK
    else:
        if telegram is not None:
            telegram.wake()
        log.info(
            "Событие %s: покупатель №%03d, %s (%s)",
            payload.type.value,
            payload.customer_number,
            payload.camera_name,
            agent.store_name,
        )
    return IngestResult(event_id=stored.id, created=created)


@router.post(
    "/heartbeat",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Состояние камеры (Agent присылает каждые несколько секунд)",
)
async def heartbeat(body: HeartbeatIn, agent: AgentDep, session: SessionDep) -> Response:
    camera = await session.scalar(
        select(Camera).where(
            Camera.store_id == agent.store_id, Camera.camera_key == body.camera_key
        )
    )
    if camera is None:
        camera = Camera(store_id=agent.store_id, camera_key=body.camera_key, name=body.camera_name)
        session.add(camera)
        log.info(
            "Новая камера %s (%s) в магазине %s",
            body.camera_name,
            body.camera_key,
            agent.store_name,
        )
    camera.name = body.camera_name
    camera.last_heartbeat_at = utcnow()
    camera.status = body.status.value
    camera.source_type = body.source_type
    camera.source_label = body.source_label
    camera.frame_width = body.frame_width
    camera.frame_height = body.frame_height
    camera.fps = body.fps
    camera.live_url = body.live_url
    camera.role = body.camera_role.value
    camera.actions_enabled = body.actions_enabled
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
