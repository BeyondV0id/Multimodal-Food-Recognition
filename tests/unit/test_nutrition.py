import pytest

from app.core.nutrition import kj_to_kcal, macro_split, scale_nutrients, sum_nutrients


def test_scale_null_stays_null() -> None:
    out = scale_nutrients({"kcal": 130.0, "protein_g": None}, 165.0)
    assert out["kcal"] == 130.0 * 1.65
    assert out["protein_g"] is None


def test_sum_null_not_zero() -> None:
    parts: list[dict[str, float | None]] = [
        {"kcal": 10.0, "protein_g": None},
        {"kcal": None, "protein_g": 5.0},
    ]
    t = sum_nutrients(parts)
    assert t["kcal"] == 10.0
    assert t["protein_g"] == 5.0
    assert t["carb_g"] is None


def test_kj_conversion_and_macro_split() -> None:
    assert abs((kj_to_kcal(418.4) or 0.0) - 100.0) < 1e-9
    assert kj_to_kcal(None) is None

    split = macro_split({"protein_g": 10.0, "carb_g": 20.0, "fat_g": 5.0})
    assert split is not None
    assert split["protein_pct"] == pytest.approx(24.2)
    assert split["carb_pct"] == pytest.approx(48.5)
    assert split["fat_pct"] == pytest.approx(27.3)
    assert macro_split({"protein_g": None, "carb_g": 20.0, "fat_g": 5.0}) is None
    assert macro_split({"protein_g": 0.0, "carb_g": 0.0, "fat_g": 0.0}) is None
