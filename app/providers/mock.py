"""Deterministic schema-validated demo perception keyed by original photo bytes."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.core.constants import MOCK_MODEL
from app.core.perception import Decomposition, NutrientEstimates, PhysicalState, Verification
from app.providers.base import CallMeta, Output, SchemaViolation

FIXTURES = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "decompositions.json"


def _sample(index: int) -> dict[str, Any]:
    sides: tuple[tuple[str, PhysicalState], ...] = (
        ("dal", "gravy"),
        ("sambar", "gravy"),
        ("dal", "gravy"),
        ("vegetable_biryani", "cooked"),
    )
    side, state = sides[index % len(sides)]
    return {
        "components": [
            {
                "label": "steamed_rice",
                "bbox_norm": [0.13, 0.30, 0.49, 0.76],
                "relative_size": "medium",
                "physical_state": "cooked",
                "is_container": False,
                "occlusion": 0.05,
            },
            {
                "label": side,
                "bbox_norm": [0.48, 0.17, 0.78, 0.44],
                "relative_size": "medium",
                "physical_state": state,
                "is_container": False,
                "occlusion": 0.1,
                "is_composite": True,
            },
            {
                "label": "chapati",
                "bbox_norm": [0.5, 0.51, 0.80, 0.78],
                "relative_size": "medium",
                "physical_state": "cooked",
                "is_container": False,
                "occlusion": 0.1,
            },
            {
                "label": "unidentified_side_dish",
                "bbox_norm": [0.78, 0.38, 0.89, 0.54],
                "relative_size": "small",
                "physical_state": "gravy",
                "is_container": False,
                "occlusion": 0.4,
            },
            {
                "label": "dinner_plate",
                "bbox_norm": [0.06, 0.06, 0.94, 0.94],
                "relative_size": "xl",
                "physical_state": "mixed",
                "is_container": True,
                "role": "container",
                "occlusion": 0.0,
            },
        ],
        "scene_complexity": "mixed",
        "image_usability": 0.8,
    }


_MOCK_NUTRIENTS: dict[str, dict[str, float]] = {
    "steamed_rice": {
        "weight_g": 150.0,
        "kcal": 195.0,
        "protein_g": 4.0,
        "carb_g": 42.0,
        "fat_g": 0.6,
        "fibre_g": 0.6,
    },
    "dal": {
        "weight_g": 120.0,
        "kcal": 140.0,
        "protein_g": 8.0,
        "carb_g": 18.0,
        "fat_g": 3.5,
        "fibre_g": 4.0,
    },
    "sambar": {
        "weight_g": 120.0,
        "kcal": 110.0,
        "protein_g": 5.0,
        "carb_g": 15.0,
        "fat_g": 3.0,
        "fibre_g": 3.5,
    },
    "chapati": {
        "weight_g": 45.0,
        "kcal": 135.0,
        "protein_g": 3.5,
        "carb_g": 22.0,
        "fat_g": 2.5,
        "fibre_g": 2.0,
    },
    "vegetable_biryani": {
        "weight_g": 200.0,
        "kcal": 320.0,
        "protein_g": 7.0,
        "carb_g": 52.0,
        "fat_g": 9.0,
        "fibre_g": 3.0,
    },
    "unidentified_side_dish": {
        "weight_g": 60.0,
        "kcal": 80.0,
        "protein_g": 3.0,
        "carb_g": 8.0,
        "fat_g": 4.0,
        "fibre_g": 1.5,
    },
}


def _estimate(label: str) -> dict[str, Any]:
    known = _MOCK_NUTRIENTS.get(label)
    if known is not None:
        return {"label": label, **known}
    digest = int(hashlib.sha256(label.encode()).hexdigest()[:8], 16)
    weight = 80.0 + (digest % 140)
    return {
        "label": label,
        "weight_g": weight,
        "kcal": round(weight * (0.9 + (digest % 100) / 100.0), 1),
        "protein_g": round(weight * 0.05, 1),
        "carb_g": round(weight * 0.15, 1),
        "fat_g": round(weight * 0.04, 1),
        "fibre_g": round(weight * 0.02, 1),
    }


class MockProvider:
    name = "mock"
    model = MOCK_MODEL

    def __init__(self, image_sha256: str | None = None) -> None:
        self.image_sha256 = image_sha256
        self.calls: list[CallMeta] = []
        self.request_budget: int | None = None

    def structured(
        self,
        *,
        images: list[bytes],
        system: str,
        user: str,
        schema: type[Output],
        agent: str,
        temperature: float,
        max_output_tokens: int,
        seed: int = 7,
    ) -> Output:
        if schema is Decomposition:
            digest = self.image_sha256 or hashlib.sha256(images[0]).hexdigest()
            entries = json.loads(FIXTURES.read_text("utf-8")) if FIXTURES.is_file() else {}
            result = entries.get(digest) or _sample(int(digest[:8], 16))
        elif schema is NutrientEstimates:
            labels = list(dict.fromkeys(re.findall(r'"label"\s*:\s*"([^"]+)"', user))) or [
                "steamed_rice",
                "dal",
                "chapati",
            ]
            result = {"ingredients": [_estimate(label) for label in labels]}
        elif schema is Verification:
            expected = user.splitlines()[0].removeprefix("Previous label: ")
            result = {"label": expected, "confidence": "medium", "cooking_method": "unknown"}
        else:
            raise SchemaViolation(
                f"Mock does not support the {schema.__name__} schema.", self.calls
            )
        parsed = schema.model_validate(result, strict=True)
        self.calls.append(CallMeta(self.name, self.model, agent, latency_ms=0))
        return parsed
