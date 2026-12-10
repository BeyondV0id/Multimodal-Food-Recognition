"""Portion node (legacy dict-state adapter).

Delegates geometry to ``app.core.portion.estimate_portion`` /
``find_anchor`` using the component evidence from perception, the matched
``FoodRecord`` (looked up by food_id when a connection is supplied), and
``state["image_info"] = {"width": ..., "height": ...}``. No fixed masses.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.perception import PerceivedComponent
from app.core.portion import estimate_portion, find_anchor
from app.core.schemas import ImageInfo
from app.rag.retriever import KnowledgeBase


def _evidence(component: dict[str, Any]) -> PerceivedComponent:
    return PerceivedComponent.model_validate(
        {
            "label": component["label"],
            "local_name": component.get("local_name"),
            "bbox_norm": component.get("bbox_norm", [0.0, 0.0, 1.0, 1.0]),
            "relative_size": component.get("relative_size", "medium"),
            "physical_state": component.get("physical_state", "mixed"),
            "is_container": bool(component.get("is_container", False)),
            "role": component.get("role"),
            "occlusion": float(component.get("occlusion") or 0.0),
            "is_composite": bool(component.get("is_composite", False)),
            "ingredients": component.get("ingredients", []),
            "notes": component.get("notes"),
        }
    )


def estimate_portions(
    state: dict[str, Any], conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    info_raw = state.get("image_info")
    if not isinstance(info_raw, dict) or "width" not in info_raw or "height" not in info_raw:
        raise ValueError("estimate_portions requires state['image_info'] with width/height")
    image_info = ImageInfo.model_validate(
        {"width": info_raw["width"], "height": info_raw["height"], "quality": state.get("quality", 0.0)}
    )
    anchors = [
        PerceivedComponent.model_validate(anchor)
        for anchor in state.get("anchors", [])
        if isinstance(anchor, dict)
    ]
    anchor = find_anchor(anchors, image_info, state.get("context"))
    connection = conn or state.get("conn")
    kb = KnowledgeBase(connection) if connection is not None else None
    portions: dict[str, Any] = {}
    for component in state.get("components", []):
        ordinal = str(component["ord"])
        match = (state.get("matches") or {}).get(ordinal, {})
        food = kb.get(int(match["food_id"])) if kb is not None and match.get("food_id") else None
        user_mass = component.get("user_mass_g") or component.get("mass_override_g")
        estimate = estimate_portion(
            _evidence(component), food, image_info, anchor, user_mass=user_mass
        )
        portions[ordinal] = {
            "mass_g": estimate.grams,
            "mass_ci_low": estimate.interval.low,
            "mass_ci_high": estimate.interval.high,
            "method": estimate.detail.method,
            "anchor": estimate.detail.anchor,
        }
        component["mass_g"] = estimate.grams
        component["mass_ci_low"] = estimate.interval.low
        component["mass_ci_high"] = estimate.interval.high
        component["portion_method"] = estimate.detail.method
    return {"portions": portions, "components": state.get("components", [])}
