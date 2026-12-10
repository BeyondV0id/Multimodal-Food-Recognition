"""Report node: grounded report assembly incl. clarification question selection."""

from __future__ import annotations

from datetime import datetime

from app.agents.state import Checkpoint
from app.config import Settings
from app.core.clarify import select_questions
from app.core.report import assemble_report
from app.core.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ImageInfo,
    Question,
    Tier,
)


def make_grounded_report(
    checkpoint: Checkpoint,
    config: Settings,
    analysis_id: str,
    created_at: datetime,
    tier: Tier,
    image: ImageInfo,
    latency_ms: int | None,
) -> AnalysisResponse:
    energies = [
        item.result.nutrients.kcal
        for item in checkpoint.assessments
        if item.result.nutrients.kcal is not None
    ]
    questions: list[Question] = []
    if not checkpoint.skipped and checkpoint.round < config.max_clarify_rounds:
        questions = select_questions(
            checkpoint.assessments,
            checkpoint.round,
            checkpoint.resolved,
            sum(energies) if energies else None,
        )
    status = AnalysisStatus.complete
    if questions:
        status = AnalysisStatus.needs_clarification
    elif not checkpoint.assessments and not checkpoint.skipped:
        status = AnalysisStatus.partial
    return assemble_report(
        analysis_id=analysis_id,
        created_at=created_at,
        tier=tier,
        image=image,
        assessments=checkpoint.assessments,
        questions=questions,
        extra_limitations=checkpoint.limitations,
        status=status,
        kb_version=checkpoint.kb_version,
        model=checkpoint.model,
        latency_ms=latency_ms,
    )
