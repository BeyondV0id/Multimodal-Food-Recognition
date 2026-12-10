from __future__ import annotations

from contextlib import closing

import pytest

from app.core.constants import MAX_PORTION_G, MIN_PORTION_G, PRIOR_SIGMA_LOG
from app.core.perception import PerceivedComponent
from app.core.portion import estimate_portion, find_anchor
from app.core.schemas import ImageInfo
from app.db.connection import connect
from app.db.schema import init_db
from app.db.seed import seed
from app.rag.retriever import KnowledgeBase


def _food_component(
    label: str = "rice",
    *,
    bbox: list[float] | None = None,
    size: str = "medium",
    occlusion: float = 0.0,
) -> PerceivedComponent:
    return PerceivedComponent(
        label=label,
        bbox_norm=bbox or [0.2, 0.2, 0.5, 0.5],
        relative_size=size,  # type: ignore[arg-type]
        physical_state="cooked",
        is_container=False,
        occlusion=occlusion,
    )


def _anchor_component(
    label: str = "dinner_plate", bbox: list[float] | None = None
) -> PerceivedComponent:
    return PerceivedComponent(
        label=label,
        bbox_norm=bbox or [0.1, 0.1, 0.9, 0.9],
        relative_size="xl",
        physical_state="mixed",
        is_container=True,
        role="scale_reference",
        occlusion=0.0,
    )


def test_find_anchor_prefers_precise_reference_and_reads_context_cm() -> None:
    image = ImageInfo(width=1000, height=1000, quality=0.9)
    anchors = [
        _anchor_component("dinner_plate", [0.1, 0.1, 0.9, 0.9]),
        _anchor_component("spoon", [0.1, 0.1, 0.14, 0.46]),
    ]
    anchor = find_anchor(anchors, image, None)
    assert anchor is not None
    assert anchor.name == "spoon_18cm"
    assert anchor.px_per_cm == pytest.approx(360.0 / 18.0)

    plate_only = [_anchor_component("dinner_plate", [0.1, 0.1, 0.9, 0.9])]
    custom = find_anchor(plate_only, image, "lunch on a 30 cm plate")
    assert custom is not None
    assert custom.name == "plate_30cm"
    assert custom.px_per_cm == pytest.approx(800.0 / 30.0)


def test_portion_estimation_anchor_vs_prior_clamping_and_override() -> None:
    image = ImageInfo(width=1000, height=1000, quality=0.9)
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        seed(conn)
        kb = KnowledgeBase(conn)
        rice = kb.match("rice", "cooked")
        assert rice is not None

        comp = _food_component("rice", bbox=[0.2, 0.2, 0.5, 0.5], size="large")
        anchor = find_anchor([_anchor_component("dinner_plate", [0.1, 0.1, 0.9, 0.9])], image, None)
        anchored = estimate_portion(comp, rice.food, image, anchor)
        assert anchored.detail.method == "anchor_area_volume"
        assert anchored.interval.low < anchored.grams < anchored.interval.high
        assert anchored.sigma_log < PRIOR_SIGMA_LOG

        prior_only = estimate_portion(comp, rice.food, image, None)
        assert prior_only.detail.method == "household_prior"
        assert prior_only.sigma_log == PRIOR_SIGMA_LOG
        assert prior_only.grams == pytest.approx((rice.food.default_portion_g or 100.0) * 1.4)

        tiny_comp = _food_component("rice", bbox=[0.0, 0.0, 0.01, 0.01])
        clamped = estimate_portion(tiny_comp, rice.food, image, anchor)
        assert clamped.grams >= MIN_PORTION_G
        assert clamped.grams <= MAX_PORTION_G

        overridden = estimate_portion(comp, rice.food, image, anchor, user_mass=210.0)
        assert overridden.grams == 210.0
        assert overridden.detail.method == "user_override"
        assert overridden.interval.low == overridden.interval.high == 210.0
