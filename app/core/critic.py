"""Check computed components for implausible geometry or source values."""

from app.core.constants import (
    MACRO_ENERGY_TOLERANCE,
    MACRO_MASS_TOLERANCE,
    MEAL_MAX_KCAL,
    MEAL_MAX_MASS_G,
    MEAL_MIN_MASS_G,
)
from app.core.schemas import ComponentResult


def nutrient_issue(
    kcal: float | None, protein: float | None, carb: float | None, fat: float | None
) -> bool:
    if kcal is None or protein is None or carb is None or fat is None or kcal <= 0:
        return False
    estimated_energy = 4 * protein + 4 * carb + 9 * fat
    return abs(estimated_energy - kcal) / kcal > MACRO_ENERGY_TOLERANCE


def macro_mass_issue(
    mass_g: float | None, protein: float | None, carb: float | None, fat: float | None
) -> bool:
    if mass_g is None or mass_g <= 0:
        return False
    macro_sum = sum(v for v in (protein, carb, fat) if v is not None)
    return macro_sum > MACRO_MASS_TOLERANCE * mass_g


def meal_issue(components: list[ComponentResult]) -> str | None:
    if not components:
        return None
    mass = sum(component.mass_g for component in components if component.mass_g is not None)
    if mass < MEAL_MIN_MASS_G or mass > MEAL_MAX_MASS_G:
        return "The estimated total mass is unusual for one plate. Check portions before using the report."
    kcal = sum(
        component.nutrients.kcal for component in components if component.nutrients.kcal is not None
    )
    if kcal > MEAL_MAX_KCAL:
        return (
            "The estimated meal energy exceeds a typical single-plate range. "
            "Check portions before using the report."
        )
    return None
