from __future__ import annotations

from io import BytesIO

from PIL import Image

from app.core.constants import TIER_COMPLEX_COUNT, TIER_COMPLEX_QUALITY, TIER_SIMPLE_QUALITY
from app.core.perception import (
    Decomposition,
    PerceivedComponent,
    box_area,
    box_of,
    clean_components,
    crop_image,
    iou,
    label_key,
)
from app.core.router import choose_tier
from app.core.schemas import Tier


def _component(
    label: str = "steamed_rice",
    *,
    bbox: list[float] | None = None,
    is_container: bool = False,
    role: str | None = None,
) -> PerceivedComponent:
    return PerceivedComponent(
        label=label,
        bbox_norm=bbox or [0.1, 0.1, 0.5, 0.5],
        relative_size="medium",
        physical_state="cooked",
        is_container=is_container,
        role=role,  # type: ignore[arg-type]
        occlusion=0.0,
    )


def test_choose_tier_boundaries() -> None:
    single = [_component()]
    many = [_component(f"item_{i}") for i in range(TIER_COMPLEX_COUNT + 1)]

    assert choose_tier(TIER_SIMPLE_QUALITY, "simple", single) == Tier.T0
    assert choose_tier(TIER_SIMPLE_QUALITY, "simple", []) == Tier.T0
    assert choose_tier(TIER_SIMPLE_QUALITY - 0.01, "simple", single) == Tier.T1
    assert choose_tier(TIER_SIMPLE_QUALITY, "mixed", single) == Tier.T1
    assert choose_tier(TIER_SIMPLE_QUALITY, "simple", [_component("a"), _component("b")]) == Tier.T1
    assert choose_tier(TIER_COMPLEX_QUALITY - 0.01, "simple", single) == Tier.T2
    assert choose_tier(0.9, "cluttered", single) == Tier.T2
    assert choose_tier(0.9, "simple", many) == Tier.T2


def test_clean_components_clamps_deduplicates_and_separates_anchors() -> None:
    decomposition = Decomposition(
        components=[
            _component("steamed_rice", bbox=[-0.1, 0.2, 0.5, 0.6]),
            _component("Steamed Rice", bbox=[0.0, 0.2, 0.5, 0.6]),  # duplicate IoU == 1.0
            _component("zero_box", bbox=[0.3, 0.3, 0.3, 0.5]),  # zero width -> dropped
            _component("dal", bbox=[0.5, 0.5, 0.9, 0.9]),
            _component(
                "steel_plate",
                bbox=[0.05, 0.05, 0.95, 0.95],
                is_container=True,
                role="scale_reference",
            ),
        ],
        scene_complexity="mixed",
        image_usability=0.85,
    )
    foods, anchors = clean_components(decomposition)
    assert len(foods) == 2
    assert foods[0].label == "steamed_rice"  # largest area first (0.20 vs 0.16)
    assert foods[0].bbox_norm == [0.0, 0.2, 0.5, 0.6]
    assert len(anchors) == 1
    assert anchors[0].label == "steel_plate"


def test_geometry_helpers_and_crop_image() -> None:
    box_a = box_of(_component(bbox=[0.1, 0.1, 0.5, 0.5]))
    box_b = box_of(_component(bbox=[0.3, 0.1, 0.7, 0.5]))
    assert round(box_area(box_a), 4) == 0.16
    assert round(iou(box_a, box_b), 4) == round(0.08 / 0.24, 4)
    assert label_key("Steamed-White_Rice") == "steamed white rice"

    buf = BytesIO()
    Image.new("RGB", (600, 600), "#ffffff").save(buf, format="JPEG")
    cropped = crop_image(buf.getvalue(), box_a)
    with Image.open(BytesIO(cropped)) as img:
        assert img.width > 200 and img.height > 200
