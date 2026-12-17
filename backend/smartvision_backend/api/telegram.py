"""Управление Telegram: коды подключения и подписки чатов.

Список чатов видят пользователи магазина, выдавать коды и отключать чаты —
владелец магазина и администратор.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import delete, select

from smartvision_backend.api.deps import (
    PrincipalDep,
    SessionDep,
    SettingsDep,
    ensure_can_manage,
    ensure_can_view,
)
from smartvision_backend.models import TelegramSubscription
from smartvision_backend.schemas import LinkCodeOut, TelegramSubscriptionOut
from smartvision_backend.telegram.linking import create_link_code, format_code

router = APIRouter(prefix="/api/v1", tags=["telegram"])


@router.post(
    "/stores/{store_id}/telegram/link-codes",
    response_model=LinkCodeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Выдать код подключения чата Telegram к магазину",
)
async def new_link_code(
    store_id: uuid.UUID,
    request: Request,
    principal: PrincipalDep,
    session: SessionDep,
    settings: SettingsDep,
) -> LinkCodeOut:
    ensure_can_manage(principal, store_id)
    try:
        code, expires_at = await create_link_code(
            session, store_id, settings.telegram_link_code_hours
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден") from exc
    telegram = getattr(request.app.state, "telegram", None)
    return LinkCodeOut(
        code=format_code(code),
        expires_at=expires_at,
        deep_link=telegram.deep_link(code) if telegram else None,
    )


@router.get(
    "/stores/{store_id}/telegram/subscriptions",
    response_model=list[TelegramSubscriptionOut],
    summary="Чаты, получающие уведомления магазина",
)
async def list_subscriptions(store_id: uuid.UUID, principal: PrincipalDep, session: SessionDep):
    ensure_can_view(principal, store_id)
    subs = await session.scalars(
        select(TelegramSubscription)
        .where(TelegramSubscription.store_id == store_id)
        .order_by(TelegramSubscription.created_at)
    )
    return [TelegramSubscriptionOut.model_validate(s, from_attributes=True) for s in subs]


@router.delete(
    "/telegram/subscriptions/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Отключить чат от уведомлений",
)
async def delete_subscription(
    subscription_id: int, principal: PrincipalDep, session: SessionDep
) -> Response:
    sub = await session.get(TelegramSubscription, subscription_id)
    if sub is None or not principal.can_view(sub.store_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Подписка не найдена")
    ensure_can_manage(principal, sub.store_id)
    await session.execute(
        delete(TelegramSubscription).where(TelegramSubscription.id == subscription_id)
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
