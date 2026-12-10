from __future__ import annotations

import pytest

from app.core.assessment import Alternative, Assessment
from app.core.clarify import rank_questions, select_questions
from app.core.confidence import band, calibrate, cap_confidence, fuse
from app.core.constants import TAU_HIGH_BAND, TAU_IG_MIN, TAU_IG_ROUND2, TAU_MEDIUM_BAND
from app.core.schemas import ComponentResult, FoodRef, MassRange, Nutrients


def _assessment(
    ord_: int,
    *,
    food_id: int | None = 1,
    name: str = "White rice, cooked",
    mass_g: float = 150.0,
    mass_range: tuple[float, float] = (120.0, 180.0),
    kcal: float | None = 195.0,
    confidence: float = 0.85,
    match_score: float = 1.0,
    alternatives: list[Alternative] | None = None,
) -> Assessment:
    ref = (
        FoodRef(
            food_id=food_id,
            name=name,
            source="USDA_FDC",
            source_ref="169757",
            physical_state="cooked",
        )
        if food_id is not None
        else None
    )
    return Assessment(
        result=ComponentResult(
            ord=ord_,
            label=name.lower().replace(" ", "_"),
            display_label=name,
            bbox_norm=(0.1, 0.1, 0.5, 0.5),
            food=ref,
            mass_g=mass_g,
            mass_range=MassRange(low=mass_range[0], high=mass_range[1]),
            nutrients=Nutrients(kcal=kcal),
            confidence=confidence,
            confidence_band=band(confidence),
        ),
        sigma_log=0.25,
        raw_confidence=confidence,
        match_score=match_score,
        alternatives=alternatives or [],
        provenance=[],
    )


def test_confidence_caps_calibration_and_bands() -> None:
    base = {
        "matched": True,
        "bbox_area": 0.2,
        "composite": False,
        "mass": 150.0,
        "s_ident": 0.9,
        "s_retr": 1.0,
        "s_port": 0.9,
        "s_crit": 1.0,
        "s_img": 0.9,
        "s_state": 1.0,
        "s_cover": 0.9,
    }
    assert fuse(base) > 0.85
    assert fuse({**base, "matched": False}) <= 0.25
    assert fuse({**base, "bbox_area": 0.001}) <= 0.45
    assert fuse({**base, "composite": True, "mass": 450.0}) <= 0.60
    assert fuse({**base, "critic_veto": True}) <= 0.40
    assert fuse({**base, "severe_blur": True}) <= 0.55

    pts = [(0.1, 0.15), (0.5, 0.45), (0.9, 0.9)]
    assert calibrate(0.5, None) == 0.5
    assert calibrate(0.0, pts) == 0.15
    assert calibrate(0.7, pts) == pytest.approx(0.675)
    assert calibrate(0.95, pts) == 0.9

    assert band(TAU_HIGH_BAND) == "high"
    assert band(TAU_MEDIUM_BAND) == "medium"
    assert band(TAU_MEDIUM_BAND - 0.01) == "low"


def test_question_ranking_and_round_cutoffs() -> None:
    ranked = rank_questions(
        [
            {"component_ord": 2, "info_gain": 0.10},
            {"component_ord": 1, "info_gain": 0.20},
            {"component_ord": 0, "info_gain": 0.20},
        ],
        k=2,
    )
    assert [q["component_ord"] for q in ranked] == [0, 1]

    rice = _assessment(0, mass_g=200.0, mass_range=(150.0, 250.0), kcal=260.0, confidence=0.88)
    alt = Alternative(
        ref=FoodRef(
            food_id=2,
            name="Chicken biryani",
            source="USDA_FDC",
            source_ref="2706538",
            physical_state="cooked",
        ),
        score=0.68,
        kcal_per_100g=220.0,
    )
    uncertain_side = _assessment(
        1,
        food_id=3,
        name="Plain dal",
        mass_g=100.0,
        mass_range=(30.0, 200.0),
        kcal=100.0,
        confidence=0.50,
        match_score=0.70,
        alternatives=[alt],
    )
    unmatched = _assessment(
        2,
        food_id=None,
        name="Mystery item",
        mass_g=40.0,
        mass_range=(20.0, 80.0),
        kcal=None,
        confidence=0.20,
    )

    round1 = select_questions([rice, uncertain_side, unmatched], 0, set(), 360.0)
    assert len(round1) == 2
    assert all(q.info_gain >= TAU_IG_MIN for q in round1)

    round2 = select_questions([rice, uncertain_side, unmatched], 1, {"identity_1"}, 360.0)
    assert all(q.info_gain >= TAU_IG_ROUND2 for q in round2)
    assert all(q.id != "identity_1" for q in round2)

    assert cap_confidence(0.95, {"matched": False}) == 0.25
