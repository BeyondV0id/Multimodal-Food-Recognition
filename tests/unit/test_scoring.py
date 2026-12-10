from __future__ import annotations

from datetime import date

import pytest

from app.core.scoring import (
    ProfileInputs,
    Targets,
    Totals,
    age_from,
    compute_targets,
    score_day,
    week_adherence,
)


def targets() -> Targets:
    return compute_targets(
        ProfileInputs(
            sex="male",
            birth_year=1996,
            height_cm=180,
            weight_kg=80,
            activity_level="moderate",
            goal="maintain",
        ),
        today=date(2026, 12, 10),
    )


def test_targets_are_plausible_and_macro_consistent() -> None:
    result = targets()
    assert 2500 <= result.kcal <= 2900
    assert 80 <= result.protein_g <= 120
    maths = result.protein_g * 4 + result.carb_g * 4 + result.fat_g * 9
    assert abs(maths - result.kcal) <= 40
    assert result.bmr > 1500
    assert result.tdee > result.bmr


def test_female_floor_raises_energy_target() -> None:
    result = compute_targets(
        ProfileInputs(
            sex="female",
            birth_year=1966,
            height_cm=150,
            weight_kg=45,
            activity_level="sedentary",
            goal="lose",
        ),
        today=date(2026, 12, 10),
    )
    assert result.kcal == 1200
    assert result.notes


def test_perfect_day_scores_full_points() -> None:
    target = targets()
    totals = Totals(
        kcal=target.kcal,
        protein_g=target.protein_g,
        carb_g=target.carb_g,
        fat_g=target.fat_g,
        fibre_g=target.fibre_g,
    )
    scored = score_day(totals, target)
    assert scored.score == pytest.approx(100.0, abs=0.6)
    assert scored.band == "on_track"


def test_missing_energy_is_not_treated_as_zero() -> None:
    target = targets()
    scored = score_day(Totals(protein_g=20, fibre_g=None), target)
    energy = next(item for item in scored.components if item.key == "energy")
    assert energy.points == 0
    assert any("NULL" in note for note in scored.notes)


def test_week_adherence_counts_days_within_ten_percent() -> None:
    assert week_adherence([2000, 2100, None, 2600], 2000) == 2
    assert age_from(2000, date(2026, 12, 10)) == 26
