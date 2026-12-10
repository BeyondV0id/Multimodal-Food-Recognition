from __future__ import annotations

from app.core.constants import MEAL_MAX_KCAL, MEAL_MAX_MASS_G, MEAL_MIN_MASS_G
from app.core.critic import macro_mass_issue, meal_issue, nutrient_issue
from app.core.schemas import ComponentResult, Nutrients


def _result(mass_g: float | None, kcal: float | None) -> ComponentResult:
    return ComponentResult(
        ord=0,
        label="rice",
        display_label="Rice",
        bbox_norm=(0.1, 0.1, 0.5, 0.5),
        mass_g=mass_g,
        nutrients=Nutrients(kcal=kcal),
        confidence=0.8,
        confidence_band="high",
    )


def test_nutrient_and_macro_mass_checks() -> None:
    assert nutrient_issue(130.0, 2.7, 28.2, 0.3) is False
    assert nutrient_issue(500.0, 2.7, 28.2, 0.3) is True
    assert nutrient_issue(None, 2.7, 28.2, 0.3) is False

    assert macro_mass_issue(100.0, 10.0, 20.0, 5.0) is False
    assert macro_mass_issue(100.0, 50.0, 50.0, 30.0) is True
    assert macro_mass_issue(None, 50.0, 50.0, 30.0) is False


def test_meal_issue_checks_mass_and_energy_bounds() -> None:
    assert meal_issue([]) is None
    assert meal_issue([_result(250.0, 350.0)]) is None
    assert meal_issue([_result(MEAL_MIN_MASS_G - 5.0, 30.0)]) is not None
    assert meal_issue([_result(MEAL_MAX_MASS_G + 100.0, 1500.0)]) is not None
    assert meal_issue([_result(1200.0, MEAL_MAX_KCAL + 100.0)]) is not None
