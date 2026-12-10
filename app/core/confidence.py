"""Confidence fusion + isotonic calibration (pure Python)."""

from __future__ import annotations

from typing import Literal, Mapping

from app.core.constants import (
    MAX_COMPOSITE_PRIOR_G,
    TAU_HIGH_BAND,
    TAU_MEDIUM_BAND,
    TINY_BBOX_FRACTION,
)

WEIGHTS = {
    "s_ident": 0.28,
    "s_retr": 0.20,
    "s_port": 0.18,
    "s_crit": 0.14,
    "s_img": 0.08,
    "s_state": 0.07,
    "s_cover": 0.05,
}


def cap_confidence(raw: float, signals: Mapping[str, float | bool]) -> float:
    if not signals.get("matched", True):
        raw = min(raw, 0.25)
    if signals.get("bbox_area", 1.0) < TINY_BBOX_FRACTION:
        raw = min(raw, 0.45)
    if signals.get("composite") and signals.get("mass", 0) > MAX_COMPOSITE_PRIOR_G:
        raw = min(raw, 0.60)
    if signals.get("critic_veto"):
        raw = min(raw, 0.40)
    if signals.get("severe_blur"):
        raw = min(raw, 0.55)
    return max(0.0, min(1.0, raw))


def fuse(signals: Mapping[str, float | bool]) -> float:
    raw = sum(weight * float(signals.get(name, 0.0)) for name, weight in WEIGHTS.items())
    return cap_confidence(raw, signals)


def calibrate(raw: float, isotonic_points: list[tuple[float, float]] | None = None) -> float:
    """Piecewise-linear isotonic calibration. Identity if no model fitted."""
    if not isotonic_points:
        return raw
    pts = sorted(isotonic_points)
    if raw <= pts[0][0]:
        return pts[0][1]
    if raw >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= raw <= x1:
            t = (raw - x0) / (x1 - x0) if x1 != x0 else 0.0
            return y0 + t * (y1 - y0)
    return raw


def band(confidence: float) -> Literal["high", "medium", "low"]:
    if confidence >= TAU_HIGH_BAND:
        return "high"
    if confidence >= TAU_MEDIUM_BAND:
        return "medium"
    return "low"
