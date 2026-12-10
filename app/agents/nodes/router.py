"""Router node: T0/T1/T2 tier from image quality, scene complexity and component count."""

from __future__ import annotations

from langgraph.runtime import Runtime

from app.agents.state import GraphContext, GraphState
from app.core.router import choose_tier


def route_tier(state: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    run = runtime.context
    foods = [card.evidence for card in state["cards"]]
    return {"tier": run.tier_override or choose_tier(run.image.info.quality, state["scene"], foods)}
