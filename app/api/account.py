"""Profile, meal log, daily/weekly scores and validated diet plans."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_session
from app.api.errors import Problem
from app.api.models import (
    DailyScoreOut,
    MealLogOut,
    ProfileIn,
    ProfileOut,
    RecommendationOut,
    ScoreComponentOut,
    TotalsOut,
    WeeklyDayOut,
    WeeklyScoreOut,
)
from app.api.serializers import (
    profile_out,
    store_targets,
    targets_of,
    targets_out,
)
from app.config import Settings
from app.core.constants import RECOMMEND_PROMPT_VERSION
from app.core.errors import PipelineError
from app.core.recommend import (
    DietConstraints,
    PlanDraft,
    PlanResult,
    build_fallback_plan,
    candidate_payload,
    plan_candidates,
    validate_plan,
)
from app.core.scoring import Totals, score_day, week_adherence
from app.db.models import MealLog, Profile, Recommendation, User, utcnow
from app.db.userdb import meal_type_for
from app.prompts.registry import render_prompt
from app.providers import get_provider
from app.rag.retriever import KnowledgeBase

logger = logging.getLogger(__name__)
router = APIRouter(tags=["account"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def _profile(session: Session, user: User) -> Profile:
    profile = session.get(Profile, user.id)
    if profile is None:
        profile = Profile(user_id=user.id)
        session.add(profile)
        session.flush()
        store_targets(profile)
    return profile


def _day_bounds(day: date, timezone: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = start + timedelta(days=1)
    return (
        start.astimezone(UTC).replace(tzinfo=None),
        end.astimezone(UTC).replace(tzinfo=None),
    )


def _logs(session: Session, user: User, start: datetime, end: datetime) -> list[MealLog]:
    return list(
        session.scalars(
            select(MealLog)
            .where(
                MealLog.user_id == user.id,
                MealLog.eaten_at >= start,
                MealLog.eaten_at < end,
            )
            .order_by(MealLog.eaten_at)
        )
    )


def _totals(logs: list[MealLog]) -> Totals:
    def value(name: str) -> float | None:
        values = [getattr(log, name) for log in logs]
        present = [item for item in values if item is not None]
        return sum(present) if present else None

    return Totals(
        kcal=value("kcal_p50"),
        protein_g=value("protein_g"),
        carb_g=value("carb_g"),
        fat_g=value("fat_g"),
        fibre_g=value("fibre_g"),
    )


def _remaining(total: float | None, target: float) -> float | None:
    if total is None or target is None:
        return None
    return round(target - total, 1)


def _percent(totals: float | None, target: float) -> float | None:
    return round(100 * totals / target, 1) if totals is not None and target else None


def _meal_out(log: MealLog) -> MealLogOut:
    return MealLogOut.model_validate(log, from_attributes=True)


def _daily(session: Session, user: User, day: date, profile: Profile) -> DailyScoreOut:
    targets = targets_of(profile)
    start, end = _day_bounds(day, profile.timezone)
    logs = _logs(session, user, start, end)
    totals = _totals(logs)
    confidence = (
        sum(log.confidence for log in logs if log.confidence is not None)
        / max(1, sum(1 for log in logs if log.confidence is not None))
        if logs
        else 0.0
    )
    coverage = (
        sum(log.matched_mass_pct for log in logs if log.matched_mass_pct is not None)
        / max(1, sum(1 for log in logs if log.matched_mass_pct is not None))
        if logs
        else 0.0
    )
    scored = score_day(totals, targets, matched_coverage=coverage, confidence=confidence)
    notes = list(scored.notes)
    if not logs:
        notes.insert(0, "No meals are logged for this day yet.")
    return DailyScoreOut(
        date=day,
        has_meals=bool(logs),
        totals=TotalsOut(**totals.__dict__),
        targets=targets_out(targets),
        remaining=TotalsOut(
            kcal=_remaining(totals.kcal, targets.kcal),
            protein_g=_remaining(totals.protein_g, targets.protein_g),
            carb_g=_remaining(totals.carb_g, targets.carb_g),
            fat_g=_remaining(totals.fat_g, targets.fat_g),
            fibre_g=_remaining(totals.fibre_g, targets.fibre_g),
        ),
        percent=TotalsOut(
            kcal=_percent(totals.kcal, targets.kcal),
            protein_g=_percent(totals.protein_g, targets.protein_g),
            carb_g=_percent(totals.carb_g, targets.carb_g),
            fat_g=_percent(totals.fat_g, targets.fat_g),
            fibre_g=_percent(totals.fibre_g, targets.fibre_g),
        ),
        score=scored.score,
        band=scored.band,  # type: ignore[arg-type]
        components=[
            ScoreComponentOut(
                key=item.key,
                label=item.label,
                points=item.points,
                max_points=item.max_points,
                note=item.note,
            )
            for item in scored.components
        ],
        meals=[_meal_out(log) for log in logs],
        coverage=round(coverage, 3),
        confidence=round(confidence, 3),
        notes=notes,
    )


@router.get("/v1/account/profile", response_model=ProfileOut)
def get_profile(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> ProfileOut:
    return profile_out(_profile(session, user))


@router.put("/v1/account/profile", response_model=ProfileOut)
def put_profile(
    payload: ProfileIn,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> ProfileOut:
    profile = _profile(session, user)
    for field, value in payload.model_dump().items():
        setattr(profile, field, value)
    store_targets(profile)
    session.flush()
    return profile_out(profile)


@router.get("/v1/account/meals", response_model=list[MealLogOut])
def list_meals(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[MealLogOut]:
    rows = session.scalars(
        select(MealLog)
        .where(MealLog.user_id == user.id)
        .order_by(MealLog.eaten_at.desc())
        .limit(limit)
    )
    return [_meal_out(row) for row in rows]


@router.get("/v1/scores/daily", response_model=DailyScoreOut)
def daily_score(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
    day: Annotated[date | None, Query(alias="date")] = None,
) -> DailyScoreOut:
    profile = _profile(session, user)
    zone = ZoneInfo(profile.timezone)
    return _daily(session, user, day or datetime.now(zone).date(), profile)


@router.get("/v1/scores/weekly", response_model=WeeklyScoreOut)
def weekly_score(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
    end: Annotated[date | None, Query()] = None,
) -> WeeklyScoreOut:
    profile = _profile(session, user)
    zone = ZoneInfo(profile.timezone)
    last = end or datetime.now(zone).date()
    first = last - timedelta(days=6)
    days = [_daily(session, user, first + timedelta(days=offset), profile) for offset in range(7)]
    logged = [day for day in days if day.has_meals]
    average = round(sum(day.score for day in logged) / len(logged), 1) if logged else 0.0
    kcal_values = [day.totals.kcal for day in days]
    streak = 0
    for day in reversed(days):
        if not day.has_meals:
            break
        streak += 1
    return WeeklyScoreOut(
        start=first,
        end=last,
        targets=targets_out(targets_of(profile)),
        days=[
            WeeklyDayOut(
                date=day.date,
                has_meals=day.has_meals,
                kcal=day.totals.kcal,
                protein_g=day.totals.protein_g,
                score=day.score,
                band=day.band,
            )
            for day in days
        ],
        average_score=average,
        total_kcal=(
            round(sum(value for value in kcal_values if value is not None), 1)
            if any(value is not None for value in kcal_values)
            else None
        ),
        adherence_days=week_adherence(kcal_values, targets_of(profile).kcal),
        logged_days=len(logged),
        streak=streak,
        notes=(
            ["A day needs at least one logged meal to count toward the streak."]
            if not logged
            else []
        ),
    )


def _recent_totals(session: Session, user: User, profile: Profile) -> Totals:
    zone = ZoneInfo(profile.timezone)
    last = datetime.now(zone).date()
    first = last - timedelta(days=6)
    start, _ = _day_bounds(first, profile.timezone)
    _, end = _day_bounds(last, profile.timezone)
    return _totals(_logs(session, user, start, end))


def _recommendation_out(row: Recommendation, profile: Profile) -> RecommendationOut:
    return RecommendationOut(
        id=row.id,
        created_at=row.created_at,
        status=row.status,
        provider=row.provider,
        model=row.model,
        prompt_version=row.prompt_version,
        targets=targets_out(targets_of(profile)),
        plan=PlanResult.model_validate(row.plan),
    )


@router.get("/v1/recommendations/latest", response_model=RecommendationOut)
def latest_recommendation(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> RecommendationOut:
    profile = _profile(session, user)
    row = session.scalar(
        select(Recommendation)
        .where(Recommendation.user_id == user.id)
        .order_by(Recommendation.created_at.desc())
        .limit(1)
    )
    if row is None:
        raise Problem("NOT_FOUND", 404, "No diet plan has been generated yet.")
    return _recommendation_out(row, profile)


@router.post("/v1/recommendations", response_model=RecommendationOut, status_code=201)
def generate_recommendation(
    request: Request,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
) -> RecommendationOut:
    profile = _profile(session, user)
    targets = targets_of(profile)
    constraints = DietConstraints(
        diet_pattern=profile.diet_pattern,  # type: ignore[arg-type]
        allergies=list(profile.allergies or []),
        dislikes=list(profile.dislikes or []),
    )
    store = request.app.state.store
    with store.connection() as conn:
        records = list(KnowledgeBase(conn, chroma_dir=store.config.chroma_dir).records.values())

    settings = _settings(request)
    provider_name = settings.provider
    model = settings.model
    candidates = {} if settings.mock_mode else plan_candidates(records, constraints)

    if not candidates:
        plan = build_fallback_plan(records, constraints, targets)
    else:
        provider = get_provider(settings)
        system, prompt = render_prompt(
            "recommend",
            targets=targets_out(targets).model_dump(),
            profile={
                "diet_pattern": profile.diet_pattern,
                "goal": profile.goal,
            },
            recent=TotalsOut(**_recent_totals(session, user, profile).__dict__).model_dump(),
            candidates=candidate_payload(candidates.values()),
        )
        try:
            draft = provider.structured(
                images=[],
                system=system,
                user=prompt,
                schema=PlanDraft,
                agent="recommend",
                temperature=0.4,
                max_output_tokens=2048,
            )
            plan = validate_plan(draft, candidates, constraints, targets)
            model = provider.model
        except PipelineError:
            logger.warning(
                "Recommendation model failed; using the deterministic plan.", exc_info=True
            )
            plan = build_fallback_plan(records, constraints, targets)

    row = Recommendation(
        user_id=user.id,
        status=plan.status,
        provider=provider_name,
        model=model,
        prompt_version=RECOMMEND_PROMPT_VERSION,
        plan=plan.model_dump(mode="json"),
        validation={"issues": plan.issues, "coverage": plan.coverage},
    )
    session.add(row)
    session.flush()
    return _recommendation_out(row, profile)


@router.post("/v1/account/meals/{analysis_id}", response_model=MealLogOut, status_code=201)
def log_meal(
    analysis_id: str,
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(get_session)],
    meal_type: Annotated[str, Query(pattern="^(breakfast|lunch|dinner|snack|meal)$")] = "meal",
) -> MealLogOut:
    row = session.scalar(
        select(MealLog).where(MealLog.user_id == user.id, MealLog.analysis_id == analysis_id)
    )
    if row is None:
        raise Problem("NOT_FOUND", 404, "This analysis is not linked to your account.")
    row.meal_type = meal_type if meal_type != "meal" else meal_type_for(row.eaten_at)
    row.updated_at = utcnow()
    session.flush()
    return _meal_out(row)
