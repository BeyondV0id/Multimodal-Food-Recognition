"""Node-package structure and legacy src.agents adapter behavior.

Regression guard against the old vague stubs: fixed demo KB, hard-coded
masses (165/90 g) and confidences (0.86/0.3) must not come back.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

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
from src.agents.graph import run_pipeline
from src.agents.nodes.calculator import calculate
from src.agents.nodes.clarifier import clarify
from src.agents.nodes.critic import critique
from src.agents.nodes.estimate import estimate_nutrients
from src.agents.nodes.perception import perceive
from src.agents.nodes.retrieval import retrieve
from src.agents.nodes.router import route


def _png_bytes(size: int = 512) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (size, size), "#959892").save(buffer, format="PNG")
    return buffer.getvalue()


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


def test_router_adapter_uses_shared_tier_thresholds() -> None:
    sharp_simple = {"quality": 0.9, "scene_complexity": "simple", "components": [{}]}
    assert route(sharp_simple)["tier"] == "T0"
    # Unknown quality must not be assumed sharp.
    assert route({"components": [{}]})["tier"] == "T2"
    assert route({"quality": 0.2, "components": [{}]})["tier"] == "T2"


def test_calculator_never_fabricates_mass() -> None:
    state = {
        "components": [{"ord": 0, "label": "rice"}],
        "matches": {"0": {"per_100g": {"kcal": 130.0}}},
        "portions": {},
    }
    calculate(state)
    assert state["components"][0]["nutrients"]["kcal"] is None

    state["portions"] = {"0": {"mass_g": 200.0}}
    calculate(state)
    assert state["components"][0]["nutrients"]["kcal"] == 260.0
    assert state["meal_totals"]["kcal"] == 260.0


def test_critic_adapter_flags_macro_mass_issue() -> None:
    state = {
        "components": [
            {
                "ord": 0,
                "label": "mystery",
                "mass_g": 100.0,
                "nutrients": {"kcal": 500.0, "protein_g": 200.0, "carb_g": 0.0, "fat_g": 0.0},
            }
        ],
        "matches": {},
    }
    issues = critique(state)["issues"]
    assert {"component": 0, "rule": "macro_mass_exceeds_portion_mass"} in issues


def test_clarifier_uses_shared_ask_threshold_and_mass_share() -> None:
    state = {
        "components": [
            {
                "ord": 0,
                "label": "rice",
                "display_label": "Rice",
                "mass_g": 100.0,
                "confidence": 0.95,
                "food": {"food_id": 1},
            },
            {
                "ord": 1,
                "label": "dal",
                "display_label": "Dal",
                "mass_g": 300.0,
                "confidence": 0.4,
                "food": {"food_id": 2},
            },
        ]
    }
    questions = clarify(state)["questions"]
    assert [q["component_ord"] for q in questions] == [1]
    assert questions[0]["info_gain"] == pytest.approx(0.75)


def test_perception_and_estimate_adapters_run_on_mock_provider() -> None:
    state = {"image_bytes": _png_bytes()}
    perceived = perceive(state)
    labels = [c["label"] for c in perceived["components"]]
    assert "steamed_rice" in labels
    assert perceived["quality"] > 0

    state["components"] = perceived["components"]
    estimated = estimate_nutrients(state)
    steamed = next(e for e in estimated["estimates"] if e["label"] == "steamed_rice")
    assert steamed["weight_g"] == 150.0
    assert steamed["kcal"] == 195.0


def test_retrieval_adapter_requires_real_connection() -> None:
    with pytest.raises(ValueError, match="conn"):
        retrieve({"components": [{"ord": 0, "label": "rice", "physical_state": "cooked"}]})


def test_src_run_pipeline_delegates_to_typed_pipeline() -> None:
    result = run_pipeline({"image_bytes": _png_bytes()})
    assert result["status"] == "complete"
    assert result["components"]
    assert all(c["nutrients"]["kcal"] is not None for c in result["components"])
    # No hard-coded demo confidence from the old scaffold.
    assert result["confidence"] != 0.86
