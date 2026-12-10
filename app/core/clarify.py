"""Clarification eligibility and ranking by expected energy error reduction."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from app.core.constants import (
    IDENTITY_SCORE_GAP,
    MASS_SHARE_MIN,
    MAX_QUESTIONS_PER_ROUND,
    PORTION_MASS_SHARE_MIN,
    PORTION_REL_WIDTH,
    TAU_ASK,
    TAU_IG_MIN,
    TAU_IG_ROUND2,
    UNMATCHED_MASS_SHARE_MIN,
)
from app.core.schemas import Question, QuestionOption

if TYPE_CHECKING:
    from app.core.assessment import Assessment


def rank_questions(candidates: list[dict], k: int = MAX_QUESTIONS_PER_ROUND) -> list[dict]:
    """Sort by info_gain desc, then by component ord; take top-k."""
    ordered = sorted(
        candidates, key=lambda q: (-q.get("info_gain", 0.0), q.get("component_ord") or 0)
    )
    return ordered[:k]


def select_questions(
    assessed: list[Assessment], round_no: int, resolved: set[str], total_kcal: float | None
) -> list[Question]:
    total_mass = sum(item.result.mass_g or 0.0 for item in assessed)
    if not total_mass:
        return []
    candidates: list[Question] = []
    kcal_denominator = max(total_kcal or 0.0, 1.0)
    cutoff = TAU_IG_ROUND2 if round_no else TAU_IG_MIN
    for item in assessed:
        component = item.result
        size = component.mass_g or 0.0
        share = size / total_mass
        identity_id = f"identity_{component.ord}"
        portion_id = f"portion_{component.ord}"
        point = component.nutrients.kcal
        confidence = component.confidence
        if (
            identity_id not in resolved
            and component.food is None
            and share >= UNMATCHED_MASS_SHARE_MIN
        ):
            # Unknown nutrition cannot imply a fixed kcal delta. Use visible meal share as an eligibility proxy.
            candidates.append(
                Question(
                    id=identity_id,
                    component_ord=component.ord,
                    kind="free_text",
                    prompt=f"What is the item labeled {component.display_label}?",
                    allow_free_text=True,
                    info_gain=share,
                )
            )
        elif (
            identity_id not in resolved
            and component.food is not None
            and point is not None
            and item.alternatives
        ):
            alternatives = [
                (alt, alt.kcal_per_100g * size / 100 - point)
                for alt in item.alternatives
                if alt.kcal_per_100g is not None
            ]
            close = bool(
                alternatives and item.match_score - alternatives[0][0].score <= IDENTITY_SCORE_GAP
            )
            material = any(
                abs(delta) / kcal_denominator > MASS_SHARE_MIN for _, delta in alternatives
            )
            if material and (close or (confidence < TAU_ASK and share > MASS_SHARE_MIN)):
                weights = [
                    math.exp(item.match_score),
                    *(math.exp(alt.score) for alt, _ in alternatives),
                ]
                gain = sum(
                    weight * abs(delta) for weight, (_, delta) in zip(weights[1:], alternatives)
                )
                candidates.append(
                    Question(
                        id=identity_id,
                        component_ord=component.ord,
                        kind="choose_between",
                        prompt=f"Which food is closest to {component.display_label}?",
                        options=[
                            QuestionOption(
                                value=f"food:{component.food.food_id}",
                                label=component.food.name,
                                delta_kcal=0.0,
                            ),
                            *(
                                QuestionOption(
                                    value=f"food:{alt.ref.food_id}",
                                    label=alt.ref.name,
                                    delta_kcal=delta,
                                )
                                for alt, delta in alternatives
                            ),
                        ],
                        allow_free_text=True,
                        info_gain=gain / (sum(weights) * kcal_denominator),
                    )
                )
        interval = component.mass_range
        if (
            portion_id not in resolved
            and size > 0
            and point is not None
            and interval is not None
            and share > PORTION_MASS_SHARE_MIN
            and (interval.high - interval.low) / size > PORTION_REL_WIDTH
        ):
            options = [
                QuestionOption(
                    value=f"mass:{mass:.3f}",
                    label=label,
                    delta_kcal=point * (mass / size - 1.0),
                )
                for mass, label in (
                    ((interval.low + size) / 2, "Smaller than estimated"),
                    (size, "About right"),
                    ((interval.high + size) / 2, "Larger than estimated"),
                )
            ]
            candidates.append(
                Question(
                    id=portion_id,
                    component_ord=component.ord,
                    kind="portion_scale",
                    prompt=f"How much {component.display_label} is on the plate?",
                    options=options,
                    info_gain=sum(abs(option.delta_kcal or 0.0) for option in options)
                    / (3 * kcal_denominator),
                )
            )
    ranked = sorted(
        (q for q in candidates if q.info_gain >= cutoff),
        key=lambda q: (-q.info_gain, q.component_ord or 0),
    )
    return ranked[:MAX_QUESTIONS_PER_ROUND]
