"""Evaluation metrics for component recognition, portion, nutrition, and calibration."""

from __future__ import annotations

import math
import re
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from app.core.constants import TAU_HIGH_BAND
from app.core.schemas import AnalysisResponse, ComponentResult

MASS_TOLERANCE = 0.25
MASS_WITHIN_30_TOLERANCE = 0.30
MEAL_WITHIN_20_TOLERANCE = 0.20
ECE_BINS = 10


class GroundTruthComponent(BaseModel):
    label: str
    canonical_food: str | None = None
    mass_g: float = Field(gt=0, allow_inf_nan=False)


class GroundTruthMeal(BaseModel):
    image: str
    # Ordered views A..D of the same plate (paper multi-view protocol);
    # empty means single-view via `image`.
    images: list[str] = []
    split: Literal["train", "dev", "test"]
    components: list[GroundTruthComponent]
    kcal: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    protein_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    carb_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    fat_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)


def _key(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def assign_components(
    predictions: list[ComponentResult], truth: list[GroundTruthComponent]
) -> list[tuple[ComponentResult, GroundTruthComponent | None]]:
    available = list(truth)
    pairs: list[tuple[ComponentResult, GroundTruthComponent | None]] = []
    for component in predictions:
        keys = {_key(component.label), _key(component.display_label)}
        if component.food is not None:
            keys.add(_key(component.food.name))
        index = next(
            (
                i
                for i, item in enumerate(available)
                if keys.intersection({_key(item.label), _key(item.canonical_food or item.label)})
            ),
            None,
        )
        pairs.append((component, available.pop(index) if index is not None else None))
    return pairs


def expected_calibration_error(
    confidence_outcomes: list[tuple[float, bool]], n_bins: int = ECE_BINS
) -> float | None:
    if not confidence_outcomes:
        return None
    bins: list[list[tuple[float, bool]]] = [[] for _ in range(n_bins)]
    for score, correct in confidence_outcomes:
        clamped = min(1.0, max(0.0, score))
        bins[min(int(clamped * n_bins), n_bins - 1)].append((clamped, correct))
    total = len(confidence_outcomes)
    return sum(
        len(bucket) / total * abs(mean(score for score, _ in bucket) - mean(ok for _, ok in bucket))
        for bucket in bins
        if bucket
    )


def brier_score(confidence_outcomes: list[tuple[float, bool]]) -> float | None:
    if not confidence_outcomes:
        return None
    return mean((score - float(ok)) ** 2 for score, ok in confidence_outcomes)


def selective_accuracy(
    confidence_outcomes: list[tuple[float, bool]], threshold: float = TAU_HIGH_BAND
) -> float | None:
    selected = [ok for score, ok in confidence_outcomes if score >= threshold]
    return mean(selected) if selected else None


def auroc(confidence_outcomes: list[tuple[float, bool]]) -> float | None:
    positives = [score for score, ok in confidence_outcomes if ok]
    negatives = [score for score, ok in confidence_outcomes if not ok]
    if not positives or not negatives:
        return None
    wins = 0.0
    for pos in positives:
        for neg in negatives:
            if pos > neg:
                wins += 1.0
            elif pos == neg:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def _ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i + 1
        while j < len(indexed) and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks


def spearman_rho(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = mean(rx)
    my = mean(ry)
    dx = [x - mx for x in rx]
    dy = [y - my for y in ry]
    denom = math.sqrt(sum(x * x for x in dx) * sum(y * y for y in dy))
    if denom == 0:
        return None
    return sum(x * y for x, y in zip(dx, dy, strict=True)) / denom


def compute_eval_metrics(
    reports: list[tuple[AnalysisResponse, GroundTruthMeal]],
) -> dict[str, object]:
    tp = fp = fn = 0
    mass_errors: list[float] = []
    mass_rel_errors: list[float] = []
    mass_within_30: list[bool] = []
    ci_covered: list[bool] = []
    energy_errors: list[float] = []
    energy_rel_errors: list[float] = []
    energy_within_20: list[bool] = []
    true_kcals: list[float] = []
    pred_kcals: list[float] = []
    macro_errors: dict[str, list[float]] = {"protein_g": [], "carb_g": [], "fat_g": []}
    confidence: list[tuple[float, bool]] = []

    for report, meal in reports:
        pairs = assign_components(report.components, meal.components)
        matches = sum(item is not None for _, item in pairs)
        tp += matches
        fp += len(pairs) - matches
        fn += len(meal.components) - matches
        for component, item in pairs:
            correct = False
            if item is not None and component.mass_g is not None:
                error = abs(component.mass_g - item.mass_g)
                rel_error = error / item.mass_g
                mass_errors.append(error)
                mass_rel_errors.append(rel_error)
                mass_within_30.append(rel_error <= MASS_WITHIN_30_TOLERANCE)
                if component.mass_range is not None:
                    ci_covered.append(
                        component.mass_range.low <= item.mass_g <= component.mass_range.high
                    )
                correct = rel_error <= MASS_TOLERANCE
            confidence.append((component.confidence, correct))

        if meal.kcal is not None and report.meal.kcal_p50 is not None:
            kcal_err = abs(meal.kcal - report.meal.kcal_p50)
            energy_errors.append(kcal_err)
            if meal.kcal > 0:
                rel = kcal_err / meal.kcal
                energy_rel_errors.append(rel)
                energy_within_20.append(rel <= MEAL_WITHIN_20_TOLERANCE)
            true_kcals.append(meal.kcal)
            pred_kcals.append(report.meal.kcal_p50)

        for code in macro_errors:
            truth_val = getattr(meal, code)
            pred_val = getattr(report.meal.totals, code)
            if truth_val is not None and pred_val is not None:
                macro_errors[code].append(abs(truth_val - pred_val))

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    return {
        "evaluated_images": len(reports),
        "identity_f1": 2 * tp / (2 * tp + fp + fn) if tp or fp or fn else None,
        "identity_precision": precision,
        "identity_recall": recall,
        "identity_counts": {"true_positives": tp, "false_positives": fp, "false_negatives": fn},
        "matched_component_mass_mae_g": mean(mass_errors) if mass_errors else None,
        "matched_component_mass_mape": mean(mass_rel_errors) if mass_rel_errors else None,
        "mass_within_30_pct": mean(mass_within_30) if mass_within_30 else None,
        "interval_coverage_80_pct": mean(ci_covered) if ci_covered else None,
        "matched_component_mass_samples": len(mass_errors),
        "meal_energy_mae_kcal": mean(energy_errors) if energy_errors else None,
        "meal_energy_mape": mean(energy_rel_errors) if energy_rel_errors else None,
        "meal_within_20_pct": mean(energy_within_20) if energy_within_20 else None,
        "meal_energy_samples": len(energy_errors),
        "macro_mae_g": {code: mean(errs) if errs else None for code, errs in macro_errors.items()},
        "kcal_spearman_rho": spearman_rho(true_kcals, pred_kcals),
        "component_ece": expected_calibration_error(confidence),
        "brier_score": brier_score(confidence),
        "selective_accuracy_high": selective_accuracy(confidence),
        "auroc": auroc(confidence),
    }
