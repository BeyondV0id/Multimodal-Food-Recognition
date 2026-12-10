"""Engine, session and health helpers for the account database."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.schemas import AnalysisResponse
from app.db.models import Base, MealLog, utcnow

logger = logging.getLogger(__name__)


def _make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        path = url.split("sqlite:///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800)


class UserDatabase:
    """Owns the account tables; falls back to SQLite when PostgreSQL is down.

    The fallback is deliberate for the offline demo: a stopped Docker daemon
    should not take the whole app down, but the active backend is reported by
    ``/healthz`` and ``/v1/meta`` so the difference is never silent.
    """

    def __init__(self, url: str, *, fallback_url: str, allow_fallback: bool = True) -> None:
        self._fallback_url = fallback_url
        self._allow_fallback = allow_fallback
        self.engine = _make_engine(url)
        self._sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.active_url = url
        self.fallback_reason: str | None = None

    def init(self) -> None:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            Base.metadata.create_all(self.engine)
        except (OperationalError, SQLAlchemyError) as error:
            if not self._allow_fallback:
                raise
            self.fallback_reason = str(error).splitlines()[0][:200]
            logger.warning("Account database unavailable (%s); using SQLite fallback.", error)
            self.engine.dispose()
            self.engine = _make_engine(self._fallback_url)
            self._sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
            self.active_url = self._fallback_url
            Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def health(self) -> str:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return "unavailable"
        return "sqlite-fallback" if self.fallback_reason else "ok"

    @property
    def backend(self) -> str:
        return "postgresql" if self.active_url.startswith("postgresql") else "sqlite"


def meal_type_for(moment: datetime) -> str:
    hour = moment.hour
    if hour < 11:
        return "breakfast"
    if hour < 16:
        return "lunch"
    if hour < 21:
        return "dinner"
    return "snack"


def sync_meal(
    session: Session,
    user_id: str,
    report: AnalysisResponse,
    *,
    eaten_at: datetime | None = None,
) -> MealLog:
    """Insert or update the meal-log mirror of an analysis (idempotent)."""
    row = session.scalar(
        select(MealLog).where(MealLog.user_id == user_id, MealLog.analysis_id == report.analysis_id)
    )
    if row is None:
        row = MealLog(
            user_id=user_id,
            analysis_id=report.analysis_id,
            eaten_at=eaten_at or utcnow(),
            meal_type=meal_type_for(eaten_at or utcnow()),
        )
        session.add(row)
    totals = report.meal.totals
    row.kcal_p50 = report.meal.kcal_p50
    row.kcal_p10 = report.meal.kcal_p10
    row.kcal_p90 = report.meal.kcal_p90
    row.protein_g = totals.protein_g
    row.carb_g = totals.carb_g
    row.fat_g = totals.fat_g
    row.fibre_g = totals.fibre_g
    row.confidence = report.meal.confidence
    row.matched_mass_pct = report.meal.matched_mass_pct
    row.n_components = report.meal.n_components
    row.n_matched = report.meal.n_matched
    row.updated_at = utcnow()
    return row


def forget_meal(session: Session, user_id: str, analysis_id: str) -> None:
    row = session.scalar(
        select(MealLog).where(MealLog.user_id == user_id, MealLog.analysis_id == analysis_id)
    )
    if row is not None:
        session.delete(row)
