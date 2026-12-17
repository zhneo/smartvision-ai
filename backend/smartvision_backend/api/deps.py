"""Общие зависимости API: сессия БД, авторизация Agent, пользователей и администратора."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from smartvision_backend.auth import SESSION_COOKIE, Principal, read_session
from smartvision_backend.db import utcnow
from smartvision_backend.models import AgentCredential, Store, User
from smartvision_backend.security import hash_key, tokens_equal
from smartvision_backend.settings import BackendSettings
from smartvision_backend.storage import SnapshotStorage

_agent_scheme = HTTPBearer(
    scheme_name="AgentKey", auto_error=False, description="Ключ SmartVision Agent (sva_...)"
)
_admin_scheme = HTTPBearer(
    scheme_name="AdminToken",
    auto_error=False,
    description="Токен администратора из SVB_ADMIN_TOKEN (для скриптов). "
    "В браузере вход выполняется через POST /api/v1/auth/login.",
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


def _admin_token_matches(
    settings: BackendSettings, credentials: HTTPAuthorizationCredentials | None
) -> bool:
    expected = settings.admin_token.get_secret_value() if settings.admin_token else None
    return bool(
        expected and credentials is not None and tokens_equal(credentials.credentials, expected)
    )


async def user_principal(session: AsyncSession, user: User) -> Principal:
    return Principal(
        user_id=user.id,
        email=user.email,
        name=user.name,
        is_admin=user.is_admin,
        store_roles={link.store_id: link.role for link in user.stores},
    )


async def get_principal(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_admin_scheme)],
) -> Principal:
    """Пользователь по cookie сессии или администратор по токену SVB_ADMIN_TOKEN."""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        parsed = read_session(request.app.state.jwt_secret, token)
        if parsed is not None:
            user_id, version = parsed
            user = await session.get(User, user_id)
            if user is not None and user.is_active and user.token_version == version:
                return await user_principal(session, user)
    if _admin_token_matches(settings, credentials):
        return Principal(user_id=None, email="admin-token", name="Администратор", is_admin=True)
    raise _unauthorized("Нужно войти в систему")


PrincipalDep = Annotated[Principal, Depends(get_principal)]


async def require_admin(principal: PrincipalDep) -> Principal:
    if not principal.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Нужны права администратора")
    return principal


def ensure_can_view(principal: Principal, store_id: uuid.UUID) -> None:
    """Чужой магазин выглядит как несуществующий: 404, а не 403."""
    if not principal.can_view(store_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")


def ensure_can_manage(principal: Principal, store_id: uuid.UUID) -> None:
    ensure_can_view(principal, store_id)
    if not principal.can_manage(store_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Действие доступно владельцу магазина")


AgentDep = Annotated[AgentContext, Depends(require_agent)]
