"""Legacy dict-state adapter over the typed ``app`` pipeline.

The original scaffold exposed ``run_pipeline(state: dict) -> dict`` whose
nodes fabricated demo data (fixed masses, fixed confidences, a two-item
KB). That behavior is gone: this adapter builds real inputs (prepared
images, settings, seeded SQLite connection when the caller does not supply
one) and delegates to ``app.agents.graph.analyze`` — the same code path the
FastAPI app uses — then projects the typed ``AnalysisResponse`` back onto
the legacy dict keys. Required state keys: ``image_bytes`` (or
``images_bytes`` list) or ``image_path`` (or ``image_paths`` list).
Optional: ``context``, ``settings``, ``conn``, ``analysis_id``,
``ground_truth_labels`` (eval labeled condition), ``fresh`` is ignored
(no cache in this in-process adapter).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4


def _view_bytes(state: dict[str, Any]) -> list[bytes]:
    views = state.get("images_bytes") or state.get("image_bytes_list")
    if views:
        return [bytes(v) for v in views]
    single = state.get("image_bytes")
    if isinstance(single, (bytes, bytearray)) and single:
        return [bytes(single)]
    paths = state.get("image_paths") or ([state["image_path"]] if state.get("image_path") else [])
    data = [Path(p).read_bytes() for p in paths if Path(p).is_file()]
    if data:
        return data
    raise ValueError(
        "run_pipeline requires state['image_bytes'], state['images_bytes'], "
        "or readable state['image_path(s)']"
    )


def run_pipeline(state: dict[str, Any]) -> dict[str, Any]:
    """Run the typed app pipeline and project the report onto legacy keys."""
    from app.agents.graph import analyze
    from app.config import Settings
    from app.core.intake import prepare_image
    from app.db.connection import connect
    from app.db.schema import init_db
    from app.db.seed import seed

    settings = state.get("settings") or Settings()
    prepared = [prepare_image(data, settings) for data in _view_bytes(state)]
    owned_conn = None
    conn = state.get("conn")
    if conn is None:
        owned_conn = connect(settings.sqlite_path)
        init_db(owned_conn)
        seed(owned_conn)
        conn = owned_conn
    try:
        result = analyze(
            str(state.get("analysis_id") or uuid4().hex),
            prepared[0],
            state.get("context"),
            settings,
            conn,
            images=prepared,
            ground_truth_labels=state.get("ground_truth_labels"),
        )
    finally:
        if owned_conn is not None:
            owned_conn.close()

    report = result.report
    projected = report.model_dump(mode="json")
    components = []
    for component in projected["components"]:
        flat = dict(component)
        flat.update(component.get("nutrients") or {})
        components.append(flat)
    return {
        "status": report.status.value,
        "tier": report.tier.value,
        "components": components,
        "questions": projected["questions"],
        "confidence": report.meal.confidence,
        "meal_totals": projected["meal"]["totals"],
        "provenance": projected["provenance"],
        "limitations": projected["limitations"],
        "report": projected,
        "state": result.state,
    }
