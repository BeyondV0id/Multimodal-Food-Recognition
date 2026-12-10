"""Router node (legacy dict-state adapter).

Delegates tier selection to the single implementation in
``app.core.router.choose_tier`` (thresholds in ``app.core.constants``);
unknown quality is treated as 0.0 (conservative T2), never assumed sharp.
"""

from __future__ import annotations

from typing import Any

from app.core.router import choose_tier


def route(state: dict[str, Any]) -> dict[str, Any]:
    tier = choose_tier(
        float(state.get("quality", 0.0)),
        str(state.get("scene_complexity", "mixed")),
        list(state.get("components", [])),
    )
    return {"tier": tier.value}
