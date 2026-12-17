"""Пароли и сессии пользователей Dashboard.

* Пароли — scrypt из стандартной библиотеки (соль на каждый пароль).
* Сессия — JWT в httpOnly-cookie: JavaScript страницы не может его прочитать,
  а снимки и видео открываются обычными <img> без передачи токена в адресе.
* В JWT есть версия пароля: смена пароля завершает все старые сессии.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import jwt

from smartvision_backend.db import utcnow

# scrypt: ~16 МБ памяти и ~50 мс на проверку — медленно для перебора, быстро для входа
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
_ALGORITHM = "HS256"
SESSION_COOKIE = "sv_session"
MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    salt_b64 = base64.b64encode(salt).decode()
    digest_b64 = base64.b64encode(digest).decode()
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${digest_b64}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def generate_password() -> str:
    """Случайный пароль для первого входа (16 символов)."""
    return secrets.token_urlsafe(12)


def generate_jwt_secret() -> str:
    return secrets.token_urlsafe(48)


def issue_session(
    secret: str, user_id: int, token_version: int, hours: int
) -> tuple[str, datetime]:
    expires = utcnow() + timedelta(hours=hours)
    token = jwt.encode(
        {"sub": str(user_id), "ver": token_version, "exp": expires, "iat": utcnow()},
        secret,
        algorithm=_ALGORITHM,
    )
    return token, expires


def read_session(secret: str, token: str) -> tuple[int, int] | None:
    """(user_id, версия) из действующей сессии или None."""
    try:
        claims = jwt.decode(token, secret, algorithms=[_ALGORITHM], options={"require": ["exp"]})
        return int(claims["sub"]), int(claims["ver"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


@dataclass(slots=True)
class Principal:
    """Кто выполняет запрос и к каким магазинам у него доступ."""

    user_id: int | None
    email: str
    name: str
    is_admin: bool
    #: store_id → роль (owner / staff). Для администратора не используется.
    store_roles: dict[uuid.UUID, str] = field(default_factory=dict)

    def can_view(self, store_id: uuid.UUID) -> bool:
        return self.is_admin or store_id in self.store_roles

    def can_manage(self, store_id: uuid.UUID) -> bool:
        """Управление магазином (коды Telegram, подписки) — владелец или администратор."""
        return self.is_admin or self.store_roles.get(store_id) == "owner"

    def store_filter(self) -> list[uuid.UUID] | None:
        """None — все магазины (администратор), иначе список доступных."""
        return None if self.is_admin else list(self.store_roles)
