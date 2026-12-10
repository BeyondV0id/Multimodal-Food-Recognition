"""Wang et al. (2026) scoring: Sim (LCS + synonyms), P/R/F1, MAE/RelErr.

Implements Eqs. (1)-(13) of \"A comparative study of vision-language models
for food ingredient recognition and nutrient estimation\":
Sim = max(StrMatch, SemMatch) with StrMatch the LCS Dice coefficient and
SemMatch 1.0 when either ingredient is in the other's synonym list.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from statistics import mean

Synonyms = Mapping[str, Sequence[str]]


def _norm(value: str) -> str:
    return " ".join(value.casefold().replace("_", " ").replace("-", " ").split())


def lcs_length(a: str, b: str) -> int:
    if not a or not b:
        return 0
    previous = [0] * (len(b) + 1)
    for char_a in a:
        current = [0]
        for index, char_b in enumerate(b, start=1):
            current.append(
                previous[index - 1] + 1
                if char_a == char_b
                else max(previous[index], current[index - 1])
            )
        previous = current
    return previous[-1]


def string_match(a: str, b: str) -> float:
    left, right = _norm(a), _norm(b)
    if not left or not right:
        return 0.0
    return 2.0 * lcs_length(left, right) / (len(left) + len(right))


def semantic_match(a: str, b: str, synonyms: Synonyms | None = None) -> float:
    if not synonyms:
        return 0.0
    left, right = _norm(a), _norm(b)
    variants = {_norm(v) for v in synonyms.get(right, ())} | {
        _norm(v) for key, vals in synonyms.items() if _norm(key) == right for v in vals
    }
    if left in variants:
        return 1.0
    variants_left = {_norm(v) for v in synonyms.get(left, ())} | {
        _norm(v) for key, vals in synonyms.items() if _norm(key) == left for v in vals
    }
    return 1.0 if right in variants_left else 0.0


def similarity(a: str, b: str, synonyms: Synonyms | None = None) -> float:
    """Sim(a, b) per Eq. (4): max of character-level and semantic match."""
    return max(string_match(a, b), semantic_match(a, b, synonyms))


def recognition_scores(
    predicted: Sequence[str],
    truth: Sequence[str],
    synonyms: Synonyms | None = None,
) -> tuple[float, float, float]:
    """Soft Precision/Recall/F1 per Eqs. (1)-(3) using max-Sim per item."""
    if not predicted and not truth:
        return 0.0, 0.0, 0.0
    precision = (
        sum(max((similarity(p, t, synonyms) for t in truth), default=0.0) for p in predicted)
        / len(predicted)
        if predicted
        else 0.0
    )
    recall = (
        sum(max((similarity(p, t, synonyms) for p in predicted), default=0.0) for t in truth)
        / len(truth)
        if truth
        else 0.0
    )
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def progressive_deltas(
    rounds: Sequence[tuple[float, float, float]],
) -> list[dict[str, float]]:
    """Relative change per added view, Eqs. (7)-(9), for successive prefixes."""
    deltas: list[dict[str, float]] = []
    for (p0, r0, f0), (p1, r1, f1) in zip(rounds, rounds[1:], strict=False):
        deltas.append(
            {
                "delta_precision_pct": (p1 - p0) / p0 * 100.0 if p0 else 0.0,
                "delta_recall_pct": (r1 - r0) / r0 * 100.0 if r0 else 0.0,
                "delta_f1_pct": (f1 - f0) / f0 * 100.0 if f0 else 0.0,
            }
        )
    return deltas


PAPER_NUTRIENTS = ("kcal", "weight_g", "fat_g", "carb_g", "protein_g")


def nutrient_errors(
    predicted: Mapping[str, float | None],
    truth: Mapping[str, float | None],
) -> dict[str, dict[str, float | None]]:
    """Per-nutrient MAE/RelErr over paired samples is aggregated by caller;
    this helper scores one sample pair per nutrient."""
    out: dict[str, dict[str, float | None]] = {}
    for nutrient in PAPER_NUTRIENTS:
        pred, true = predicted.get(nutrient), truth.get(nutrient)
        if pred is None or true is None:
            out[nutrient] = {"mae": None, "rel_err_pct": None}
        else:
            out[nutrient] = {
                "mae": abs(true - pred),
                "rel_err_pct": abs(true - pred) / true * 100.0 if true else None,
            }
    return out


def aggregate_nutrient_errors(
    pairs: Sequence[tuple[Mapping[str, float | None], Mapping[str, float | None]]],
) -> dict[str, object]:
    """Paper Eqs. (10)-(13): per-nutrient MAE/RelErr plus AvgMAE/AvgRelErr."""
    per_nutrient: dict[str, dict[str, float | None]] = {}
    maes: list[float] = []
    rels: list[float] = []
    for nutrient in PAPER_NUTRIENTS:
        errors = [
            (abs(float(pred[nutrient]) - float(true[nutrient])), true[nutrient])
            for pred, true in pairs
            if pred.get(nutrient) is not None and true.get(nutrient) is not None
        ]
        if not errors:
            per_nutrient[nutrient] = {"mae": None, "rel_err_pct": None, "n": 0}
            continue
        mae = mean(err for err, _ in errors)
        rel = mean(err / float(true) * 100.0 for err, true in errors if true)
        per_nutrient[nutrient] = {"mae": mae, "rel_err_pct": rel, "n": len(errors)}
        maes.append(mae)
        rels.append(rel)
    return {
        "per_nutrient": per_nutrient,
        "avg_mae": mean(maes) if maes else None,
        "avg_rel_err_pct": mean(rels) if rels else None,
        "n_samples": len(pairs),
    }
