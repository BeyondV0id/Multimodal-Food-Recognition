"""Critic node (legacy dict-state adapter).

Runs the deterministic checks in ``app.core.critic`` (macro-energy vs.
stated energy, macro mass vs. portion mass, meal mass/energy envelope)
over whatever matches/portions the state carries. Missing inputs skip the
corresponding check instead of inventing values.
"""

from __future__ import annotations

from typing import Any

from app.core.constants import MEAL_MAX_KCAL, MEAL_MAX_MASS_G, MEAL_MIN_MASS_G
from app.core.critic import macro_mass_issue, nutrient_issue


def critique(state: dict[str, Any]) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    total_mass = 0.0
    total_kcal = 0.0
    for component in state.get("components", []):
        ordinal = str(component["ord"])
        match = (state.get("matches") or {}).get(ordinal, {})
        per_100g = match.get("per_100g", {})
        nutrients = component.get("nutrients", {})
        mass = component.get("mass_g")
        if mass is not None:
            total_mass += float(mass)
        if nutrients.get("kcal") is not None:
            total_kcal += float(nutrients["kcal"])
        if nutrient_issue(
            per_100g.get("kcal"),
            per_100g.get("protein_g"),
            per_100g.get("carb_g"),
            per_100g.get("fat_g"),
        ):
            issues.append(
                {"component": component["ord"], "rule": "source_energy_macro_mismatch"}
            )
        if macro_mass_issue(
            mass, nutrients.get("protein_g"), nutrients.get("carb_g"), nutrients.get("fat_g")
        ):
            issues.append(
                {"component": component["ord"], "rule": "macro_mass_exceeds_portion_mass"}
            )
    if state.get("components"):
        if total_mass and (total_mass < MEAL_MIN_MASS_G or total_mass > MEAL_MAX_MASS_G):
            issues.append({"component": None, "rule": "meal_mass_out_of_envelope"})
        if total_kcal > MEAL_MAX_KCAL:
            issues.append({"component": None, "rule": "meal_energy_out_of_envelope"})
    return {"issues": issues}
