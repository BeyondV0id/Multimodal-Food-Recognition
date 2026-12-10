"""Legacy dict-state definition for the ``src.agents`` compat layer.

The canonical typed state lives in ``app.agents.state`` (GraphState /
GraphContext / Checkpoint). This TypedDict only documents the keys the
legacy adapter nodes in ``src/agents/nodes`` read and write; required
inputs are ``image_bytes``/``images_bytes`` or ``image_path``/``image_paths``,
plus a KB ``conn`` for retrieval/portion nodes.
"""

from __future__ import annotations

from typing import Any, TypedDict


class AnalysisState(TypedDict, total=False):
    analysis_id: str
    # --- inputs (adapter nodes) ---
    image_path: str
    image_paths: list[str]
    image_bytes: bytes
    images_bytes: list[bytes]
    context: str | None
    conn: Any  # sqlite3.Connection for the KB-backed nodes
    provider: Any  # vision provider object, "mock", or None (mock)
    settings: Any  # app.config.Settings
    ground_truth_labels: list[str]  # eval labeled condition only
    # --- derived by nodes / pipeline ---
    image_sha256: str
    quality: float
    quality_flags: list[str]
    scene_complexity: str
    tier: str
    components: list[dict[str, Any]]
    anchors: list[dict[str, Any]]
    matches: dict[str, dict[str, Any]]
    portions: dict[str, dict[str, Any]]
    estimates: list[dict[str, Any]]
    nutrients: dict[str, dict[str, Any]]
    meal_totals: dict[str, Any]
    issues: list[dict[str, Any]]
    confidence: float
    questions: list[dict[str, Any]]
    answers: dict[str, str]
    status: str
    round: int
