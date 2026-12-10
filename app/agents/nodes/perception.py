"""Perception nodes: single-view (grounded) and progressive multi-view (paper) decomposition."""

from __future__ import annotations

import json

from langgraph.runtime import Runtime

from app.agents.state import GraphContext, GraphState
from app.core.assessment import CardInput
from app.core.constants import (
    MAX_PERCEPTION_TOKENS,
    PERCEPTION_TEMPERATURE,
)
from app.core.perception import (
    Decomposition,
    PerceivedComponent,
    box_area,
    box_of,
    clean_components,
    label_key,
)
from app.prompts.registry import render_prompt


def perceive_single(_: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    run = runtime.context
    system, user = render_prompt("perception", context=run.context or "")
    response = run.provider.structured(
        images=[run.image.data],
        system=system,
        user=user,
        schema=Decomposition,
        agent="perception",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_PERCEPTION_TOKENS,
    )
    foods, anchors = clean_components(response)
    return {
        "cards": [CardInput(ord=index, evidence=food) for index, food in enumerate(foods)],
        "anchors": anchors,
        "scene": response.scene_complexity,
        "limitations": [],
    }


def perceive_progressive(_: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    """Wang et al. progressive multi-view recognition over view prefixes.

    Views A, A+B, A+B+C... are presented sequentially; confirmed labels are
    carried forward and newly visible ingredients are added. With one view
    this is a single recognition call, as in the paper's single-view task.
    """
    run = runtime.context
    views = run.images or [run.image]
    confirmed: dict[str, PerceivedComponent] = {}
    appearances: dict[str, int] = {}
    anchors: list[PerceivedComponent] = []
    scene = "mixed"
    for index in range(len(views)):
        system, user = render_prompt("perception", context=run.context or "")
        if index:
            prior = [item.label for item in confirmed.values()]
            user += (
                f"\nView {index + 1} of {len(views)} of the same plate. "
                f"Previously confirmed ingredients: {json.dumps(prior)}. "
                "Keep confirmed ingredients unless the new view contradicts them; "
                "add only ingredients newly visible in this view."
            )
        response = run.provider.structured(
            images=[view.data for view in views[: index + 1]],
            system=system,
            user=user,
            schema=Decomposition,
            agent="perception",
            temperature=PERCEPTION_TEMPERATURE,
            max_output_tokens=MAX_PERCEPTION_TOKENS,
        )
        foods, anchors = clean_components(response)
        scene = response.scene_complexity
        for food in foods:
            key = label_key(food.label)
            appearances[key] = appearances.get(key, 0) + 1
            confirmed.setdefault(key, food)
    n_views = len(views)
    cards: list[CardInput] = []
    for ordinal, (key, food) in enumerate(
        sorted(confirmed.items(), key=lambda item: -box_area(box_of(item[1])))
    ):
        agreement = appearances[key] / n_views if n_views > 1 else 0.65
        cards.append(
            CardInput(
                ord=ordinal,
                evidence=food,
                identity_score=round(agreement, 4),
                flags=[f"view_agreement:{agreement:.2f}"] if n_views > 1 else [],
            )
        )
    return {"cards": cards, "anchors": anchors, "scene": scene, "limitations": []}
