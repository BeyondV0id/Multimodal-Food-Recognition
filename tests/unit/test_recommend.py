from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from app.core.recommend import (
    DietConstraints,
    PlanDraft,
    PlannedMeal,
    build_fallback_plan,
    is_allowed,
    validate_plan,
)
from app.core.schemas import FoodRef
from app.core.scoring import ProfileInputs, compute_targets


@dataclass(frozen=True)
class FakeFood:
    ref: FoodRef
    category: str
    per_100g: dict[str, float | None]


def food(food_id: int, name: str, category: str, kcal: float, protein: float) -> FakeFood:
    return FakeFood(
        ref=FoodRef(
            food_id=food_id,
            name=name,
            source="IFCT2017",
            source_ref=f"T{food_id}",
            physical_state="cooked",
        ),
        category=category,
        per_100g={
            "kcal": kcal,
            "protein_g": protein,
            "carb_g": 20.0,
            "fat_g": 5.0,
            "fibre_g": 2.0,
        },
    )


FOODS = [
    food(1, "Rice, cooked (white)", "cereal", 130, 2.7),
    food(2, "Dal, cooked (toor)", "pulse", 110, 7.0),
    food(3, "Paneer, full fat", "dairy", 290, 18.0),
    food(4, "Chicken curry", "meat", 180, 15.0),
    food(5, "Egg, boiled", "meat", 155, 13.0),
    food(6, "Banana", "fruit", 90, 1.0),
]


def targets():
    return compute_targets(
        ProfileInputs(
            sex="female",
            birth_year=1998,
            height_cm=165,
            weight_kg=60,
            activity_level="light",
            goal="maintain",
        )
    )


def test_vegan_filter_removes_dairy_egg_and_meat() -> None:
    constraints = DietConstraints(diet_pattern="vegan")
    allowed = {item.ref.name for item in FOODS if is_allowed(item, constraints)}
    assert allowed == {"Rice, cooked (white)", "Dal, cooked (toor)", "Banana"}


def test_allergy_filter_removes_dairy() -> None:
    constraints = DietConstraints(allergies=["dairy"])
    assert not is_allowed(FOODS[2], constraints)


def test_validation_recomputes_numbers_and_drops_unknown_ids() -> None:
    draft = PlanDraft(meals=[PlannedMeal(name="lunch", food_ids=[1, 999, 1])])
    result = validate_plan(
        draft, {item.ref.food_id: item for item in FOODS}, DietConstraints(), targets()
    )
    (item,) = result.meals[0].items
    assert item.nutrients.kcal == pytest.approx(130 * item.mass_g / 100)
    assert any("outside the candidate list" in issue for issue in result.issues)


@pytest.mark.parametrize("field", ["mass_g", "kcal", "summary"])
def test_draft_rejects_fields_beyond_meal_names_and_food_ids(field: str) -> None:
    draft = {"meals": [{"name": "lunch", "food_ids": [1], field: 100}]}
    with pytest.raises(ValidationError, match="extra_forbidden"):
        PlanDraft.model_validate(draft)


def test_fallback_plan_is_deterministic_and_costed() -> None:
    target = targets()
    first = build_fallback_plan(FOODS, DietConstraints(), target)
    second = build_fallback_plan(FOODS, DietConstraints(), target)
    assert first.model_dump() == second.model_dump()
    assert first.meals
    assert first.totals.kcal is not None
    ids = {item.food_id for meal in first.meals for item in meal.items}
    assert ids <= {item.ref.food_id for item in FOODS}
