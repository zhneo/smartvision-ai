"""Вход в Dashboard: логин, выход, текущий пользователь, смена пароля."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from smartvision_backend.api.deps import PrincipalDep, SessionDep, SettingsDep, user_principal
from smartvision_backend.auth import (
    MIN_PASSWORD_LENGTH,
    SESSION_COOKIE,
    Principal,
    hash_password,
    issue_session,
    verify_password,
)
from smartvision_backend.db import utcnow
from smartvision_backend.models import Store, User
from smartvision_backend.schemas import MeOut, StoreAccessOut
from smartvision_backend.settings import BackendSettings

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

#: Защита от подбора пароля: 10 неудачных попыток за 15 минут на адрес и e-mail
MAX_FAILED_LOGINS = 10
FAILED_WINDOW_S = 15 * 60
_failed: dict[str, deque[float]] = defaultdict(deque)
#: Проверка пароля для несуществующего пользователя занимает столько же времени
_DUMMY_HASH = hash_password("timing-equalizer")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


def _recent_failures(key: str) -> deque[float]:
    attempts = _failed[key]
    cutoff = time.monotonic() - FAILED_WINDOW_S
    while attempts and attempts[0] < cutoff:
        attempts.popleft()
    return attempts


def _set_cookie(
    response: Response, request: Request, settings: BackendSettings, user: User
) -> None:
    token, _ = issue_session(
        request.app.state.jwt_secret, user.id, user.token_version, settings.session_hours
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,  # недоступен JavaScript — не украсть через XSS
        samesite="strict",  # не отправляется с чужих сайтов — защита от CSRF
        secure=settings.cookie_secure,
        path="/",
    )


async def _me(session, principal: Principal) -> MeOut:
    if principal.is_admin:
        stores = (await session.scalars(select(Store).order_by(Store.created_at))).all()
        access = [StoreAccessOut(id=s.id, name=s.name, role="admin") for s in stores]
    else:
        stores = (
            await session.scalars(select(Store).where(Store.id.in_(list(principal.store_roles))))
        ).all()
        access = [
            StoreAccessOut(id=s.id, name=s.name, role=principal.store_roles[s.id])
            for s in sorted(stores, key=lambda s: s.created_at)
        ]
    return MeOut(
        id=principal.user_id,
        email=principal.email,
        name=principal.name,
        is_admin=principal.is_admin,
        stores=access,
    )


@router.post("/login", response_model=MeOut, summary="Войти (ставит cookie сессии)")
async def login(
    body: LoginIn, request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> MeOut:
    email = body.email.strip().lower()
    key = f"{request.client.host if request.client else '-'}|{email}"
    if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Слишком много попыток. Попробуйте через 15 минут."
        )
    user = await session.scalar(select(User).where(func.lower(User.email) == email))
    valid = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid or not user.is_active:
        _recent_failures(key).append(time.monotonic())
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный e-mail или пароль")

    _failed.pop(key, None)
    user.last_login_at = utcnow()
    await session.commit()
    _set_cookie(response, request, settings, user)
    return await _me(session, await user_principal(session, user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Выйти")
async def logout(settings: SettingsDep) -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        SESSION_COOKIE, path="/", httponly=True, samesite="strict", secure=settings.cookie_secure
    )
    return response


@router.get("/me", response_model=MeOut, summary="Текущий пользователь и его магазины")
async def me(principal: PrincipalDep, session: SessionDep) -> MeOut:
    return await _me(session, principal)


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Сменить пароль (завершает остальные сессии)",
)
async def change_password(
    body: PasswordIn,
    request: Request,
    principal: PrincipalDep,
    session: SessionDep,
    settings: SettingsDep,
) -> Response:
    if principal.user_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Пароль меняется только у пользователя")
    user = await session.get(User, principal.user_id)
    if user is None or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Текущий пароль указан неверно")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _set_cookie(response, request, settings, user)
    return response
