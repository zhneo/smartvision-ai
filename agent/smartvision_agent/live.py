"""Локальный просмотр видео с рамками для страницы Live Monitoring.

Agent сам раздаёт кадры (MJPEG) по адресу http://127.0.0.1:8765. Dashboard
показывает их напрямую из браузера: видео не проходит через Backend и не
уходит в облако.

Доступ — по случайному токену, который меняется при каждом запуске Agent и
сообщается Backend вместе с состоянием камеры. Backend выдаёт адрес только
пользователям этого магазина.

GET  /stream.mjpg?token=…   видео с рамками
GET  /frame.jpg?token=…     один кадр
GET  /state.json?token=…    покупатели в кадре, скорость, состояние
POST /control?token=…&action=restart|pause|resume
"""

from __future__ import annotations

import json
import logging
import queue
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np

log = logging.getLogger(__name__)

BOUNDARY = "svframe"
MAX_STREAMS = 4
STREAM_MAX_WIDTH = 960
JPEG_QUALITY = 70
ACTIONS = {"restart", "pause", "resume"}


class LiveServer:
    def __init__(
        self,
        host: str,
        port: int,
        public_url: str | None = None,
        origins: list[str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.token = secrets.token_urlsafe(18)
        self.origins = set(origins or [])
        self._public = (public_url or f"http://127.0.0.1:{port}").rstrip("/")
        self.commands: queue.Queue[str] = queue.Queue()

        self._cond = threading.Condition()
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._jpeg: tuple[int, bytes] | None = None
        self._state: dict[str, Any] = {}
        self._streams = 0
        self._stopping = threading.Event()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """Адрес с токеном — сообщается Backend, а через него Dashboard."""
        return f"{self._public}/?token={self.token}"

    # --- управление

    def start(self) -> bool:
        handler = _make_handler(self)
        try:
            self._server = ThreadingHTTPServer((self.host, self.port), handler)
        except OSError as exc:
            log.warning(
                "Локальный просмотр не запущен: порт %s:%d занят (%s). "
                "Измените SV_LIVE_PORT или закройте второй Agent.",
                self.host,
                self.port,
                exc,
            )
            return False
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="live-server", daemon=True
        )
        self._thread.start()
        log.info("Локальный просмотр: http://%s:%d (для Dashboard)", self.host, self.port)
        return True

    def stop(self) -> None:
        self._stopping.set()
        with self._cond:
            self._cond.notify_all()
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    # --- данные от основного цикла

    def publish(self, frame: np.ndarray | None, state: dict[str, Any]) -> None:
        """Новый кадр с рамками (или только состояние, если кадра нет)."""
        with self._cond:
            self._state = state
            if frame is not None:
                self._frame = frame
                self._seq += 1
            self._cond.notify_all()

    def state(self) -> dict[str, Any]:
        with self._cond:
            return dict(self._state)

    def jpeg(self, after_seq: int, timeout: float) -> tuple[int, bytes] | None:
        """Ждёт кадр новее after_seq. Кодирует в JPEG один раз для всех зрителей."""
        with self._cond:
            if not self._cond.wait_for(
                lambda: self._seq > after_seq or self._stopping.is_set(), timeout
            ):
                return None
            if self._stopping.is_set() or self._frame is None:
                return None
            if self._jpeg is not None and self._jpeg[0] == self._seq:
                return self._jpeg
            frame, seq = self._frame, self._seq
        data = _encode(frame)
        with self._cond:
            self._jpeg = (seq, data)
        return seq, data

    def check_token(self, token: str | None) -> bool:
        return bool(token) and secrets.compare_digest(token.encode(), self.token.encode())

    def acquire_stream(self) -> bool:
        with self._cond:
            if self._streams >= MAX_STREAMS:
                return False
            self._streams += 1
            return True

    def release_stream(self) -> None:
        with self._cond:
            self._streams -= 1

    @property
    def stopping(self) -> bool:
        return self._stopping.is_set()


def _encode(frame: np.ndarray) -> bytes:
    height, width = frame.shape[:2]
    if width > STREAM_MAX_WIDTH:
        scale = STREAM_MAX_WIDTH / width
        frame = cv2.resize(
            frame, (STREAM_MAX_WIDTH, round(height * scale)), interpolation=cv2.INTER_AREA
        )
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else b""


def _make_handler(live: LiveServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "SmartVisionAgent"
        sys_version = ""

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            # Адреса содержат токен — в лог не пишем
            return

        # --- общее

        def _query(self) -> tuple[str, dict[str, list[str]]]:
            parts = urlsplit(self.path)
            return parts.path, parse_qs(parts.query)

        def _cors(self) -> None:
            origin = (self.headers.get("Origin") or "").rstrip("/")
            if origin in live.origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def _authorized(self, params: dict[str, list[str]]) -> bool:
            if live.check_token((params.get("token") or [None])[0]):
                return True
            self._reply(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain")
            return False

        def _reply(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        # --- методы

        def do_OPTIONS(self) -> None:  # noqa: N802 — имя задаёт http.server
            self.send_response(HTTPStatus.NO_CONTENT)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Max-Age", "600")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            path, params = self._query()
            if not self._authorized(params):
                return
            if path == "/state.json":
                body = json.dumps(live.state(), ensure_ascii=False).encode("utf-8")
                self._reply(HTTPStatus.OK, body, "application/json; charset=utf-8")
            elif path == "/frame.jpg":
                frame = live.jpeg(0, timeout=2.0)
                if frame is None:
                    self._reply(HTTPStatus.SERVICE_UNAVAILABLE, b"no frame", "text/plain")
                else:
                    self._reply(HTTPStatus.OK, frame[1], "image/jpeg")
            elif path == "/stream.mjpg":
                self._stream()
            else:
                self._reply(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            path, params = self._query()
            if not self._authorized(params):
                return
            action = (params.get("action") or [""])[0]
            if path != "/control" or action not in ACTIONS:
                self._reply(HTTPStatus.BAD_REQUEST, b"bad request", "text/plain")
                return
            live.commands.put(action)
            self._reply(HTTPStatus.ACCEPTED, b'{"ok":true}', "application/json")

        def _stream(self) -> None:
            if not live.acquire_stream():
                self._reply(HTTPStatus.SERVICE_UNAVAILABLE, b"too many viewers", "text/plain")
                return
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
                self.send_header("Cache-Control", "no-store")
                self._cors()
                self.end_headers()
                seq = 0
                last_sent = 0.0
                while not live.stopping:
                    frame = live.jpeg(seq, timeout=1.0)
                    if frame is None:
                        # Нет новых кадров (пауза, видео закончилось): повторяем
                        # последний раз в 2 с, чтобы браузер не считал поток оборванным
                        if time.monotonic() - last_sent < 2.0:
                            continue
                        frame = live.jpeg(0, timeout=0)
                        if frame is None:
                            continue
                    seq, data = frame
                    self.wfile.write(
                        f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                        f"Content-Length: {len(data)}\r\n\r\n".encode()
                    )
                    self.wfile.write(data)
                    self.wfile.write(b"\r\n")
                    last_sent = time.monotonic()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # зритель закрыл страницу
            finally:
                live.release_stream()

    return Handler
