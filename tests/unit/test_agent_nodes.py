"""Node-package structure tests for ``app.agents``."""

from __future__ import annotations

from app.agents import graph as app_graph
from app.agents.nodes import (
    assess_direct,
    assess_grounded,
    estimate_direct,
    perceive_progressive,
    perceive_single,
    route_tier,
    verify_components,
)


def test_app_graphs_are_wired_through_named_nodes() -> None:
    direct_nodes = set(app_graph._DIRECT_GRAPH.get_graph().nodes)
    grounded_nodes = set(app_graph._GRAPH.get_graph().nodes)
    assert {"perceive_progressive", "estimate_direct", "assess_direct"} <= direct_nodes
    assert {"perceive", "route", "verify", "assess"} <= grounded_nodes
    for node in (
        perceive_single,
        perceive_progressive,
        route_tier,
        verify_components,
        assess_grounded,
        estimate_direct,
        assess_direct,
    ):
        assert callable(node)
