from __future__ import annotations

import pytest

from app.eval.paper import (
    aggregate_nutrient_errors,
    lcs_length,
    progressive_deltas,
    recognition_scores,
    similarity,
    string_match,
)


def test_lcs_and_string_match_dice() -> None:
    assert lcs_length("steamed rice", "steamed rice") == len("steamed rice")
    assert string_match("rice", "rice") == 1.0
    assert string_match("rice", "dal") < 0.4
    assert similarity("steamed_rice", "Steamed Rice") == 1.0


def test_synonym_semantic_match_gives_full_credit() -> None:
    synonyms = {"spinach": ["leafy greens", "palak"]}
    assert similarity("leafy greens", "spinach", synonyms) == 1.0
    assert similarity("palak", "spinach", synonyms) == 1.0
    assert similarity("kale", "spinach", synonyms) < 1.0


def test_recognition_scores_soft_precision_recall_f1() -> None:
    synonyms = {"spinach": ["leafy greens"]}
    precision, recall, f1 = recognition_scores(
        ["steamed rice", "leafy greens", "mystery"],
        ["steamed_rice", "spinach"],
        synonyms,
    )
    # "mystery" still earns partial LCS string credit (Eq. 5), so the soft
    # precision is above the 2/3 exact-match value but below 1.
    assert 2 / 3 < precision < 1.0
    assert recall == pytest.approx(1.0)
    assert f1 == pytest.approx(2 * precision * recall / (precision + recall))
    assert recognition_scores([], []) == (0.0, 0.0, 0.0)


def test_progressive_deltas_match_paper_equations() -> None:
    deltas = progressive_deltas([(0.64, 0.59, 0.62), (0.63, 0.64, 0.64)])
    assert len(deltas) == 1
    assert deltas[0]["delta_recall_pct"] == pytest.approx((0.64 - 0.59) / 0.59 * 100)
    assert deltas[0]["delta_precision_pct"] == pytest.approx((0.63 - 0.64) / 0.64 * 100)


def test_aggregate_nutrient_errors_avg_mae_rel_err() -> None:
    pairs = [
        (
            {"kcal": 200.0, "weight_g": 160.0, "fat_g": 4.0, "carb_g": 40.0, "protein_g": 8.0},
            {"kcal": 180.0, "weight_g": 150.0, "fat_g": 5.0, "carb_g": 36.0, "protein_g": 6.0},
        ),
        (
            {"kcal": 110.0, "weight_g": 110.0, "fat_g": 3.0, "carb_g": 16.0, "protein_g": 5.0},
            {"kcal": 100.0, "weight_g": 100.0, "fat_g": 3.0, "carb_g": 20.0, "protein_g": 5.0},
        ),
    ]
    result = aggregate_nutrient_errors(pairs)
    assert result["per_nutrient"]["kcal"]["mae"] == pytest.approx(15.0)  # type: ignore[index]
    assert result["avg_mae"] == pytest.approx((15.0 + 10.0 + 0.5 + 4.0 + 1.0) / 5)
    assert result["n_samples"] == 2
