"""Управление Telegram: коды подключения и подписки чатов (токен администратора).

На этапе 4 эти же функции появятся в Dashboard для владельца магазина.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select

from smartvision_backend.api.deps import SessionDep, SettingsDep, require_admin
from smartvision_backend.models import Store, TelegramSubscription
from smartvision_backend.schemas import LinkCodeOut, TelegramSubscriptionOut
from smartvision_backend.telegram.linking import create_link_code, format_code

router = APIRouter(prefix="/api/v1", tags=["telegram"], dependencies=[Depends(require_admin)])


@router.post(
    "/stores/{store_id}/telegram/link-codes",
    response_model=LinkCodeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Выдать код подключения чата Telegram к магазину",
)
async def new_link_code(
    store_id: uuid.UUID, request: Request, session: SessionDep, settings: SettingsDep
) -> LinkCodeOut:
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
async def list_subscriptions(store_id: uuid.UUID, session: SessionDep):
    if await session.get(Store, store_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")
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
async def delete_subscription(subscription_id: int, session: SessionDep) -> Response:
    result = await session.execute(
        delete(TelegramSubscription).where(TelegramSubscription.id == subscription_id)
    )
    await session.commit()
    if not result.rowcount:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Подписка не найдена")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
