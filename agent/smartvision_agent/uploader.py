"""Отправка событий из локальной очереди на Backend в фоновом потоке."""

from __future__ import annotations

import logging
import threading
import time

import httpx

from smartvision_agent.outbox import Outbox, OutboxItem

log = logging.getLogger(__name__)

MAX_RETRY_DELAY_S = 300.0
#: При неверном ключе нет смысла долбить сервер
AUTH_PAUSE_S = 60.0


class EventUploader:
    def __init__(
        self,
        outbox: Outbox,
        backend_url: str,
        agent_key: str,
        timeout_s: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.outbox = outbox
        self._client = client or httpx.Client(
            base_url=backend_url.rstrip("/"),
            headers={"Authorization": f"Bearer {agent_key}"},
            timeout=timeout_s,
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._paused_until = 0.0
        self._online: bool | None = None
        self.sent = 0

    # ------------------------------------------------------------------ управление

    def check_connection(self) -> str | None:
        """Проверяет ключ на сервере. Возвращает название магазина или None."""
        try:
            response = self._client.get("/api/v1/agent/me")
        except httpx.HTTPError as exc:
            log.warning("Backend недоступен (%s). События будут копиться в очереди.", _short(exc))
            return None
        if response.status_code == 401:
            log.error("Backend отклонил ключ Agent (SV_AGENT_KEY). События не отправляются.")
            return None
        if response.is_success:
            return response.json().get("store_name")
        log.warning("Backend ответил %s на проверку ключа", response.status_code)
        return None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="event-uploader", daemon=True)
        self._thread.start()

    def stop(self, flush_timeout_s: float = 3.0) -> None:
        """Останавливает поток, дав ему немного времени отправить последние события."""
        deadline = time.monotonic() + flush_timeout_s
        while time.monotonic() < deadline and self.outbox.due(1) and self._online:
            time.sleep(0.1)
        self._stop.set()
        self.outbox.new_item.set()
        if self._thread:
            self._thread.join(timeout=self._client.timeout.read or 10)
        self._client.close()

    # ------------------------------------------------------------------ поток

    def _run(self) -> None:
        while not self._stop.is_set():
            if time.time() < self._paused_until:
                self._stop.wait(min(5.0, self._paused_until - time.time()))
                continue
            items = self.outbox.due(20)
            if not items:
                self.outbox.new_item.wait(timeout=2.0)
                self.outbox.new_item.clear()
                continue
            for item in items:
                if self._stop.is_set() or not self.send(item):
                    break

    def send(self, item: OutboxItem) -> bool:
        """Отправляет одно событие. False — дальше отправлять сейчас не стоит."""
        files = (
            {"snapshot": ("snapshot.jpg", item.snapshot, "image/jpeg")} if item.snapshot else None
        )
        try:
            response = self._client.post(
                "/api/v1/agent/events", data={"event": item.payload}, files=files
            )
        except httpx.HTTPError as exc:
            self._set_online(False, _short(exc))
            self.outbox.retry_later(item.event_id, _backoff(item.attempts), _short(exc))
            return False

        status = response.status_code
        if status in (200, 201):
            self._set_online(True)
            self.outbox.remove(item.event_id)
            self.sent += 1
            return True
        if status in (401, 403):
            log.error("Backend отклонил ключ Agent (%s). Пауза %.0f с.", status, AUTH_PAUSE_S)
            self._paused_until = time.time() + AUTH_PAUSE_S
            return False
        if status in (409, 413, 422):
            # Повторять бессмысленно: событие никогда не будет принято
            log.error("Событие %s отклонено (%s): %s", item.event_id, status, response.text[:300])
            self.outbox.remove(item.event_id)
            return True
        # 5xx, 429 и прочее — временная проблема сервера
        self._set_online(False, f"HTTP {status}")
        self.outbox.retry_later(item.event_id, _backoff(item.attempts), f"HTTP {status}")
        return False

    def _set_online(self, online: bool, reason: str = "") -> None:
        if online == self._online:
            return
        self._online = online
        if online:
            log.info("Связь с Backend есть, события отправляются")
        else:
            log.warning("Нет связи с Backend (%s). События сохраняются в очереди.", reason)


def _backoff(attempts: int) -> float:
    return min(MAX_RETRY_DELAY_S, 2.0 ** min(attempts + 1, 10))


def _short(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:200]
