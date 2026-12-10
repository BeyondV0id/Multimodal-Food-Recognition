"""Validated visual evidence and geometry shared by all vision providers."""

from __future__ import annotations

from io import BytesIO
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import CROP_MAX_SIDE, CROP_PADDING, DUPLICATE_BBOX_IOU, MAX_COMPONENTS

PhysicalState = Literal["raw", "cooked", "fried", "gravy", "liquid", "mixed"]
Box = tuple[float, float, float, float]
Coordinate = Annotated[float, Field(allow_inf_nan=False)]


class VisionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class PerceivedComponent(VisionEvidence):
    @field_validator("bbox_norm", mode="before")
    @classmethod
    def _normalize_bbox(cls, value: object) -> object:
        """Accept nested boxes and 0–1000/0–100 scaled coordinates.

        Some VLMs (observed: Gemini flash-lite on a thali photo) emit
        ``[[x0, y0, x1, y1]]`` and pixel-style coordinates in 0–1000
        despite the normalized prompt. Unwrap and rescale here, at the
        schema boundary, instead of rejecting the whole decomposition.
        """
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
            value = value[0]
        if isinstance(value, (list, tuple)) and len(value) == 4:
            try:
                numbers = [float(v) for v in value]
            except (TypeError, ValueError):
                return value
            peak = max(numbers)
            if peak > 10:
                numbers = [n / 1000.0 for n in numbers]
            elif peak > 1:
                numbers = [n / 100.0 for n in numbers]
            return numbers
        return value

    label: str = Field(min_length=1, max_length=100)
    local_name: str | None = Field(default=None, max_length=100)
    bbox_norm: list[Coordinate] = Field(min_length=4, max_length=4)
    relative_size: Literal["tiny", "small", "medium", "large", "xl"]
    physical_state: PhysicalState
    is_container: bool
    role: Literal["food", "scale_reference", "container"] | None = None
    occlusion: float = Field(ge=0, le=1)
    is_composite: bool = False
    ingredients: list[str] = Field(default_factory=list, max_length=12)
    notes: str | None = Field(default=None, max_length=160)


class Decomposition(VisionEvidence):
    components: list[PerceivedComponent] = Field(max_length=MAX_COMPONENTS)
    scene_complexity: Literal["simple", "mixed", "cluttered"]
    image_usability: float = Field(ge=0, le=1)
    reason: str | None = None


class IngredientEstimate(VisionEvidence):
    """Direct per-ingredient nutrient estimate (Wang et al. 2026, Task 2)."""

    label: str = Field(min_length=1, max_length=100)
    weight_g: float = Field(gt=0, le=3000, allow_inf_nan=False)
    kcal: float = Field(ge=0, allow_inf_nan=False)
    protein_g: float = Field(ge=0, allow_inf_nan=False)
    carb_g: float = Field(ge=0, allow_inf_nan=False)
    fat_g: float = Field(ge=0, allow_inf_nan=False)
    fibre_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class NutrientEstimates(VisionEvidence):
    ingredients: list[IngredientEstimate] = Field(max_length=MAX_COMPONENTS)


class Verification(VisionEvidence):
    label: str = Field(min_length=1, max_length=100)
    confidence: Literal["low", "medium", "high"]
    cooking_method: Literal[
        "raw", "steamed", "boiled", "fried", "gravy", "baked", "mixed", "unknown"
    ]
    mixed: bool = False
    note: str | None = Field(default=None, max_length=160)


def box_of(component: PerceivedComponent) -> Box:
    x0, y0, x1, y1 = component.bbox_norm
    return x0, y0, x1, y1


def box_area(box: Box) -> float:
    x0, y0, x1, y1 = box
    return (x1 - x0) * (y1 - y0)


def iou(a: Box, b: Box) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    union = box_area(a) + box_area(b) - intersection
    return intersection / union if union > 0 else 0.0


def label_key(label: str) -> str:
    return " ".join(label.casefold().replace("_", " ").replace("-", " ").split())


def clean_components(
    decomposition: Decomposition,
) -> tuple[list[PerceivedComponent], list[PerceivedComponent]]:
    foods: list[PerceivedComponent] = []
    anchors: list[PerceivedComponent] = []
    for component in decomposition.components:
        bbox = [max(0.0, min(1.0, xy)) for xy in component.bbox_norm]
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            continue
        candidate = component.model_copy(update={"bbox_norm": bbox})
        if candidate.is_container or candidate.role in ("scale_reference", "container"):
            anchors.append(candidate)
            continue
        if any(
            label_key(existing.label) == label_key(candidate.label)
            and iou(box_of(existing), box_of(candidate)) >= DUPLICATE_BBOX_IOU
            for existing in foods
        ):
            continue
        foods.append(candidate)
    return sorted(foods, key=lambda item: -box_area(box_of(item))), anchors


def crop_image(data: bytes, box: Box) -> bytes:
    with Image.open(BytesIO(data)) as image:
        x0, y0, x1, y1 = box
        padding_x = max(1, round((x1 - x0) * image.width * CROP_PADDING))
        padding_y = max(1, round((y1 - y0) * image.height * CROP_PADDING))
        region = image.crop(
            (
                max(0, int(x0 * image.width) - padding_x),
                max(0, int(y0 * image.height) - padding_y),
                min(image.width, round(x1 * image.width) + padding_x),
                min(image.height, round(y1 * image.height) + padding_y),
            )
        )
        region.thumbnail((CROP_MAX_SIDE, CROP_MAX_SIDE), Image.Resampling.LANCZOS)
        out = BytesIO()
        region.save(out, format="JPEG", quality=91)
        return out.getvalue()
