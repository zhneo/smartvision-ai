"""Ключи Agent и токен администратора."""

from __future__ import annotations

import hashlib
import secrets

AGENT_KEY_PREFIX = "sva_"


def generate_agent_key() -> str:
    """Случайный ключ Agent: sva_ + 43 символа (256 бит)."""
    return AGENT_KEY_PREFIX + secrets.token_urlsafe(32)


def generate_admin_token() -> str:
    return "svadm_" + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """SHA-256 достаточно: ключ случайный и длинный, перебор невозможен."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def key_prefix(key: str) -> str:
    return key[:10]


def tokens_equal(a: str, b: str) -> bool:
    """Сравнение без утечки по времени выполнения."""
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
