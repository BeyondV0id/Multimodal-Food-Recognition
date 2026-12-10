"""Password hashing, password policy and JWT session tokens."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import Settings

ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128
_COMMON_PASSWORDS = {
    "password123",
    "password1234",
    "1234567890",
    "qwerty12345",
    "letmein12345",
    "welcome12345",
}
_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
_DUMMY_HASH = _HASHER.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    """Run a real hash verification so a missing account is not faster than a wrong password."""
    _HASHER.verify(_DUMMY_HASH, password)


def validate_password(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(f"Use {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters.")
    if password.casefold() in _COMMON_PASSWORDS:
        raise ValueError("Choose a less common password.")
    if password.isdigit() or password.isalpha():
        raise ValueError("Mix letters with digits or symbols.")


def _secret(settings: Settings) -> str:
    if settings.jwt_secret:
        return settings.jwt_secret
    path = settings.jwt_secret_path
    if path.is_file():
        value = path.read_text("ascii").strip()
        if value:
            return value
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(48)
    path.write_text(value, encoding="ascii")
    return value


def create_token(settings: Settings, *, user_id: str, token_version: int) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "ver": token_version,
        "typ": "session",
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_ttl_hours),
    }
    return jwt.encode(payload, _secret(settings), algorithm=ALGORITHM)


def decode_token(settings: Settings, token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(
            token,
            _secret(settings),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "ver"]},
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get("typ") != "session" or not isinstance(payload.get("sub"), str):
        return None
    return payload
