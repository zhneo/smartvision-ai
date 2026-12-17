"""Общие зависимости API: сессия БД, авторизация Agent и администратора."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from smartvision_backend.db import utcnow
from smartvision_backend.models import AgentCredential, Store
from smartvision_backend.security import hash_key, tokens_equal
from smartvision_backend.settings import BackendSettings
from smartvision_backend.storage import SnapshotStorage

_agent_scheme = HTTPBearer(
    scheme_name="AgentKey", auto_error=False, description="Ключ SmartVision Agent (sva_...)"
)
_admin_scheme = HTTPBearer(
    scheme_name="AdminToken",
    auto_error=False,
    description="Токен администратора из SVB_ADMIN_TOKEN",
)


def get_settings(request: Request) -> BackendSettings:
    return request.app.state.settings


def get_storage(request: Request) -> SnapshotStorage:
    return request.app.state.storage


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[BackendSettings, Depends(get_settings)]
StorageDep = Annotated[SnapshotStorage, Depends(get_storage)]


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


@dataclass(frozen=True, slots=True)
class AgentContext:
    store_id: uuid.UUID
    store_name: str
    credential_id: int
    key_name: str


async def require_agent(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_agent_scheme)],
) -> AgentContext:
    """Магазин определяется только по ключу — Agent не может писать в чужой магазин."""
    if credentials is None:
        raise _unauthorized("Нужен ключ Agent")
    row = (
        await session.execute(
            select(AgentCredential, Store.name)
            .join(Store, Store.id == AgentCredential.store_id)
            .where(
                AgentCredential.key_hash == hash_key(credentials.credentials),
                AgentCredential.revoked_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise _unauthorized("Неверный или отозванный ключ Agent")
    credential, store_name = row
    credential.last_used_at = utcnow()
    await session.commit()
    return AgentContext(credential.store_id, store_name, credential.id, credential.name)


async def require_admin(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_admin_scheme)],
) -> None:
    """Временная авторизация администратора. На этапе 4 заменится пользователями и JWT."""
    expected = settings.admin_token.get_secret_value() if settings.admin_token else None
    if not expected:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "SVB_ADMIN_TOKEN не задан. Выполните: python -m smartvision_backend bootstrap-local"
            ),
        )
    if credentials is None or not tokens_equal(credentials.credentials, expected):
        raise _unauthorized("Нужен токен администратора")


AgentDep = Annotated[AgentContext, Depends(require_agent)]
