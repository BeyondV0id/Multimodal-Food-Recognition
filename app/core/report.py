"""Assemble the complete typed explanation from computed assessments."""

from __future__ import annotations

from datetime import datetime
from math import sqrt
from random import Random

from app.core.assessment import Assessment
from app.core.constants import DISCLAIMER, KCAL_RNG_SEED, KCAL_SAMPLES
from app.core.critic import meal_issue
from app.core.nutrition import macro_split, sum_nutrients
from app.core.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ComponentResult,
    ImageInfo,
    MacroSplit,
    MealSummary,
    Nutrients,
    ProvenanceRecord,
    Question,
    Tier,
)


def _energy_range(assessments: list[Assessment]) -> tuple[float | None, float | None, float | None]:
    energy = [
        (item.result.nutrients.kcal, item.sigma_log)
        for item in assessments
        if item.result.nutrients.kcal is not None
    ]
    if not energy:
        return None, None, None
    rng = Random(KCAL_RNG_SEED)
    totals = sorted(
        sum(kcal * rng.lognormvariate(0, sigma) for kcal, sigma in energy)
        for _ in range(KCAL_SAMPLES)
    )
    return (
        totals[round(0.1 * (KCAL_SAMPLES - 1))],
        totals[round(0.5 * (KCAL_SAMPLES - 1))],
        totals[round(0.9 * (KCAL_SAMPLES - 1))],
    )


def assemble_direct_report(
    *,
    analysis_id: str,
    created_at: datetime,
    tier: Tier,
    image: ImageInfo,
    components: list[ComponentResult],
    provenance: list[ProvenanceRecord],
    extra_limitations: list[str],
    status: AnalysisStatus,
    kb_version: str,
    model: str,
    latency_ms: int | None,
) -> AnalysisResponse:
    """Assemble a report from direct VLM nutrient estimates (paper method).

    Totals are plain sums of the per-ingredient direct estimates; the
    P10/P50/P90 fields carry the same point total because Wang et al.
    evaluate point estimates (MAE/RelErr), not predictive intervals.
    """
    estimated = [part for part in components if part.nutrients.kcal is not None]
    total_mass = sum(part.mass_g or 0.0 for part in components)
    estimated_mass = sum(part.mass_g or 0.0 for part in estimated)
    coverage = estimated_mass / total_mass if total_mass else 0.0
    confidence = (
        sum((part.mass_g or 0.0) * part.confidence for part in estimated) / estimated_mass
        if estimated_mass
        else 0.0
    )
    totals = sum_nutrients([part.nutrients.model_dump() for part in components])
    macro = macro_split(totals)
    limitations = list(extra_limitations)
    if len(estimated) < len(components):
        limitations.append(
            "Some ingredients have no direct nutrient estimate; totals cover estimated ingredients only."
        )
    if not components:
        limitations.append(
            "No visible food components could be identified. Try a clear photo of the entire plate."
        )
    return AnalysisResponse(
        analysis_id=analysis_id,
        created_at=created_at,
        status=status,
        tier=tier,
        image=image,
        meal=MealSummary(
            n_components=len(components),
            n_matched=len(estimated),
            matched_mass_pct=round(coverage, 4),
            kcal_p10=totals.get("kcal"),
            kcal_p50=totals.get("kcal"),
            kcal_p90=totals.get("kcal"),
            totals=Nutrients.model_validate(totals),
            macro_split=MacroSplit.model_validate(macro) if macro is not None else None,
            confidence=round(confidence, 4),
        ),
        components=components,
        questions=[],
        provenance=provenance,
        limitations=list(dict.fromkeys(limitations)),
        disclaimer=DISCLAIMER,
        kb_version=kb_version,
        model=model,
        latency_ms=latency_ms,
    )


def assemble_report(
    *,
    analysis_id: str,
    created_at: datetime,
    tier: Tier,
    image: ImageInfo,
    assessments: list[Assessment],
    questions: list[Question],
    extra_limitations: list[str],
    status: AnalysisStatus,
    kb_version: str,
    model: str,
    latency_ms: int | None,
) -> AnalysisResponse:
    components = [item.result for item in assessments]
    matched = [part for part in components if part.food is not None]
    total_mass = sum(part.mass_g or 0.0 for part in components)
    matched_mass = sum(part.mass_g or 0.0 for part in matched)
    coverage = matched_mass / total_mass if total_mass else 0.0
    confidence = (
        sqrt(coverage)
        * sum((part.mass_g or 0.0) * part.confidence for part in matched)
        / matched_mass
        if matched_mass
        else 0.0
    )
    totals = sum_nutrients([part.nutrients.model_dump() for part in components])
    macro = macro_split(totals)
    p10, p50, p90 = _energy_range(assessments)
    limitations = list(extra_limitations)
    if len(matched) < len(components):
        limitations.append(
            "Meal totals and intervals cover matched foods only. Unmatched portions are excluded."
        )
    if any("household_prior" in part.flags for part in components):
        limitations.append("Some portions use household serving estimates.")
    if any(part.portion and part.portion.anchor for part in components):
        limitations.append("Some portions use assumed reference-object dimensions.")
    if any("visible_composite" in part.flags for part in components):
        limitations.append(
            "The composition of mixed dishes may vary from the reference preparation."
        )
    if any("source_inconsistency" in part.flags for part in components):
        limitations.append(
            "At least one reference's energy and macronutrient values differ substantially."
        )
    if issue := meal_issue(components):
        limitations.append(issue)
    if not components:
        limitations.append(
            "No visible food components could be identified. Try a clear photo of the entire plate."
        )
    return AnalysisResponse(
        analysis_id=analysis_id,
        created_at=created_at,
        status=status,
        tier=tier,
        image=image,
        meal=MealSummary(
            n_components=len(components),
            n_matched=len(matched),
            matched_mass_pct=round(coverage, 4),
            kcal_p10=p10,
            kcal_p50=p50,
            kcal_p90=p90,
            totals=Nutrients.model_validate(totals),
            macro_split=MacroSplit.model_validate(macro) if macro is not None else None,
            confidence=round(confidence, 4),
        ),
        components=components,
        questions=questions,
        provenance=[record for item in assessments for record in item.provenance],
        limitations=list(dict.fromkeys(limitations)),
        disclaimer=DISCLAIMER,
        kb_version=kb_version,
        model=model,
        latency_ms=latency_ms,
    )
