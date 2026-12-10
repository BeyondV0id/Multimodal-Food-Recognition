"""Direct estimator node (legacy dict-state adapter, Wang et al. 2026).

Runs the paper's Task-2 prompt against the provider: given the recognized
ingredient labels (or ``state["ingredients"]`` / ground-truth labels), the
VLM directly estimates weight and nutrients per ingredient. Estimates are
mapped back onto components with the same ``match_estimate`` used by the
real pipeline (``app.agents.nodes.estimate``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agents.nodes.estimate import match_estimate
from app.config import Settings
from app.core.constants import MAX_ESTIMATE_TOKENS, PERCEPTION_TEMPERATURE
from app.core.intake import prepare_image
from app.core.perception import IngredientEstimate, NutrientEstimates
from app.prompts.registry import render_prompt
from app.providers.mock import MockProvider


def _view_bytes(state: dict[str, Any]) -> list[bytes]:
    views = state.get("images_bytes") or state.get("image_bytes_list")
    if views:
        return [bytes(v) for v in views]
    single = state.get("image_bytes")
    if isinstance(single, (bytes, bytearray)) and single:
        return [bytes(single)]
    paths = state.get("image_paths") or ([state["image_path"]] if state.get("image_path") else [])
    data = [Path(p).read_bytes() for p in paths if Path(p).is_file()]
    if data:
        return data
    raise ValueError(
        "estimate_nutrients requires state['image_bytes'], state['images_bytes'], "
        "or readable state['image_path(s)']"
    )


def estimate_nutrients(state: dict[str, Any], provider: Any = None) -> dict[str, Any]:
    settings = state.get("settings") or Settings()
    prepared = [prepare_image(data, settings) for data in _view_bytes(state)]
    vision_provider = provider or state.get("provider") or MockProvider(prepared[0].sha256)
    if isinstance(vision_provider, str):
        if vision_provider != "mock":
            raise ValueError("pass a provider object or 'mock' as the provider name")
        vision_provider = MockProvider(prepared[0].sha256)
    labels = state.get("ingredients") or [c["label"] for c in state.get("components", [])]
    if not labels:
        raise ValueError("estimate_nutrients requires recognized labels or state['ingredients']")
    labeled = bool(state.get("ground_truth_labels"))
    if labeled:
        labels = list(state["ground_truth_labels"])
    system, user = render_prompt(
        "estimate",
        ingredients=[{"label": str(label)} for label in labels],
        labeled=labeled,
        context=str(state.get("context") or ""),
    )
    response = vision_provider.structured(
        images=[view.data for view in prepared],
        system=system,
        user=user,
        schema=NutrientEstimates,
        agent="estimate",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_ESTIMATE_TOKENS,
    )
    estimates: list[IngredientEstimate] = list(response.ingredients)
    mapped: dict[str, Any] = {}
    for component in state.get("components", []):
        estimate = match_estimate(str(component["label"]), estimates)
        if estimate is None:
            continue
        mapped[str(component["ord"])] = estimate.model_dump()
        component["mass_g"] = estimate.weight_g
        component["nutrients"] = estimate.model_dump(exclude={"label"})
    return {
        "estimates": [estimate.model_dump() for estimate in estimates],
        "nutrients": mapped,
        "components": state.get("components", []),
    }
