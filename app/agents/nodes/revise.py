"""Revision nodes: apply user corrections/clarification answers to a checkpoint (grounded re-evaluation or direct rescaling)."""

from __future__ import annotations

import sqlite3
from typing import Any

from pydantic import ValidationError

from app.agents.nodes.reporting import make_grounded_report
from app.agents.state import Checkpoint, PipelineResult
from app.config import Settings
from app.core.assessment import CardInput, evaluate_card
from app.core.constants import (
    MAX_COMPONENTS,
)
from app.core.errors import PipelineError
from app.core.perception import (
    PerceivedComponent,
)
from app.core.portion import find_anchor
from app.core.report import assemble_direct_report
from app.core.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ComponentResult,
    Correction,
    Nutrients,
    Question,
)
from app.rag.retriever import KnowledgeBase


def edit_card(card: CardInput, correction: Correction) -> CardInput:
    update: dict[str, Any] = {"user_corrected": True}
    if correction.label is not None:
        label = correction.label[:100]
        update["evidence"] = card.evidence.model_copy(update={"label": label, "local_name": None})
        update["food_override"] = None
    if correction.food_id is not None:
        update["food_override"] = correction.food_id
    if correction.mass_g is not None:
        update["mass_override"] = correction.mass_g
    return card.model_copy(update=update)


def new_card(ordinal: int, correction: Correction) -> CardInput:
    if correction.label is None and correction.food_id is None:
        raise PipelineError("INVALID_REQUEST", 422, "Provide a label or choose a food.")
    evidence = PerceivedComponent(
        label=correction.label[:100] if correction.label else "user_added_food",
        bbox_norm=[0.0, 0.0, 1.0, 1.0],
        relative_size="medium",
        physical_state="cooked",
        is_container=False,
        occlusion=0.0,
    )
    return edit_card(CardInput(ord=ordinal, evidence=evidence, flags=["user_added"]), correction)


def answer_question(question: Question, value: str) -> Correction:
    chosen = any(option.value == value for option in question.options)
    if chosen and value.startswith("mass:"):
        return Correction(mass_g=float(value.removeprefix("mass:")))
    if chosen and value.startswith("food:"):
        return Correction(food_id=int(value.removeprefix("food:")))
    if question.allow_free_text:
        try:
            return Correction(label=value)
        except ValidationError as exc:
            raise PipelineError(
                "INVALID_REQUEST", 422, "Use a food name up to 120 characters."
            ) from exc
    raise PipelineError("INVALID_REQUEST", 422, "Choose one of the listed answers.")


def revise_direct(
    check: Checkpoint,
    report: AnalysisResponse,
    conn: sqlite3.Connection,
    *,
    corrections: dict[int, Correction] | None = None,
    addition: Correction | None = None,
    answers: dict[str, str] | None = None,
    skip_remaining: bool = False,
) -> PipelineResult:
    if answers is not None or skip_remaining:
        raise PipelineError(
            "STATE_CONFLICT", 409, "Direct-estimate reports have no clarification questions."
        )
    components = {
        c.ord: c.model_copy(deep=True) for c in (check.direct_components or report.components)
    }
    provenance = [p.model_copy(deep=True) for p in check.direct_provenance]
    scaled = False
    for ordinal, correction in (corrections or {}).items():
        component = components.get(ordinal)
        if component is None:
            raise PipelineError("STATE_CONFLICT", 409, "This component is unavailable.")
        updates: dict[str, Any] = {"flags": [*component.flags, "user_corrected"]}
        if correction.label is not None:
            label = correction.label[:120]
            updates["label"] = label
            updates["display_label"] = label.replace("_", " ").strip().capitalize()
        if correction.food_id is not None:
            food = KnowledgeBase(conn).get(correction.food_id)
            if food is None:
                raise PipelineError(
                    "FOOD_NOT_FOUND",
                    422,
                    "The selected food no longer exists in the knowledge base.",
                )
            updates["food"] = food.ref
        if correction.mass_g is not None:
            old_mass = component.mass_g
            if old_mass and old_mass > 0:
                factor = correction.mass_g / old_mass
                estimates = component.nutrients.model_dump()
                updates["nutrients"] = Nutrients.model_validate(
                    {
                        key: (value * factor if value is not None else None)
                        for key, value in estimates.items()
                    }
                )
                for record in provenance:
                    if record.component_ord == ordinal and record.value is not None:
                        record.value = record.value * factor
                scaled = True
            updates["mass_g"] = correction.mass_g
            updates["flags"] = [*updates["flags"], "user_override"]
        updates["confidence"] = 1.0
        updates["confidence_band"] = "high"
        components[ordinal] = component.model_copy(update=updates)
    if addition is not None:
        if len(components) >= MAX_COMPONENTS:
            raise PipelineError(
                "INVALID_REQUEST",
                422,
                f"An analysis can contain up to {MAX_COMPONENTS} components.",
            )
        if addition.label is None and addition.food_id is None:
            raise PipelineError("INVALID_REQUEST", 422, "Provide a label or choose a food.")
        ordinal = max(components, default=-1) + 1
        label = addition.label[:120] if addition.label else "user_added_food"
        food_ref = None
        if addition.food_id is not None:
            food = KnowledgeBase(conn).get(addition.food_id)
            if food is None:
                raise PipelineError(
                    "FOOD_NOT_FOUND",
                    422,
                    "The selected food no longer exists in the knowledge base.",
                )
            food_ref = food.ref
            label = food.ref.name
        components[ordinal] = ComponentResult(
            ord=ordinal,
            label=label,
            display_label=label.replace("_", " ").strip().capitalize(),
            bbox_norm=(0.0, 0.0, 1.0, 1.0),
            food=food_ref,
            mass_g=addition.mass_g,
            nutrients=Nutrients(),
            confidence=1.0,
            confidence_band="high",
            flags=["user_added", "needs_direct_estimate"],
            match_type="none",
        )
    limitations = list(check.limitations)
    if scaled:
        limitations.append(
            "User-corrected masses scale the direct estimates proportionally; they do not re-ground nutrients in the database."
        )
    check.direct_components = [components[k] for k in sorted(components)]
    check.direct_provenance = provenance
    check.limitations = limitations
    result_report = assemble_direct_report(
        analysis_id=report.analysis_id,
        created_at=report.created_at,
        tier=report.tier,
        image=report.image,
        components=check.direct_components,
        provenance=provenance,
        extra_limitations=limitations,
        status=AnalysisStatus.complete if check.direct_components else AnalysisStatus.partial,
        kb_version=check.kb_version,
        model=check.model,
        latency_ms=report.latency_ms,
    )
    return PipelineResult(result_report, check.model_dump(mode="json"))


