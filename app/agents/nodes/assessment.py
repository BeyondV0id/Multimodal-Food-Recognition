"""Grounded assessment node: match, portion, nutrition, critic and confidence per card."""

from __future__ import annotations

from langgraph.runtime import Runtime

from app.agents.state import GraphContext, GraphState
from app.core.assessment import evaluate_card
from app.core.portion import find_anchor


def assess_grounded(state: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    run = runtime.context
    calibration = run.knowledge.calibration_points()
    anchor = find_anchor(state["anchors"], run.image.info, run.context)
    return {
        "calibration": calibration,
        "assessments": [
            evaluate_card(run.knowledge, card, run.image.info, anchor, calibration)
            for card in state["cards"]
        ],
    }
