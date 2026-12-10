"""Account registration, login, logout and password change."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_session, optional_user
from app.api.errors import Problem
from app.api.models import LoginIn, PasswordIn, RegisterIn, SessionOut
from app.api.serializers import profile_out, store_targets, user_out
from app.auth.cookies import clear_session_cookie, set_session_cookie
from app.auth.security import (
    burn_password_check,
    create_token,
    hash_password,
    validate_password,
    verify_password,
)
from app.config import Settings
from app.core.constants import LOGIN_ATTEMPTS_PER_15MIN
from app.db.models import Profile, User, utcnow

router = APIRouter(prefix="/v1/auth", tags=["auth"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def _profile(session: Session, user_id: str) -> Profile:
    profile = session.get(Profile, user_id)
    if profile is None:
        profile = Profile(user_id=user_id)
        session.add(profile)
        session.flush()
        store_targets(profile)
    return profile


def _session_payload(session: Session, user: User | None) -> SessionOut:
    if user is None:
        return SessionOut(authenticated=False)
    profile = _profile(session, user.id)
    return SessionOut(
        authenticated=True,
        user=user_out(user),
        profile=profile_out(profile),
    )


def _issue_cookie(response: Response, request: Request, user: User) -> None:
    token = create_token(_settings(request), user_id=user.id, token_version=user.token_version)
    set_session_cookie(response, _settings(request), token)


def _throttle(request: Request, scope: str) -> None:
    host = request.client.host if request.client else "local"
    request.app.state.budget.consume(
        f"{scope}:{host}", LOGIN_ATTEMPTS_PER_15MIN, window_seconds=15 * 60
    )


@router.post("/register", response_model=SessionOut, status_code=201)
def register(
    payload: RegisterIn,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> SessionOut:
    _throttle(request, "register")
    email = str(payload.email).casefold()
    if session.scalar(select(User).where(User.email == email)) is not None:
        raise Problem("EMAIL_TAKEN", 409, "Sign in instead, or use another email.")
    try:
        validate_password(payload.password)
    except ValueError as error:
        raise Problem("WEAK_PASSWORD", 422, str(error)) from error

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
        last_login_at=utcnow(),
    )
    session.add(user)
    session.flush()
    profile = Profile(user_id=user.id)
    session.add(profile)
    session.flush()
    store_targets(profile)
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise Problem("EMAIL_TAKEN", 409, "This email was just registered.") from error
    _issue_cookie(response, request, user)
    return _session_payload(session, user)


@router.post("/login", response_model=SessionOut)
def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> SessionOut:
    _throttle(request, "login")
    email = str(payload.email).casefold()
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        burn_password_check(payload.password)
        raise Problem("UNAUTHENTICATED", 401, "Email or password is incorrect.")
    if not verify_password(user.password_hash, payload.password):
        raise Problem("UNAUTHENTICATED", 401, "Email or password is incorrect.")
    if not user.is_active:
        raise Problem("ACCOUNT_DISABLED", 403, "This account has been disabled.")
    user.last_login_at = utcnow()
    _issue_cookie(response, request, user)
    return _session_payload(session, user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    clear_session_cookie(response, _settings(request))
    response.status_code = 204
    return response


@router.get("/session", response_model=SessionOut)
def read_session(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> SessionOut:
    user = optional_user(request, session)
    return _session_payload(session, user)


@router.post("/password", response_model=SessionOut)
def change_password(
    payload: PasswordIn,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> SessionOut:
    if not verify_password(user.password_hash, payload.current_password):
        raise Problem("UNAUTHENTICATED", 401, "The current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise Problem("WEAK_PASSWORD", 422, "Choose a password you have not used here.")
    try:
        validate_password(payload.new_password)
    except ValueError as error:
        raise Problem("WEAK_PASSWORD", 422, str(error)) from error
    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    session.flush()
    _issue_cookie(response, request, user)
    return _session_payload(session, user)
