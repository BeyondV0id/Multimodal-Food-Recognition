"""Verification nodes (grounded T1/T2): second-pass consistency and per-crop VLM checks."""

from __future__ import annotations

from langgraph.runtime import Runtime

from app.agents.state import GraphContext, GraphState
from app.core.assessment import CardInput
from app.core.constants import (
    MAX_PERCEPTION_TOKENS,
    MAX_PROVIDER_ATTEMPTS,
    MAX_VERIFY_TOKENS,
    MAX_VLM_CALLS_T1,
    MAX_VLM_CALLS_T2,
    PERCEPTION_TEMPERATURE,
    VERIFY_MIN_IOU,
)
from app.core.errors import PipelineError
from app.core.perception import (
    Decomposition,
    PhysicalState,
    Verification,
    box_area,
    box_of,
    clean_components,
    crop_image,
    iou,
    label_key,
)
from app.core.schemas import (
    Tier,
)
from app.prompts.registry import render_prompt

COOKING_STATES: dict[str, PhysicalState] = {
    "raw": "raw",
    "steamed": "cooked",
    "boiled": "cooked",
    "fried": "fried",
    "gravy": "gravy",
    "baked": "cooked",
    "mixed": "mixed",
}
VERIFICATION_SCORES = {"low": 0.45, "medium": 0.72, "high": 0.92}


def check_consistency(cards: list[CardInput], run: GraphContext) -> None:
    system, user = render_prompt("perception", context=run.context or "")
    user += "\nIndependently check all edible regions, including smaller sides at the edge of the plate."
    response = run.provider.structured(
        images=[run.image.data],
        system=system,
        user=user,
        schema=Decomposition,
        agent="consistency",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_PERCEPTION_TOKENS,
        seed=9,
    )
    secondary, _ = clean_components(response)
    for card in cards:
        matching = [
            other
            for other in secondary
            if iou(box_of(other), box_of(card.evidence)) >= VERIFY_MIN_IOU
        ]
        if not matching:
            card.flags.append("not_reproduced")
            card.identity_score = 0.55
        elif any(label_key(other.label) == label_key(card.evidence.label) for other in matching):
            card.identity_score = 0.9
        else:
            card.flags.append("inconsistent_identity")
            card.identity_score = 0.5


def verify_crop(card: CardInput, cards: list[CardInput], run: GraphContext) -> None:
    system, user = render_prompt(
        "verify",
        label=label_key(card.evidence.label),
        sibling_labels=", ".join(
            label_key(item.evidence.label) for item in cards if item.ord != card.ord
        ),
    )
    response = run.provider.structured(
        images=[crop_image(run.image.data, box_of(card.evidence))],
        system=system,
        user=user,
        schema=Verification,
        agent="verify",
        temperature=0.0,
        max_output_tokens=MAX_VERIFY_TOKENS,
    )
    same = label_key(response.label) == label_key(card.evidence.label)
    if same:
        card.identity_score = max(card.identity_score, VERIFICATION_SCORES[response.confidence])
        card.flags.append("crop_verified")
    elif response.confidence == "high" and not response.mixed:
        physical_state = COOKING_STATES.get(response.cooking_method, card.evidence.physical_state)
        card.evidence = card.evidence.model_copy(
            update={
                "label": response.label,
                "local_name": None,
                "physical_state": physical_state,
            }
        )
        card.identity_score = VERIFICATION_SCORES[response.confidence]
        card.flags.append("crop_relabelled")
    else:
        card.flags.append("crop_ambiguous")
        card.identity_score = min(card.identity_score, VERIFICATION_SCORES[response.confidence])


def verify_components(state: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    run = runtime.context
    tier = state["tier"]
    cards = [card.model_copy(deep=True) for card in state["cards"]]
    if not cards or tier == Tier.T0:
        return {"cards": cards}
    limits = list(state["limitations"])
    budget = MAX_VLM_CALLS_T1 if tier == Tier.T1 else MAX_VLM_CALLS_T2
    run.provider.request_budget = budget
    try:
        if tier == Tier.T2 and len(run.provider.calls) < budget:
            check_consistency(cards, run)
        ranked = sorted(
            cards,
            key=lambda card: ((1.0 - card.identity_score), box_area(box_of(card.evidence))),
            reverse=True,
        )
        for card in ranked[: 1 if tier == Tier.T1 else 2]:
            if len(run.provider.calls) + MAX_PROVIDER_ATTEMPTS > budget:
                break
            verify_crop(card, cards, run)
    except PipelineError:
        limits.append(
            "An additional visual check was unavailable. The report uses the first successful analysis."
        )
    return {"cards": cards, "limitations": limits}
