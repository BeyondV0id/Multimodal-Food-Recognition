"""Concrete LangGraph nodes.

Each module owns one stage of the pipeline and exposes plain
``(state, runtime) -> state-delta`` callables with no hidden globals:

- ``perception``  single-view and progressive multi-view decomposition
- ``router``      T0/T1/T2 tier selection (grounded path)
- ``verify``      second-pass consistency + crop verification (grounded)
- ``assessment``  grounded match/portion/nutrition/critic/confidence
- ``estimate``    direct VLM nutrient estimation (Wang et al. 2026)
- ``reporting``   grounded report + clarification question selection
- ``revise``      applying user corrections to a checkpoint
"""

from __future__ import annotations

from app.agents.nodes.assessment import assess_grounded
from app.agents.nodes.estimate import assess_direct, estimate_direct, match_estimate
from app.agents.nodes.perception import perceive_progressive, perceive_single
from app.agents.nodes.reporting import make_grounded_report
from app.agents.nodes.revise import revise_analysis, revise_direct
from app.agents.nodes.router import route_tier
from app.agents.nodes.verify import check_consistency, verify_components, verify_crop

__all__ = [
    "assess_direct",
    "assess_grounded",
    "check_consistency",
    "estimate_direct",
    "make_grounded_report",
    "match_estimate",
    "perceive_progressive",
    "perceive_single",
    "revise_analysis",
    "revise_direct",
    "route_tier",
    "verify_components",
    "verify_crop",
]
