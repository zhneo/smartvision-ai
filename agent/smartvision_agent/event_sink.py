"""Приёмник событий Core: логирует, делает снимок, ставит в очередь на отправку."""

from __future__ import annotations

import logging

from smartvision_contracts import EVENT_TYPE_INFO, BoundingBox, EventIn, EventType
from smartvision_contracts.appearance import describe_clothing
from smartvision_core.appearance import estimate_appearance
from smartvision_core.events import CustomerEvent, render_snapshot
from smartvision_core.tracking import format_customer

from smartvision_agent.outbox import Outbox

log = logging.getLogger("smartvision_agent.events")


class EventSink:
    def __init__(self, camera_key: str, camera_name: str, outbox: Outbox | None) -> None:
        self.camera_key = camera_key
        self.camera_name = camera_name
        self.outbox = outbox
        self.total = 0

    def handle(self, events: list[CustomerEvent]) -> None:
        for event in events:
            try:
                self._handle_one(event)
            except Exception:
                # Ошибка одного события не должна останавливать видеоанализ
                log.exception("Не удалось обработать событие %s", event.event_id)

    def _handle_one(self, event: CustomerEvent) -> None:
        self.total += 1
        info = EVENT_TYPE_INFO[event.type]
        details = dict(event.details)
        if event.type is EventType.CUSTOMER_DETECTED and event.frame is not None and event.bbox:
            # Цвет одежды — по исходному кадру, до рисования рамки на снимке
            details.update(estimate_appearance(event.frame, event.bbox).as_details())

        extra = ""
        if "dwell_seconds" in details:
            extra = f", был в кадре {details['dwell_seconds']:.0f} с"
        if clothing := describe_clothing(details):
            extra += f", {clothing}"
        log.info(
            "%s %s — %s%s (%s)",
            info.emoji,
            format_customer(event.customer_number),
            info.title.removeprefix("Покупатель ").lower(),
            extra,
            self.camera_name,
        )
        if self.outbox is None:
            return

        snapshot, bbox = None, event.bbox
        if event.frame is not None:
            snapshot, bbox = render_snapshot(event.frame, event.bbox, event.customer_number)

        payload = EventIn(
            event_id=event.event_id,
            type=event.type,
            occurred_at=event.occurred_at,
            camera_key=self.camera_key,
            camera_name=self.camera_name,
            session_id=event.session_id,
            customer_number=event.customer_number,
            confidence=event.confidence,
            bbox=BoundingBox(x1=bbox[0], y1=bbox[1], x2=bbox[2], y2=bbox[3]) if bbox else None,
            details=details,
        )
        self.outbox.put(str(event.event_id), payload.model_dump_json(), snapshot)
