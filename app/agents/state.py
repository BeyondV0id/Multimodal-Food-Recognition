"""Typed LangGraph state, runtime context, and resumable checkpoints.

Single source of truth for what flows between nodes (GraphState), what is
injected per run (GraphContext), and what is persisted between a report and
its corrections (Checkpoint). See docs/02-modules.md §14.3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from pydantic import BaseModel, Field

from app.core.assessment import Assessment, CardInput
from app.core.constants import COMPUTE_VERSION, PROMPT_VERSION
from app.core.intake import PreparedImage
from app.core.perception import IngredientEstimate, PerceivedComponent
from app.core.schemas import AnalysisResponse, ComponentResult, ProvenanceRecord, Tier
from app.providers.base import CallMeta, VisionProvider
from app.rag.retriever import KnowledgeBase


class Checkpoint(BaseModel):
    provider: str
    model: str
    prompt_version: str = PROMPT_VERSION
    compute_version: str = COMPUTE_VERSION
    kb_version: str
    context: str | None = None
    cards: list[CardInput]
    assessments: list[Assessment]
    anchors: list[PerceivedComponent]
    calibration: list[tuple[float, float]]
    round: int = 0
    resolved: set[str] = Field(default_factory=set)
    limitations: list[str] = Field(default_factory=list)
    skipped: bool = False
    # Direct-VLM method (Wang et al. 2026); defaults keep grounded states valid.
    method: str = "grounded"
    direct_components: list[ComponentResult] = Field(default_factory=list)
    direct_provenance: list[ProvenanceRecord] = Field(default_factory=list)
    view_count: int = 1


@dataclass(slots=True)
class PipelineResult:
    report: AnalysisResponse
    state: dict[str, Any]
    calls: list[CallMeta] = field(default_factory=list)


class GraphState(TypedDict, total=False):
    cards: list[CardInput]
    anchors: list[PerceivedComponent]
    scene: str
    tier: Tier
    limitations: list[str]
    assessments: list[Assessment]
    calibration: list[tuple[float, float]]
    estimates: list[IngredientEstimate]
    direct_components: list[ComponentResult]
    direct_provenance: list[ProvenanceRecord]


@dataclass(slots=True)
class GraphContext:
    image: PreparedImage
    provider: VisionProvider
    knowledge: KnowledgeBase
    context: str | None
    tier_override: Tier | None
    images: list[PreparedImage] | None = None
    ground_truth_labels: list[str] | None = None
