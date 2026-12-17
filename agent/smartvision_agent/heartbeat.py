"""Состояние камеры для Backend: статус видео, разрешение, скорость, адрес просмотра.

Отдельный поток раз в SV_HEARTBEAT_SECONDS. Ошибки сети не мешают анализу:
следующий сигнал просто уйдёт позже. Сигналы не копятся — важно только
текущее состояние.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import httpx
from pydantic import ValidationError
from smartvision_contracts import HeartbeatIn

log = logging.getLogger(__name__)


class HeartbeatSender:
    def __init__(
        self,
        backend_url: str,
        agent_key: str,
        interval_s: float,
        snapshot: Callable[[], dict],
        client: httpx.Client | None = None,
    ) -> None:
        self.interval_s = interval_s
        self.snapshot = snapshot
        self._client = client or httpx.Client(
            base_url=backend_url.rstrip("/"),
            headers={"Authorization": f"Bearer {agent_key}"},
            timeout=5.0,
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._failing = False
        self.sent = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._client.close()

    def send_once(self) -> bool:
        try:
            body = HeartbeatIn.model_validate(self.snapshot())
        except ValidationError as exc:
            log.error("Некорректное состояние камеры: %s", exc.errors(include_url=False))
            return False
        try:
            response = self._client.post(
                "/api/v1/agent/heartbeat",
                content=body.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as exc:
            self._report_failure(f"Backend недоступен ({type(exc).__name__})")
            return False
        if response.status_code == 404:
            self._report_failure("Backend старой версии не принимает состояние камеры")
            return False
        if not response.is_success:
            self._report_failure(f"Backend ответил {response.status_code} на состояние камеры")
            return False
        if self._failing:
            log.info("Состояние камеры снова передаётся на Backend")
        self._failing = False
        self.sent += 1
        return True

    def _report_failure(self, message: str) -> None:
        # Одна запись при начале проблемы, а не каждые 5 секунд
        if not self._failing:
            log.warning(message)
        self._failing = True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.send_once()
            except Exception:
                log.exception("Ошибка отправки состояния камеры")
            self._stop.wait(self.interval_s)
