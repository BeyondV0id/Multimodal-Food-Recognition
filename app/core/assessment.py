"""Resolve visual evidence against food records and assess each component."""

from __future__ import annotations

from math import isfinite
from typing import Literal

from pydantic import BaseModel, Field

from app.core.confidence import band, calibrate, cap_confidence, fuse
from app.core.constants import LOW_IMAGE_QUALITY, TAU_ACCEPT
from app.core.critic import macro_mass_issue, nutrient_issue
from app.core.errors import PipelineError
from app.core.nutrition import scale_nutrients
from app.core.perception import PerceivedComponent, box_area, box_of, label_key
from app.core.portion import ScaleAnchor, estimate_portion
from app.core.schemas import ComponentResult, FoodRef, ImageInfo, Nutrients, ProvenanceRecord
from app.rag.retriever import FoodRecord, KnowledgeBase, SearchHit

MatchType = Literal["alias", "fuzzy", "semantic", "api", "composite", "none"]


class CardInput(BaseModel):
    ord: int
    evidence: PerceivedComponent
    identity_score: float = 0.72
    flags: list[str] = Field(default_factory=list)
    food_override: int | None = None
    mass_override: float | None = None
    user_corrected: bool = False


class Alternative(BaseModel):
    ref: FoodRef
    score: float
    kcal_per_100g: float | None = None


class Assessment(BaseModel):
    result: ComponentResult
    sigma_log: float
    raw_confidence: float
    match_score: float
    alternatives: list[Alternative]
    provenance: list[ProvenanceRecord]


PREPARED_FALLBACK_STATES = ("cooked", "gravy", "fried", "liquid", "mixed", "raw")


def _match(
    kb: KnowledgeBase, evidence: PerceivedComponent, *, allow_state_fallback: bool = False
) -> SearchHit | None:
    label = label_key(evidence.label)
    if label.startswith(("unknown", "unidentified")):
        return None
    names = tuple(dict.fromkeys(filter(None, (evidence.label, evidence.local_name))))
    states: tuple[str, ...] = (evidence.physical_state,)
    if allow_state_fallback:
        states = (
            evidence.physical_state,
            *(s for s in PREPARED_FALLBACK_STATES if s != evidence.physical_state),
        )
    for state in states:
        for composite in (
            (evidence.is_composite, not evidence.is_composite)
            if allow_state_fallback
            else (evidence.is_composite,)
        ):
            matches = [kb.match(name, state, is_composite=composite) for name in names]
            best = max(
                (hit for hit in matches if hit and hit.score >= TAU_ACCEPT),
                key=lambda hit: hit.score,
                default=None,
            )
            if best is not None:
                return best
    return None


def _record(
    kb: KnowledgeBase, card: CardInput
) -> tuple[FoodRecord | None, float, MatchType, list[Alternative]]:
    if card.food_override is not None:
        food = kb.get(card.food_override)
        if food is None:
            raise PipelineError(
                "FOOD_NOT_FOUND", 422, "The selected food no longer exists in the knowledge base."
            )
        return food, 1.0, "composite" if food.ref.is_composite else "alias", []

    evidence = card.evidence
    match = _match(kb, evidence, allow_state_fallback=card.user_corrected)
    if match is None:
        return None, 0.0, "none", []
    hits = kb.search(evidence.label, match.food.ref.physical_state, limit=3)
    alternatives = [
        Alternative(
            ref=candidate.food.ref,
            score=candidate.score,
            kcal_per_100g=candidate.food.per_100g.get("kcal"),
        )
        for candidate in hits
        if candidate.food.ref.food_id != match.food.ref.food_id
        and candidate.food.ref.is_composite == match.food.ref.is_composite
        and candidate.score >= TAU_ACCEPT
    ]
    return match.food, match.score, match.match_type, alternatives


