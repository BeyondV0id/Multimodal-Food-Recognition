"""Pydantic contracts for accounts, profile, scores and diet plans."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.recommend import PlanResult


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    created_at: datetime


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sex: Literal["female", "male", "other"] = "other"
    birth_year: int = Field(ge=1900, le=2100)
    height_cm: float = Field(ge=100, le=250)
    weight_kg: float = Field(ge=30, le=300)
    activity_level: Literal["sedentary", "light", "moderate", "active", "very_active"] = "light"
    goal: Literal["lose", "maintain", "gain"] = "maintain"
    diet_pattern: Literal["omnivore", "vegetarian", "vegan", "eggetarian", "pescatarian"] = (
        "omnivore"
    )
    allergies: list[str] = Field(default_factory=list, max_length=20)
    dislikes: list[str] = Field(default_factory=list, max_length=20)
    medical_notes: str | None = Field(default=None, max_length=500)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)

    @field_validator("birth_year")
    @classmethod
    def _adult_year(cls, value: int) -> int:
        if value > date.today().year - 14:
            raise ValueError("Use a birth year at least 14 years ago.")
        return value

    @field_validator("allergies", "dislikes")
    @classmethod
    def _clean_terms(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            term = " ".join(value.split())
            if not 2 <= len(term) <= 40:
                raise ValueError("Each allergy or dislike needs 2-40 characters.")
            if term.casefold() not in {item.casefold() for item in cleaned}:
                cleaned.append(term)
        return cleaned

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Use a valid IANA timezone such as Asia/Kolkata.") from error
        return value


class TargetsOut(BaseModel):
    kcal: float
    protein_g: float
    carb_g: float
    fat_g: float
    fibre_g: float
    bmr: float
    tdee: float
    version: str
    notes: list[str] = []


class ProfileOut(ProfileIn):
    age: int
    targets: TargetsOut


class SessionOut(BaseModel):
    authenticated: bool
    user: UserOut | None = None
    profile: ProfileOut | None = None


class TotalsOut(BaseModel):
    kcal: float | None = None
    protein_g: float | None = None
    carb_g: float | None = None
    fat_g: float | None = None
    fibre_g: float | None = None


class ScoreComponentOut(BaseModel):
    key: str
    label: str
    points: float
    max_points: float
    note: str


class MealLogOut(BaseModel):
    id: str
    analysis_id: str
    eaten_at: datetime
    meal_type: str
    kcal_p50: float | None = None
    kcal_p10: float | None = None
    kcal_p90: float | None = None
    protein_g: float | None = None
    carb_g: float | None = None
    fat_g: float | None = None
    fibre_g: float | None = None
    confidence: float | None = None
    n_components: int = 0
    n_matched: int = 0


class DailyScoreOut(BaseModel):
    date: date
    has_meals: bool
    totals: TotalsOut
    targets: TargetsOut
    remaining: TotalsOut
    percent: TotalsOut
    score: float
    band: Literal["on_track", "close", "off_track"]
    components: list[ScoreComponentOut]
    meals: list[MealLogOut]
    coverage: float
    confidence: float
    notes: list[str] = []


class WeeklyDayOut(BaseModel):
    date: date
    has_meals: bool
    kcal: float | None = None
    protein_g: float | None = None
    score: float
    band: str


class WeeklyScoreOut(BaseModel):
    start: date
    end: date
    targets: TargetsOut
    days: list[WeeklyDayOut]
    average_score: float
    total_kcal: float | None = None
    adherence_days: int
    logged_days: int
    streak: int
    notes: list[str] = []


class RecommendationOut(BaseModel):
    id: str
    created_at: datetime
    status: str
    provider: str
    model: str
    prompt_version: str
    targets: TargetsOut
    plan: PlanResult
