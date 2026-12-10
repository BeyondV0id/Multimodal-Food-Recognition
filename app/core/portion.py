"""Scale- and prior-based mass estimates derived from visible geometry."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.core.constants import (
    DEFAULT_PRIOR_MASS_G,
    MAX_PORTION_G,
    MIN_PORTION_G,
    PORTION_INTERVAL_Z,
    PORTION_PLAUSIBILITY_SCALE,
    PRIOR_SIGMA_LOG,
)
from app.core.perception import PerceivedComponent, box_area, box_of, label_key
from app.core.schemas import ImageInfo, MassRange, PortionDetail

if TYPE_CHECKING:
    from app.rag.retriever import FoodRecord

RELATIVE_MULTIPLIERS = {"tiny": 0.5, "small": 0.75, "medium": 1.0, "large": 1.4, "xl": 1.9}
ANCHORS = (
    ("fork", ("fork",), 19.0, 0.09),
    ("spoon", ("spoon",), 18.0, 0.12),
    ("palm", ("hand", "palm"), 8.5, 0.13),
    ("katori", ("katori",), 9.0, 0.13),
    ("plate", ("plate",), 26.0, 0.15),
    ("bowl", ("bowl",), 14.0, 0.18),
)


@dataclass(frozen=True)
class ScaleAnchor:
    name: str
    px_per_cm: float
    size_error: float


@dataclass(frozen=True)
class PortionEstimate:
    grams: float
    interval: MassRange
    detail: PortionDetail
    sigma_log: float
    plausibility: float


def find_anchor(
    anchors: list[PerceivedComponent], image: ImageInfo, context: str | None
) -> ScaleAnchor | None:
    context = (context or "").casefold()
    for name, words, assumed_cm, error in ANCHORS:
        for anchor in anchors:
            label = label_key(anchor.label).split()
            if not any(word in label for word in words):
                continue
            x0, y0, x1, y1 = box_of(anchor)
            if name == "palm":
                extent = min((x1 - x0) * image.width, (y1 - y0) * image.height)
            else:
                extent = max((x1 - x0) * image.width, (y1 - y0) * image.height)
            if extent < 0.05 * min(image.width, image.height):
                continue
            cm = assumed_cm
            if name == "plate" and "small plate" in context:
                cm = 19.0
            elif name == "bowl" and "small bowl" in context:
                cm = 9.0
            nearby = re.search(
                rf"\b(\d{{1,2}}(?:\.\d+)?)\s*cm\s+(?:(?:small|medium|large)\s+)?{name}\b",
                context,
            )
            if nearby is not None and 5 <= float(nearby[1]) <= 45:
                cm = float(nearby[1])
                error *= 0.6
            return ScaleAnchor(f"{name}_{cm:g}cm", extent / cm, error)
    return None


def estimate_portion(
    component: PerceivedComponent,
    food: FoodRecord | None,
    image: ImageInfo,
    anchor: ScaleAnchor | None,
    user_mass: float | None = None,
) -> PortionEstimate:
    if user_mass is not None:
        return PortionEstimate(
            user_mass,
            MassRange(low=user_mass, high=user_mass),
            PortionDetail(method="user_override"),
            0.0,
            1.0,
        )

    prior = (food.default_portion_g if food else None) or DEFAULT_PRIOR_MASS_G
    prior_mass = prior * RELATIVE_MULTIPLIERS[component.relative_size]
    model = food.portion_model if food else None
    sigma_log = PRIOR_SIGMA_LOG
    mass = prior_mass
    detail = PortionDetail(method="household_prior", features={"prior_g": prior_mass})
    if anchor and model and box_area(box_of(component)) < 0.95:
        area = box_area(box_of(component)) * image.width * image.height
        area = area * model.fill_factor / anchor.px_per_cm**2
        height = model.heap_k * math.sqrt(area)
        volume = area * height * model.shape_factor
        estimated_mass = volume * model.density_g_ml
        if food and food.edible_portion_pct < 100.0:
            estimated_mass *= food.edible_portion_pct / 100.0
        min_mass = max(
            MIN_PORTION_G, model.mass_min_g if model.mass_min_g is not None else MIN_PORTION_G
        )
        max_mass = min(
            MAX_PORTION_G, model.mass_max_g if model.mass_max_g is not None else MAX_PORTION_G
        )
        mass = min(max_mass, max(min_mass, estimated_mass))
        sigma_log = math.hypot(anchor.size_error, 0.18, 0.23, 0.12, component.occlusion * 0.3)
        detail = PortionDetail(
            method="anchor_area_volume",
            anchor=anchor.name,
            volume_ml=volume,
            density_g_ml=model.density_g_ml,
            features={
                "area_cm2": area,
                "heap_k": model.heap_k,
                "px_per_cm": anchor.px_per_cm,
                "fill_factor": model.fill_factor,
                "unbounded_mass_g": estimated_mass,
                "prior_g": prior_mass,
            },
        )
    mass = min(MAX_PORTION_G, max(MIN_PORTION_G, mass))
    factor = math.exp(PORTION_INTERVAL_Z * sigma_log)
    interval = MassRange(low=mass / factor, high=min(MAX_PORTION_G, mass * factor))
    plausibility = (
        math.exp(-abs(math.log(mass / prior_mass)) / PORTION_PLAUSIBILITY_SCALE)
        if detail.method == "anchor_area_volume"
        else 0.5
    )
    return PortionEstimate(mass, interval, detail, sigma_log, plausibility)