def revise_analysis(
    report: AnalysisResponse,
    state: dict[str, Any],
    config: Settings,
    conn: sqlite3.Connection,
    *,
    corrections: dict[int, Correction] | None = None,
    addition: Correction | None = None,
    answers: dict[str, str] | None = None,
    skip_remaining: bool = False,
) -> PipelineResult:
    try:
        check = Checkpoint.model_validate(state)
    except ValidationError as exc:
        raise PipelineError(
            "STATE_CONFLICT", 409, "This saved analysis needs a new upload before it can be edited."
        ) from exc
    if check.method == "direct_vlm":
        return revise_direct(
            check,
            report,
            conn,
            corrections=corrections,
            addition=addition,
            answers=answers,
            skip_remaining=skip_remaining,
        )
    cards = {card.ord: card for card in check.cards}
    assessments = {item.result.ord: item for item in check.assessments}
    changed: set[int] = set()
    for ordinal, correction in (corrections or {}).items():
        if ordinal not in cards:
            raise PipelineError("STATE_CONFLICT", 409, "This component is unavailable.")
        cards[ordinal] = edit_card(cards[ordinal], correction)
        if correction.food_id is not None or correction.label is not None:
            check.resolved.add(f"identity_{ordinal}")
        if correction.mass_g is not None:
            check.resolved.add(f"portion_{ordinal}")
        changed.add(ordinal)
    if addition is not None:
        if len(cards) >= MAX_COMPONENTS:
            raise PipelineError(
                "INVALID_REQUEST",
                422,
                f"An analysis can contain up to {MAX_COMPONENTS} components.",
            )
        ordinal = max(cards, default=-1) + 1
        cards[ordinal] = new_card(ordinal, addition)
        changed.add(ordinal)
    if answers is not None or skip_remaining:
        if report.status != AnalysisStatus.needs_clarification:
            raise PipelineError(
                "STATE_CONFLICT", 409, "This report has no questions waiting for answers."
            )
        questions = {question.id: question for question in report.questions}
        for question_id, value in (answers or {}).items():
            question = questions.get(question_id)
            if question is None or question.component_ord not in cards:
                raise PipelineError(
                    "INVALID_REQUEST", 422, "A submitted question is no longer available."
                )
            ordinal = question.component_ord
            cards[ordinal] = edit_card(cards[ordinal], answer_question(question, value))
            changed.add(ordinal)
            check.resolved.add(question_id)
        check.round += 1
    if skip_remaining:
        check.skipped = True
        check.limitations.append("The remaining clarifications were skipped.")

    check.cards = list(cards.values())
    if changed:
        kb = KnowledgeBase(conn, chroma_dir=config.chroma_dir)
        anchor = find_anchor(check.anchors, report.image, check.context)
        for ordinal in sorted(changed):
            assessments[ordinal] = evaluate_card(
                kb, cards[ordinal], report.image, anchor, check.calibration
            )
    check.assessments = list(assessments.values())
    result = make_grounded_report(
        check,
        config,
        report.analysis_id,
        report.created_at,
        report.tier,
        report.image,
        report.latency_ms,
    )
    return PipelineResult(result, check.model_dump(mode="json"))