def evaluate_card(
    kb: KnowledgeBase,
    card: CardInput,
    image: ImageInfo,
    anchor: ScaleAnchor | None,
    calibration: list[tuple[float, float]],
) -> Assessment:
    food, score, match_type, alternatives = _record(kb, card)
    portion = estimate_portion(card.evidence, food, image, anchor, card.mass_override)
    flags = list(card.flags)
    if food is None:
        flags.append("unmatched")
    if not card.mass_override and portion.detail.method == "household_prior":
        flags.append("household_prior")
    if card.evidence.is_composite:
        flags.append("visible_composite")
    if card.evidence.occlusion >= 0.35:
        flags.append("occluded")

    per_100g = food.per_100g.copy() if food else {}
    scaled = scale_nutrients(per_100g, portion.grams)
    derived_energy = False
    if food and scaled["kcal"] is None:
        protein, carbs, fat = scaled["protein_g"], scaled["carb_g"], scaled["fat_g"]
        if protein is not None and carbs is not None and fat is not None:
            scaled["kcal"] = 4 * protein + 4 * carbs + 9 * fat
            flags.append("energy_derived")
            derived_energy = True
    if nutrient_issue(
        per_100g.get("kcal"),
        per_100g.get("protein_g"),
        per_100g.get("carb_g"),
        per_100g.get("fat_g"),
    ):
        flags.append("source_inconsistency")
    macro_veto = macro_mass_issue(
        portion.grams, scaled["protein_g"], scaled["carb_g"], scaled["fat_g"]
    )
    if macro_veto:
        flags.append("macro_mass_inconsistency")
    if portion.detail.features.get("unbounded_mass_g", portion.grams) != portion.grams:
        flags.append("portion_clamped")

    margin = max(0.0, score - alternatives[0].score) if alternatives else score
    is_composite = card.evidence.is_composite or (food is not None and food.ref.is_composite)
    s_crit = (
        0.0
        if macro_veto
        else (0.5 if "source_inconsistency" in flags or "portion_clamped" in flags else 1.0)
    )
    signals: dict[str, float | bool] = {
        "matched": food is not None,
        "bbox_area": box_area(box_of(card.evidence)),
        "composite": is_composite,
        "mass": portion.grams,
        "critic_veto": macro_veto,
        "severe_blur": image.quality < LOW_IMAGE_QUALITY,
        "s_ident": card.identity_score,
        "s_retr": margin,
        "s_port": portion.plausibility,
        "s_crit": s_crit,
        "s_img": image.quality,
        "s_state": 0.5 if is_composite else 1.0,
        "s_cover": 1.0 - card.evidence.occlusion,
    }
    raw = fuse(signals)
    confidence = cap_confidence(calibrate(raw, calibration), signals)
    if card.user_corrected and food is not None:
        confidence = 1.0
    labels = card.evidence.label.replace("_", " ").strip()
    result = ComponentResult(
        ord=card.ord,
        label=card.evidence.label,
        display_label=food.ref.name if food else labels.capitalize(),
        bbox_norm=box_of(card.evidence),
        food=food.ref if food else None,
        mass_g=portion.grams,
        mass_range=portion.interval,
        portion=portion.detail,
        nutrients=Nutrients.model_validate(scaled),
        nutrition_per_100g=Nutrients.model_validate(per_100g) if food else None,
        confidence=round(confidence, 4),
        confidence_band=band(confidence),
        flags=list(dict.fromkeys(flags)),
        match_type=match_type,
    )
    provenance = []
    if food:
        for key, value in scaled.items():
            if value is None or not isfinite(value):
                continue
            note = food.nutrient_notes.get(key)
            if key == "kcal" and derived_energy:
                note = "Calculated from the record's reported protein, carbohydrate and fat using 4/4/9 kcal per gram."
            provenance.append(
                ProvenanceRecord(
                    component_ord=card.ord,
                    nutrient=key,
                    value=value,
                    source=food.ref.source,
                    source_ref=food.ref.source_ref,
                    note=note,
                )
            )
    return Assessment(
        result=result,
        sigma_log=portion.sigma_log,
        raw_confidence=raw,
        match_score=score,
        alternatives=alternatives,
        provenance=provenance,
    )
