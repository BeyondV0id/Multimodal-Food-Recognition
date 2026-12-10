"""Perception node (legacy dict-state adapter).

Runs the real perception contract (``app.core.perception``) through a
vision provider: ``state["provider"]`` if given, else the deterministic
mock provider. Requires ``state["image_bytes"]`` or a readable
``state["image_path"]`` — there is no fabricated fallback decomposition.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.core.constants import MAX_PERCEPTION_TOKENS, PERCEPTION_TEMPERATURE
from app.core.intake import prepare_image
from app.core.perception import Decomposition, clean_components, label_key
from app.prompts.registry import render_prompt
from app.providers.mock import MockProvider


def _image_bytes(state: dict[str, Any]) -> bytes:
    data = state.get("image_bytes")
    if isinstance(data, (bytes, bytearray)) and data:
        return bytes(data)
    path = state.get("image_path")
    if path and Path(path).is_file():
        return Path(path).read_bytes()
    raise ValueError(
        "perceive requires state['image_bytes'] or a readable state['image_path']"
    )


def perceive(
    state: dict[str, Any], provider: Any = None
) -> dict[str, Any]:
    """Decompose one image into components (no nutrients — see estimate node)."""
    prepared = prepare_image(_image_bytes(state), state.get("settings") or Settings())
    vision_provider = provider or state.get("provider") or MockProvider(prepared.sha256)
    if isinstance(vision_provider, str):
        if vision_provider != "mock":
            raise ValueError("pass a provider object or 'mock' as the provider name")
        vision_provider = MockProvider(prepared.sha256)
    system, user = render_prompt("perception", context=str(state.get("context") or ""))
    response = vision_provider.structured(
        images=[prepared.data],
        system=system,
        user=user,
        schema=Decomposition,
        agent="perception",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_PERCEPTION_TOKENS,
    )
    foods, anchors = clean_components(response)
    components = []
    for ordinal, food in enumerate(foods):
        component = food.model_dump()
        component.update(
            {
                "ord": ordinal,
                "display_label": food.label.replace("_", " ").title(),
                "label_key": label_key(food.label),
                "mass_g": None,
            }
        )
        components.append(component)
    return {
        "components": components,
        "anchors": [anchor.model_dump() for anchor in anchors],
        "scene_complexity": response.scene_complexity,
        "quality": prepared.info.quality,
        "quality_flags": list(prepared.info.quality_flags),
        "image_sha256": prepared.sha256,
    }
