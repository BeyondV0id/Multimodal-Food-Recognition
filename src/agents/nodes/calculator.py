"""Calculator node (legacy dict-state adapter).

Pure ``app.core.nutrition.scale_nutrients`` arithmetic per component plus
meal totals. A component without an estimated mass gets all-None nutrients
(NULL means not reported — never a fabricated 100 g default).
"""

from __future__ import annotations

from typing import Any

from app.core.constants import NUTRIENT_CODES
from app.core.nutrition import scale_nutrients, sum_nutrients


def calculate(state: dict[str, Any]) -> dict[str, Any]:
    nutrients: dict[str, Any] = {}
    for component in state.get("components", []):
        ordinal = str(component["ord"])
        match = (state.get("matches") or {}).get(ordinal, {})
        mass = (state.get("portions") or {}).get(ordinal, {}).get("mass_g")
        if mass is None:
            mass = component.get("mass_g")
        if mass is None:
            scaled = {code: None for code in NUTRIENT_CODES}
        else:
            scaled = scale_nutrients(match.get("per_100g", {}), float(mass))
        component["nutrients"] = scaled
        for code in NUTRIENT_CODES:
            component[code] = scaled.get(code)
        nutrients[ordinal] = scaled
    components = state.get("components", [])
    meal_totals = sum_nutrients([c.get("nutrients", {}) for c in components])
    state["nutrients"] = nutrients
    state["meal_totals"] = meal_totals
    return {"nutrients": nutrients, "meal_totals": meal_totals, "components": components}
