"""Clarifier node (legacy dict-state adapter).

Builds candidate questions for low-confidence or unmatched components and
ranks them with ``app.core.clarify.rank_questions``. Info gain is the
component's share of total plate mass (an eligibility proxy — the full
expected-error-reduction ranking lives in the grounded assessor); the ask
threshold is the shared ``TAU_ASK`` constant, not a local magic number.
"""

from __future__ import annotations

from typing import Any

from app.core.clarify import rank_questions
from app.core.constants import MAX_QUESTIONS_PER_ROUND, TAU_ASK


def clarify(state: dict[str, Any]) -> dict[str, Any]:
    components = state.get("components", [])
    total_mass = sum(float(c.get("mass_g") or 0.0) for c in components)
    candidates: list[dict[str, Any]] = []
    for component in components:
        confidence = component.get("confidence")
        unmatched = component.get("food") is None and "food" in component
        if confidence is not None and confidence >= TAU_ASK and not unmatched:
            continue
        mass_share = (float(component.get("mass_g") or 0.0) / total_mass) if total_mass else 0.0
        candidates.append(
            {
                "id": f"identity_{component['ord']}",
                "component_ord": component["ord"],
                "kind": "free_text" if unmatched else "confirm_identity",
                "prompt": (
                    f"What is the item labeled {component.get('display_label', component['label'])}?"
                    if unmatched
                    else f"Is the {component.get('display_label', component['label'])} correct?"
                ),
                "options": [],
                "allow_free_text": True,
                "info_gain": mass_share,
            }
        )
    targets = [dict(q) for q in rank_questions(candidates, k=MAX_QUESTIONS_PER_ROUND)]
    return {"questions": targets}
