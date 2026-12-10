"""Retrieval node (legacy dict-state adapter).

Matches each component against the real knowledge base via
``app.rag.retriever.KnowledgeBase.match`` (state-filtered, accept >= 0.55).
Requires a SQLite connection in ``state["conn"]`` (or the ``conn``
argument); there is deliberately no built-in demo KB anymore.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.rag.retriever import KnowledgeBase


def retrieve(state: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    connection = conn or state.get("conn")
    if connection is None:
        raise ValueError("retrieve requires a KB connection: state['conn'] or conn=...")
    kb = KnowledgeBase(connection)
    matches: dict[str, Any] = {}
    for component in state.get("components", []):
        hit = kb.match(
            str(component["label"]),
            str(component.get("physical_state") or "cooked"),
            is_composite=bool(component.get("is_composite", False)),
        )
        if hit is None:
            continue
        food = hit.food
        matches[str(component["ord"])] = {
            "food_id": food.ref.food_id,
            "name": food.ref.name,
            "source": food.ref.source,
            "source_ref": food.ref.source_ref,
            "physical_state": food.ref.physical_state,
            "is_composite": food.ref.is_composite,
            "per_100g": dict(food.per_100g),
            "score": hit.score,
            "match_type": hit.match_type,
        }
    return {"matches": matches}
