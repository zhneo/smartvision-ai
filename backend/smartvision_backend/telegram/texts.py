"""Тексты уведомлений и сообщений бота.

Формат уведомлений — по примерам из ТЗ. Без зон, отделов и виртуальных областей.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from smartvision_contracts import EVENT_TYPE_INFO, EventType
from smartvision_contracts.appearance import describe_clothing

from smartvision_backend.models import Event

#: Короткие названия для кнопок /settings
NOTIFY_LABELS: dict[str, str] = {
    EventType.CUSTOMER_DETECTED.value: "Новый покупатель",
    EventType.CUSTOMER_LEFT_VIEW.value: "Покупатель пропал из кадра",
    EventType.ENTERED_STORE.value: "Вошёл в магазин",
    EventType.EXITED_STORE.value: "Вышел из магазина",
    EventType.APPROACHED_CHECKOUT.value: "Подошёл к кассе",
    EventType.TOOK_ITEM.value: "Взял товар (эксперим.)",
    EventType.PUT_IN_BASKET.value: "Положил в корзину (эксперим.)",
    EventType.RETURNED_ITEM.value: "Вернул товар (эксперим.)",
}


def format_customer(number: int) -> str:
    return f"Покупатель №{number:03d}"


def format_duration(seconds: float) -> str:
    total = max(0, round(seconds))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} ч {minutes} мин"
    if minutes:
        return f"{minutes} мин {sec} с"
    return f"{sec} с"


def format_time(moment: datetime, tz: ZoneInfo, now: datetime) -> str:
    """14:32:15, а для событий не сегодняшнего дня — с датой."""
    local = moment.astimezone(tz)
    if local.date() == now.astimezone(tz).date():
        return local.strftime("%H:%M:%S")
    return local.strftime("%d.%m.%Y %H:%M:%S")


def format_notification(
    event: Event,
    tz: ZoneInfo,
    now: datetime,
    store_name: str | None = None,
    skipped: int = 0,
) -> str:
    """Текст уведомления. store_name указывается, если чат подключён к нескольким магазинам."""
    number = event.customer.number
    try:
        event_type = EventType(event.type)
        info = EVENT_TYPE_INFO[event_type]
        emoji, title = info.emoji, info.title
    except ValueError:
        event_type, emoji, title = None, "•", event.type

    lines = [f"{emoji} SMARTVISION AI", ""]
    if event_type is EventType.CUSTOMER_DETECTED:
        lines += ["Новый покупатель!", "", f"👤 {format_customer(number)}"]
    elif title.startswith("Покупатель "):
        # «Покупатель пропал из кадра» → «Покупатель №001 пропал из кадра.»
        lines.append(f"{format_customer(number)} {title.removeprefix('Покупатель ')}.")
        if event_type is EventType.TOOK_ITEM:
            lines += ["", "⏳ Ожидаем покупателя на кассе."]
    else:
        lines.append(f"👤 {format_customer(number)}: {title}.")

    details = event.details or {}
    if clothing := describe_clothing(details):
        lines += ["", f"Описание (примерно): {clothing}."]
    if isinstance(details.get("dwell_seconds"), int | float):
        lines += ["", f"⏱ Был в кадре: {format_duration(details['dwell_seconds'])}"]
    if event_type is not None and EVENT_TYPE_INFO[event_type].experimental:
        lines += ["", "🧪 Экспериментальное определение, возможна ошибка."]

    lines += ["", f"📷 {event.camera.name}"]
    if store_name:
        lines.append(f"🏪 {store_name}")
    lines.append(f"🕒 Время: {format_time(event.occurred_at, tz, now)}")
    if skipped:
        lines += ["", f"(пропущено уведомлений из-за большого потока событий: {skipped})"]
    return "\n".join(lines)


HELP = (
    "Команды:\n"
    "/status — состояние магазина\n"
    "/settings — какие уведомления присылать\n"
    "/stop — отключить уведомления в этом чате\n"
    "/help — справка"
)

WELCOME = (
    "👋 Это бот SmartVision AI — уведомления о покупателях в магазине.\n\n"
    "Чтобы подключить магазин, отправьте код подключения, например ABCD-2345. "
    "Код выдаёт администратор SmartVision.\n"
    "В группе: /link ABCD-2345\n\n" + HELP
)

NOT_LINKED = "Этот чат не подключён ни к одному магазину. Отправьте код подключения."

NOT_IMPLEMENTED_NOTE = (
    "Вход, выход и подход к кассе определяются, только если в Agent настроена камера "
    "у входа или над кассой. Действия с товаром — экспериментальная функция: она "
    "включается в Agent и может ошибаться."
)
