"""Защита учётных данных RTSP: пароль не должен попадать в логи и на экран."""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def mask_url(url: str) -> str:
    """Скрывает логин и пароль в URL.

    rtsp://admin:secret@10.0.0.5:554/stream → rtsp://***:***@10.0.0.5:554/stream
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<некорректный URL>"
    if parts.username is None and parts.password is None:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, f"***:***@{host}", parts.path, parts.query, parts.fragment))
