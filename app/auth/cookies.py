"""HttpOnly session cookie helpers."""

from __future__ import annotations

from fastapi import Response

from app.config import Settings
from app.core.constants import JWT_COOKIE_NAME


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        JWT_COOKIE_NAME,
        token,
        max_age=settings.jwt_ttl_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        JWT_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
    )
