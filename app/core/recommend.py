"""Diet-plan validation and deterministic fallback.

The model selects foods from the knowledge base. Python sets portions, scales
per-100 g values, and rejects foods outside the available records or diet filters.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import islice
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import (
    MAX_PLAN_CANDIDATES,
    MAX_PLAN_ITEMS,
    MAX_PLAN_MASS_G,
    MIN_PLAN_MASS_G,
    PLAN_KCAL_TOLERANCE,
    PLAN_SCALE_MAX,
    PLAN_SCALE_MIN,
)
from app.core.nutrition import scale_nutrients, sum_nutrients
from app.core.schemas import FoodRef, Nutrients
from app.core.scoring import Targets

MealName = Literal["breakfast", "lunch", "dinner", "snack"]
PlanStatus = Literal["generated", "needs_review", "fallback"]


class FoodLike(Protocol):
    @property
    def ref(self) -> FoodRef: ...

    @property
    def category(self) -> str: ...

    @property
    def per_100g(self) -> dict[str, float | None]: ...


class DietConstraints(BaseModel):
    diet_pattern: Literal["omnivore", "vegetarian", "vegan", "eggetarian", "pescatarian"] = (
        "omnivore"
    )
    allergies: list[str] = Field(default_factory=list, max_length=20)
    dislikes: list[str] = Field(default_factory=list, max_length=20)


class PlannedMeal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: MealName
    food_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=MAX_PLAN_ITEMS)


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meals: list[PlannedMeal] = Field(min_length=1, max_length=4)


class PlanItemOut(BaseModel):
    food_id: int
    name: str
    mass_g: float
    nutrients: Nutrients
    source: str
    source_ref: str
    physical_state: str
    reason: str = ""


class PlanMealOut(BaseModel):
    name: MealName
    items: list[PlanItemOut]
    totals: Nutrients


class PlanResult(BaseModel):
    summary: str = ""
    meals: list[PlanMealOut]
    totals: Nutrients
    coverage: float = Field(ge=0, le=1)
    issues: list[str] = []
    status: PlanStatus = "generated"


_NON_VEG_WORDS = (
    "chicken",
    "mutton",
    "beef",
    "pork",
    "lamb",
    "goat",
    "fish",
    "prawn",
    "shrimp",
    "crab",
    "meat",
)
_DAIRY_WORDS = ("milk", "curd", "dahi", "paneer", "ghee", "butter", "cheese", "cream", "yogurt")
_EGG_WORDS = ("egg",)
_GLUTEN_WORDS = ("wheat", "atta", "bread", "maida", "semolina", "ravva", "suji", "dosa", "chapati")
_NUT_WORDS = ("peanut", "almond", "cashew", "pistachio", "walnut", "nut")
_SOY_WORDS = ("soy", "soya", "tofu")
_SESAME_WORDS = ("sesame", "til", "tahini")
_SHELLFISH_WORDS = ("prawn", "shrimp", "crab", "lobster", "shellfish")


def _name(record: FoodLike) -> str:
    return record.ref.name.casefold()


def _is_non_veg(record: FoodLike) -> bool:
    name = _name(record)
    return record.category == "meat" or any(word in name for word in _NON_VEG_WORDS)


def _is_egg(record: FoodLike) -> bool:
    return any(word in _name(record) for word in _EGG_WORDS)


def _is_dairy(record: FoodLike) -> bool:
    return record.category == "dairy" or any(word in _name(record) for word in _DAIRY_WORDS)


def _is_fish(record: FoodLike) -> bool:
    name = _name(record)
    return any(word in name for word in ("fish", "prawn", "shrimp", "crab"))


def _allergens(record: FoodLike) -> set[str]:
    name = _name(record)
    tags: set[str] = set()
    if _is_dairy(record):
        tags.add("dairy")
    if _is_egg(record):
        tags.add("egg")
    if _is_fish(record):
        tags.add("fish")
    if any(word in name for word in _SHELLFISH_WORDS):
        tags.add("shellfish")
    if any(word in name for word in _GLUTEN_WORDS):
        tags.add("gluten")
    if any(word in name for word in _NUT_WORDS):
        tags.add("nuts")
    if any(word in name for word in _SOY_WORDS):
        tags.add("soy")
    if any(word in name for word in _SESAME_WORDS):
        tags.add("sesame")
    return tags


def is_allowed(record: FoodLike, constraints: DietConstraints) -> bool:
    name = _name(record)
    if any(word and word in name for word in (d.casefold() for d in constraints.dislikes)):
        return False
    if _allergens(record) & {item.casefold() for item in constraints.allergies}:
        return False
    diet = constraints.diet_pattern
    if diet == "vegan" and (_is_dairy(record) or _is_egg(record) or _is_non_veg(record)):
        return False
    if diet == "vegetarian" and (_is_egg(record) or _is_non_veg(record)):
        return False
    if diet == "eggetarian" and _is_non_veg(record):
        return False
    if diet == "pescatarian" and _is_non_veg(record) and not _is_fish(record):
        return False
    return True


def plan_candidates(
    records: Sequence[FoodLike], constraints: DietConstraints
) -> dict[int, FoodLike]:
    eligible = (
        (record.ref.food_id, record)
        for record in records
        if is_allowed(record, constraints) and record.per_100g.get("kcal") is not None
    )
    return dict(islice(eligible, MAX_PLAN_CANDIDATES))


def candidate_payload(records: Iterable[FoodLike]) -> list[dict[str, object]]:
    return [
        {
            "food_id": record.ref.food_id,
            "name": record.ref.name,
            "category": record.category,
            "state": record.ref.physical_state,
            "per_100g": {
                code: round(value, 1) if value is not None else None
                for code, value in record.per_100g.items()
            },
        }
        for record in records
    ]


def _item(record: FoodLike, mass_g: float, reason: str) -> PlanItemOut:
    mass_g = round(mass_g, 1)
    return PlanItemOut(
        food_id=record.ref.food_id,
        name=record.ref.name,
        mass_g=mass_g,
        nutrients=Nutrients.model_validate(scale_nutrients(record.per_100g, mass_g)),
        source=record.ref.source,
        source_ref=record.ref.source_ref,
        physical_state=record.ref.physical_state,
        reason=reason,
    )


def _meal(name: MealName, items: list[PlanItemOut]) -> PlanMealOut:
    totals = sum_nutrients([item.nutrients.model_dump() for item in items])
    return PlanMealOut(name=name, items=items, totals=Nutrients.model_validate(totals))


def _coverage(items: list[PlanItemOut]) -> float:
    if not items:
        return 0.0
    present = sum(
        1 for item in items for value in item.nutrients.model_dump().values() if value is not None
    )
    return round(present / (len(items) * 5), 2)


def _finalize(
    meals: list[PlanMealOut], targets: Targets, summary: str, issues: list[str], status: PlanStatus
) -> PlanResult:
    totals = sum_nutrients([meal.totals.model_dump() for meal in meals])
    kcal = totals.get("kcal")
    if kcal is None:
        issues.append("The plan could not be costed because no selected food reports energy.")
        status = "needs_review"
    elif abs(kcal - targets.kcal) / targets.kcal > PLAN_KCAL_TOLERANCE:
        issues.append(
            f"Plan energy is {kcal:.0f} kcal against a {targets.kcal:.0f} kcal target; "
            "adjust portions before following it."
        )
        status = "needs_review"
    all_items = [item for meal in meals for item in meal.items]
    return PlanResult(
        summary=summary,
        meals=meals,
        totals=Nutrients.model_validate(totals),
        coverage=_coverage(all_items),
        issues=issues,
        status=status,
    )


def validate_plan(
    draft: PlanDraft,
    records: dict[int, FoodLike],
    constraints: DietConstraints,
    targets: Targets,
) -> PlanResult:
    """Map a model draft onto database rows; unknown or forbidden items are dropped."""
    issues: list[str] = []
    meals: list[PlanMealOut] = []
    for planned in draft.meals:
        items: list[PlanItemOut] = []
        for food_id in dict.fromkeys(planned.food_ids):
            record = records.get(food_id)
            if record is None:
                issues.append(f"Food {food_id} was outside the candidate list and was dropped.")
                continue
            if not is_allowed(record, constraints):
                issues.append(f"{record.ref.name} conflicts with the diet profile and was dropped.")
                continue
            items.append(
                _item(record, _mass_for(record.ref.name), "Selected from the food database.")
            )
        if items:
            meals.append(_meal(planned.name, items))
    if not meals:
        issues.append("No valid meal survived validation.")
        return PlanResult(
            summary="",
            meals=[],
            totals=Nutrients(),
            coverage=0.0,
            issues=issues,
            status="needs_review",
        )
    scaled = _scale_portions(meals, records, targets)
    return _finalize(
        scaled,
        targets,
        "A one-day plan selected from the bundled food database.",
        issues,
        "needs_review" if issues else "generated",
    )


_BASE_MASS = {
    "idli": 120.0,
    "dosa": 100.0,
    "upma": 150.0,
    "poha": 150.0,
    "rice": 180.0,
    "dal": 150.0,
    "sambar": 150.0,
    "rasam": 150.0,
    "curry": 120.0,
    "chapati": 60.0,
    "paneer": 100.0,
    "chicken": 120.0,
    "curd": 100.0,
    "milk": 200.0,
    "banana": 100.0,
    "apple": 150.0,
}


def _mass_for(name: str) -> float:
    lowered = name.casefold()
    for keyword, mass in _BASE_MASS.items():
        if keyword in lowered:
            return mass
    return 100.0


def _scale_portions(
    meals: list[PlanMealOut], records: dict[int, FoodLike], targets: Targets
) -> list[PlanMealOut]:
    base = sum_nutrients([meal.totals.model_dump() for meal in meals])
    factor = targets.kcal / (base.get("kcal") or targets.kcal)
    factor = max(PLAN_SCALE_MIN, min(PLAN_SCALE_MAX, factor))
    return [
        _meal(
            meal.name,
            [
                _item(
                    records[item.food_id],
                    max(MIN_PLAN_MASS_G, min(MAX_PLAN_MASS_G, item.mass_g * factor)),
                    item.reason,
                )
                for item in meal.items
            ],
        )
        for meal in meals
    ]


def _pick(
    records: Sequence[FoodLike], constraints: DietConstraints, keywords: list[str]
) -> FoodLike | None:
    for keyword in keywords:
        for record in records:
            if keyword.casefold() in record.ref.name.casefold() and is_allowed(record, constraints):
                return record
    return None


_TEMPLATE: dict[MealName, list[list[str]]] = {
    "breakfast": [["idli", "dosa", "upma", "poha"], ["milk", "curd"], ["banana", "apple"]],
    "lunch": [["rice, cooked", "chapati"], ["dal, cooked", "sambar"], ["curry"], ["curd"]],
    "dinner": [["chapati", "dosa"], ["paneer", "chicken", "dal"], ["curry", "vegetable"]],
    "snack": [["banana", "apple"], ["curd", "milk"]],
}


def build_fallback_plan(
    records: Sequence[FoodLike],
    constraints: DietConstraints,
    targets: Targets,
) -> PlanResult:
    """Deterministic plan from the knowledge base, used offline or after a model failure."""
    meals: list[PlanMealOut] = []
    for name, groups in _TEMPLATE.items():
        items: list[PlanItemOut] = []
        seen: set[int] = set()
        for group in groups:
            record = _pick(records, constraints, group)
            if record is None or record.ref.food_id in seen:
                continue
            seen.add(record.ref.food_id)
            items.append(
                _item(record, _mass_for(record.ref.name), "Chosen from the food database.")
            )
        if items:
            meals.append(_meal(name, items))
    if not meals:
        return PlanResult(
            summary="No foods satisfy the current diet profile.",
            meals=[],
            totals=Nutrients(),
            coverage=0.0,
            issues=["The bundled database does not have enough matching foods for this profile."],
            status="needs_review",
        )

    by_id = {record.ref.food_id: record for record in records}
    return _finalize(
        _scale_portions(meals, by_id, targets),
        targets,
        "A one-day plan built from foods available in the bundled database.",
        [],
        "fallback",
    )
