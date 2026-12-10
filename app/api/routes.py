"""Meal analysis and nutrition knowledge-base HTTP endpoints."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.agents.graph import analyze, revise
from app.agents.meal_chat import ask_general, ask_meal
from app.api.deps import authorize_owner, optional_user, require_admin
from app.api.errors import Problem
from app.core.constants import (
    APP_VERSION,
    COMPUTE_VERSION,
    ESTIMATE_PROMPT_VERSION,
    MAX_CONTEXT_LENGTH,
    MAX_GENERAL_CHAT_HISTORY,
    MAX_MEAL_CHAT_MESSAGE_LENGTH,
    MAX_QUESTIONS_PER_ROUND,
    MAX_VIEWS,
    PROMPT_VERSION,
)
from app.core.errors import PipelineError
from app.core.intake import prepare_image
from app.core.meal_chat import (
    GeneralChatQuestion,
    GeneralChatReply,
    MealChatQuestion,
    MealChatReply,
)
from app.core.schemas import AnalysisResponse, AnalysisStatus, Correction, Tier
from app.core.store import AnalysisStore
from app.db.models import User
from app.db.userdb import UserDatabase, forget_meal, sync_meal
from app.rag.retriever import KnowledgeBase

logger = logging.getLogger(__name__)
router = APIRouter()
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
HOUR_SECONDS = 3600


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question_id: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=200)


class Clarification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[Answer] = Field(default_factory=list, max_length=MAX_QUESTIONS_PER_ROUND)
    skip_remaining: bool = False


class RequestBudget:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def consume(self, key: str, limit: int, window_seconds: int = HOUR_SECONDS) -> None:
        now = monotonic()
        cutoff = now - window_seconds
        with self._lock:
            for inactive in tuple(self._events):
                if self._events[inactive][-1] <= cutoff:
                    del self._events[inactive]
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                raise Problem(
                    "RATE_LIMITED", 429, "The hourly analysis limit was reached.", retryable=True
                )
            events.append(now)


def _store(request: Request) -> AnalysisStore:
    return cast(AnalysisStore, request.app.state.store)


def _sync_meal(request: Request, user: User | None, report: AnalysisResponse) -> None:
    if user is None or report.status not in {AnalysisStatus.complete, AnalysisStatus.partial}:
        return
    accounts: UserDatabase = request.app.state.users
    with accounts.session() as session:
        sync_meal(session, user.id, report)


def _analyze_upload(
    store: AnalysisStore,
    accounts: UserDatabase,
    user_id: str | None,
    datas: list[bytes],
    context: str | None,
    tier_override: Tier | None,
    fresh: bool,
) -> AnalysisResponse:
    config = store.config
    images = [prepare_image(data, config) for data in datas]
    image = images[0]
    if config.app_env not in {"dev", "eval"}:
        tier_override = None
    cache_key = json.dumps(
        [
            [view.sha256 for view in images],
            context,
            tier_override,
            config.provider,
            config.model,
            config.vlm_fallback_model,
            config.estimation_method,
            config.kb_version,
            PROMPT_VERSION,
            ESTIMATE_PROMPT_VERSION,
            COMPUTE_VERSION,
        ],
        ensure_ascii=False,
    )
    aid, cached = store.reserve(
        fingerprint=hashlib.sha256(cache_key.encode()).hexdigest(),
        phash=image.phash,
        context=context,
        fresh=fresh,
        user_id=user_id,
    )
    if cached is not None:
        if user_id and cached.status in {AnalysisStatus.complete, AnalysisStatus.partial}:
            with accounts.session() as session:
                sync_meal(session, user_id, cached)
        return cached
    try:
        with store.connection() as conn:
            result = analyze(aid, image, context, config, conn, tier_override, images=images)
        with store.connection(write=True) as conn:
            store.save(conn, result.report, result.state, result.calls, image=image.data)
    except PipelineError as error:
        store.fail(aid, error.code, getattr(error, "calls", ()))
        raise Problem(
            error.code,
            error.status_code,
            error.detail,
            retryable=error.retryable,
            analysis_id=aid,
        ) from error
    except Exception:
        store.fail(aid, "INTERNAL_ERROR")
        raise
    if user_id and result.report.status in {AnalysisStatus.complete, AnalysisStatus.partial}:
        with accounts.session() as session:
            sync_meal(session, user_id, result.report)
    return result.report


@router.post("/v1/analyses", response_model=AnalysisResponse, status_code=201)
async def upload(
    request: Request,
    user: Annotated[User | None, Depends(optional_user)],
    image: Annotated[UploadFile | None, File()] = None,
    images: Annotated[list[UploadFile], File()] = [],
    context: Annotated[str | None, Form(max_length=MAX_CONTEXT_LENGTH)] = None,
    tier_override: Annotated[Tier | None, Form()] = None,
    fresh: bool = False,
) -> AnalysisResponse:
    store = _store(request)
    if user is None and not store.config.allow_guest:
        raise Problem("UNAUTHENTICATED", 401, "Sign in to analyse a meal.")
    files = ([image] if image is not None else []) + list(images)
    if not files:
        raise Problem("INVALID_REQUEST", 422, "Provide at least one meal photo (image or images).")
    if len(files) > MAX_VIEWS:
        raise Problem(
            "INVALID_REQUEST", 422, f"Provide at most {MAX_VIEWS} views of the same plate."
        )
    limit = store.config.max_upload_mb * 1024 * 1024
    datas: list[bytes] = []
    for upload_file in files:
        if upload_file.content_type not in IMAGE_TYPES:
            raise Problem("UNSUPPORTED_MEDIA_TYPE", 415, "Use JPEG, PNG or WebP images.")
        data = await upload_file.read(limit + 1)
        await upload_file.close()
        if len(data) > limit:
            raise Problem(
                "IMAGE_TOO_LARGE", 413, f"Use each image up to {store.config.max_upload_mb} MB."
            )
        datas.append(data)
    request.app.state.budget.consume(
        request.client.host if request.client else "local", store.config.rate_limit_hourly
    )
    return await run_in_threadpool(
        _analyze_upload,
        store,
        request.app.state.users,
        user.id if user else None,
        datas,
        context,
        tier_override,
        fresh,
    )


@router.get("/v1/analyses/{analysis_id}", response_model=AnalysisResponse)
def fetch_report(
    request: Request,
    analysis_id: str,
    user: Annotated[User | None, Depends(optional_user)],
) -> AnalysisResponse:
    store = _store(request)
    with store.connection() as conn:
        authorize_owner(
            store.owner_of(conn, analysis_id), user, allow_guest=store.config.allow_guest
        )
        return store.get_report(conn, analysis_id)


@router.post("/v1/analyses/{analysis_id}/chat", response_model=MealChatReply)
def chat_about_report(
    request: Request,
    analysis_id: str,
    payload: MealChatQuestion,
    user: Annotated[User | None, Depends(optional_user)],
) -> MealChatReply:
    report = fetch_report(request, analysis_id, user)
    config = _store(request).config
    host = request.client.host if request.client else "local"
    request.app.state.budget.consume(
        f"meal-chat:{user.id if user is not None else host}", config.rate_limit_hourly
    )
    return ask_meal(report, payload, config)


@router.post("/v1/chat", response_model=GeneralChatReply)
def chat_without_report(
    request: Request,
    payload: GeneralChatQuestion,
    user: Annotated[User | None, Depends(optional_user)],
) -> GeneralChatReply:
    config = _store(request).config
    if user is None and not config.allow_guest:
        raise Problem("UNAUTHENTICATED", 401, "Sign in to chat.")
    host = request.client.host if request.client else "local"
    request.app.state.budget.consume(
        f"meal-chat:{user.id if user is not None else host}", config.rate_limit_hourly
    )
    return ask_general(payload, config)


@router.post("/v1/analyses/{analysis_id}/clarify", response_model=AnalysisResponse)
def submit_clarification(
    request: Request,
    analysis_id: str,
    payload: Clarification,
    user: Annotated[User | None, Depends(optional_user)],
) -> AnalysisResponse:
    store = _store(request)
    with store.connection(write=True) as conn:
        authorize_owner(
            store.owner_of(conn, analysis_id), user, allow_guest=store.config.allow_guest
        )
        report = store.get_report(conn, analysis_id)
        if report.status != AnalysisStatus.needs_clarification:
            raise Problem(
                "STATE_CONFLICT",
                409,
                "This analysis has no open questions.",
                analysis_id=analysis_id,
            )
        answers = {answer.question_id: answer.value for answer in payload.answers}
        if len(answers) != len(payload.answers) or (not answers and not payload.skip_remaining):
            raise Problem("INVALID_REQUEST", 422, "Provide a single answer per question or skip.")
        questions = {question.id: question for question in report.questions}
        for question_id, value in answers.items():
            question = questions.get(question_id)
            if question is None:
                raise Problem(
                    "INVALID_REQUEST", 422, "A submitted question is no longer available."
                )
            if not question.allow_free_text and not any(o.value == value for o in question.options):
                raise Problem("INVALID_REQUEST", 422, "Choose a listed answer for this question.")

        result = revise(
            report,
            store.load_state(analysis_id),
            store.config,
            conn,
            answers=answers,
            skip_remaining=payload.skip_remaining,
        )
        store.save(conn, result.report, result.state, result.calls, answers=answers)
    _sync_meal(request, user, result.report)
    return result.report


@router.patch("/v1/analyses/{analysis_id}/components/{ordinal}", response_model=AnalysisResponse)
def correct_component(
    request: Request,
    analysis_id: str,
    ordinal: int,
    correction: Correction,
    user: Annotated[User | None, Depends(optional_user)],
) -> AnalysisResponse:
    store = _store(request)
    changes = correction.model_dump(exclude_none=True)
    if not changes:
        raise Problem("INVALID_REQUEST", 422, "Provide a food, label or mass correction.")
    with store.connection(write=True) as conn:
        authorize_owner(
            store.owner_of(conn, analysis_id), user, allow_guest=store.config.allow_guest
        )
        report = store.get_report(conn, analysis_id)
        component = next((c for c in report.components if c.ord == ordinal), None)
        if component is None:
            raise Problem(
                "STATE_CONFLICT", 409, "This component is unavailable.", analysis_id=analysis_id
            )
        previous = {
            "food_id": component.food.food_id if component.food else None,
            "mass_g": component.mass_g,
            "label": component.label,
        }
        result = revise(
            report,
            store.load_state(analysis_id),
            store.config,
            conn,
            corrections={ordinal: correction},
        )
        store.save(
            conn,
            result.report,
            result.state,
            result.calls,
            feedback=[(ordinal, field, previous[field], value) for field, value in changes.items()],
        )
    _sync_meal(request, user, result.report)
    return result.report


@router.post("/v1/analyses/{analysis_id}/components", response_model=AnalysisResponse)
def add_component(
    request: Request,
    analysis_id: str,
    component: Correction,
    user: Annotated[User | None, Depends(optional_user)],
) -> AnalysisResponse:
    if component.food_id is None and component.label is None:
        raise Problem("INVALID_REQUEST", 422, "Provide a food or label for the missing component.")
    store = _store(request)
    with store.connection(write=True) as conn:
        authorize_owner(
            store.owner_of(conn, analysis_id), user, allow_guest=store.config.allow_guest
        )
        report = store.get_report(conn, analysis_id)
        old_ordinals = {c.ord for c in report.components}
        result = revise(
            report, store.load_state(analysis_id), store.config, conn, addition=component
        )
        added = next(c for c in result.report.components if c.ord not in old_ordinals)
        store.save(
            conn,
            result.report,
            result.state,
            result.calls,
            feedback=[(added.ord, "add", None, component.model_dump(exclude_none=True))],
        )
    _sync_meal(request, user, result.report)
    return result.report


@router.delete("/v1/analyses/{analysis_id}", status_code=204)
def delete_analysis(
    request: Request,
    analysis_id: str,
    user: Annotated[User | None, Depends(optional_user)],
) -> Response:
    store = _store(request)
    with store.connection() as conn:
        authorize_owner(
            store.owner_of(conn, analysis_id), user, allow_guest=store.config.allow_guest
        )
    store.delete(analysis_id)
    if user is not None:
        accounts: UserDatabase = request.app.state.users
        with accounts.session() as session:
            forget_meal(session, user.id, analysis_id)
    return Response(status_code=204)


FoodState = Literal["raw", "cooked", "fried", "gravy", "liquid", "mixed", "any"]


class FoodSearchResult(BaseModel):
    food_id: int
    name: str
    category: str
    physical_state: str
    kcal_per_100g: float | None
    source: str
    source_ref: str
    score: float


class FoodSearchResponse(BaseModel):
    query: str
    results: list[FoodSearchResult]


@router.get("/v1/foods/search", response_model=FoodSearchResponse)
def search_foods(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    state: FoodState | None = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 8,
) -> FoodSearchResponse:
    store = _store(request)
    state_filter = None if state in (None, "any") else state
    with store.connection() as conn:
        hits = KnowledgeBase(conn, chroma_dir=store.config.chroma_dir).search(
            q, physical_state=state_filter, limit=limit
        )
    return FoodSearchResponse(
        query=q,
        results=[
            FoodSearchResult(
                food_id=hit.food.ref.food_id,
                name=hit.food.ref.name,
                category=hit.food.category,
                physical_state=hit.food.ref.physical_state,
                kcal_per_100g=hit.food.per_100g.get("kcal"),
                source=hit.food.ref.source,
                source_ref=hit.food.ref.source_ref,
                score=hit.score,
            )
            for hit in hits
        ],
    )


@router.get("/v1/meta")
def metadata(request: Request) -> dict[str, object]:
    store = _store(request)
    config = store.config
    with store.connection() as conn:
        foods, dishes = KnowledgeBase(conn).counts()
    return {
        "app_version": APP_VERSION,
        "provider": config.provider,
        "model": config.model,
        "fallback_model": config.vlm_fallback_model if not config.mock_mode else None,
        "mock_mode": config.mock_mode,
        "kb_version": config.kb_version,
        "n_foods": foods,
        "n_dishes": dishes,
        "prompt_version": PROMPT_VERSION,
        "estimate_prompt_version": ESTIMATE_PROMPT_VERSION,
        "estimation_method": config.estimation_method,
        "max_upload_mb": config.max_upload_mb,
        "max_clarify_rounds": config.max_clarify_rounds,
        "max_chat_message_length": MAX_MEAL_CHAT_MESSAGE_LENGTH,
        "max_chat_history": MAX_GENERAL_CHAT_HISTORY,
        "max_context_length": MAX_CONTEXT_LENGTH,
        "max_views": MAX_VIEWS,
        "accounts": {
            "auth": "local-jwt",
            "backend": request.app.state.users.backend,
            "allow_guest": config.allow_guest,
        },
        "features": {
            "direct_vlm_estimation": config.estimation_method == "direct_vlm",
            "grounded_baseline": config.estimation_method == "grounded",
            "progressive_multi_view": True,
            "clarification": config.estimation_method == "grounded",
            "usda_live": False,
        },
    }


@router.get("/healthz")
def health(request: Request) -> JSONResponse:
    store = _store(request)
    config = store.config
    checks = {
        "db": "ok",
        "chroma": "optional",
        "provider": config.provider,
        "usda_key": "absent",
        "accounts": request.app.state.users.health(),
    }
    try:
        with store.connection() as conn:
            if sum(KnowledgeBase(conn).counts()) == 0:
                checks["db"] = "knowledge base is empty"
    except sqlite3.Error:
        logger.exception("Health check could not read SQLite")
        checks["db"] = "unavailable"
    if not config.mock_mode and not config.provider_api_key:
        checks["provider"] = f"{config.provider} API key is missing"
    ok = (
        checks["db"] == "ok"
        and checks["provider"] == config.provider
        and checks["accounts"] != "unavailable"
    )
    return JSONResponse({"ok": ok, "checks": checks}, status_code=200 if ok else 503)


@router.post("/v1/privacy/purge")
def purge(
    request: Request,
    _admin: Annotated[User, Depends(require_admin)],
) -> dict[str, int]:
    return {"purged_analyses": _store(request).purge_images()}
