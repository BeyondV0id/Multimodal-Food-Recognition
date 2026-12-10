"""Authentication and account-database dependencies for HTTP handlers."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.api.errors import Problem
from app.auth.security import decode_token
from app.config import Settings
from app.core.constants import JWT_COOKIE_NAME
from app.db.models import User
from app.db.userdb import UserDatabase


def get_accounts(request: Request) -> UserDatabase:
    return request.app.state.users  # type: ignore[no-any-return]


def get_session(request: Request) -> Iterator[Session]:
    accounts: UserDatabase = request.app.state.users
    with accounts.session() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def _token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(JWT_COOKIE_NAME)


def _resolve(request: Request, session: Session) -> User | None:
    token = _token(request)
    if not token:
        return None
    payload = decode_token(request.app.state.settings, token)
    if payload is None:
        raise Problem("UNAUTHENTICATED", 401, "The session expired. Sign in again.")
    user = session.get(User, payload["sub"])
    if user is None or not user.is_active or user.token_version != payload.get("ver"):
        raise Problem("UNAUTHENTICATED", 401, "The session is no longer valid. Sign in again.")
    return user


def optional_user(request: Request, session: SessionDep) -> User | None:
    return _resolve(request, session)


def current_user(request: Request, session: SessionDep) -> User:
    user = _resolve(request, session)
    if user is None:
        raise Problem("UNAUTHENTICATED", 401, "Sign in to use this feature.")
    return user


def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise Problem("FORBIDDEN", 403, "This action needs an administrator.")
    return user


def settings_of(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def authorize_owner(owner_id: str | None, user: User | None, *, allow_guest: bool) -> None:
    """Exact ownership check; anonymous reports are only visible to guests."""
    actual = user.id if user is not None else None
    if owner_id != actual:
        raise Problem("NOT_FOUND", 404, "This analysis is unavailable.")
    if actual is None and not allow_guest:
        raise Problem("UNAUTHENTICATED", 401, "Sign in to view this analysis.")
