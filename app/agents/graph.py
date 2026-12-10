"""LangGraph wiring and run orchestration.

Node logic lives in ``app.agents.nodes`` (perception, router, verify,
assessment, estimate, reporting, revise); this module only builds the two
graphs and drives a run to a checkpointed report:

- direct_vlm (Wang et al. 2026, default): perceive_progressive ->
  estimate_direct -> assess_direct
- grounded (benchmark baseline): perceive_single -> route_tier ->
  verify_components -> assess_grounded -> reporting
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from time import perf_counter

from langgraph.graph import END, START, StateGraph

from app.agents.nodes.assessment import assess_grounded
from app.agents.nodes.estimate import assess_direct, estimate_direct
from app.agents.nodes.perception import perceive_progressive, perceive_single
from app.agents.nodes.reporting import make_grounded_report
from app.agents.nodes.revise import revise_analysis
from app.agents.nodes.router import route_tier
from app.agents.nodes.verify import verify_components
from app.agents.state import Checkpoint, GraphContext, GraphState, PipelineResult
from app.config import Settings
from app.core.constants import ESTIMATE_PROMPT_VERSION, PROMPT_VERSION
from app.core.intake import PreparedImage
from app.core.report import assemble_direct_report
from app.core.router import choose_tier
from app.core.schemas import AnalysisStatus, Tier
from app.providers import get_provider
from app.providers.base import VisionProvider
from app.rag.retriever import KnowledgeBase

__all__ = [
    "Checkpoint",
    "GraphContext",
    "GraphState",
    "PipelineResult",
    "analyze",
    "revise",
]

# Public revision entry point (used by the API routes).
revise = revise_analysis


def _build_direct_graph():
    graph = StateGraph(GraphState, context_schema=GraphContext)
    graph.add_node("perceive_progressive", perceive_progressive)
    graph.add_node("estimate_direct", estimate_direct)
    graph.add_node("assess_direct", assess_direct)
    graph.add_edge(START, "perceive_progressive")
    graph.add_edge("perceive_progressive", "estimate_direct")
    graph.add_edge("estimate_direct", "assess_direct")
    graph.add_edge("assess_direct", END)
    return graph.compile()


_DIRECT_GRAPH = _build_direct_graph()


def _build_graph():
    graph = StateGraph(GraphState, context_schema=GraphContext)
    graph.add_node("perceive", perceive_single)
    graph.add_node("route", route_tier)
    graph.add_node("verify", verify_components)
    graph.add_node("assess", assess_grounded)
    graph.add_edge(START, "perceive")
    graph.add_edge("perceive", "route")
    graph.add_edge("route", "verify")
    graph.add_edge("verify", "assess")
    graph.add_edge("assess", END)
    return graph.compile()


_GRAPH = _build_graph()


def _analyze_direct(
    analysis_id: str,
    views: list[PreparedImage],
    context: str | None,
    config: Settings,
    run: GraphContext,
    provider: VisionProvider,
    created_at: datetime,
    start: float,
) -> PipelineResult:
    """Paper method: progressive recognition, then direct nutrient estimation."""
    result: GraphState = _DIRECT_GRAPH.invoke({}, context=run)
    limits = list(result.get("limitations", []))
    if config.mock_mode:
        limits.append(
            "Demo mode uses deterministic sample components. It does not identify foods in the uploaded photo."
        )
    elif provider.model != config.model:
        limits.append("The fallback vision model supplied the food identification and estimates.")
    limits.append(
        "Nutrient values are direct vision-model estimates following Wang et al. (2026), "
        "not database-grounded values; the paper finds such estimates unreliable even with correct ingredients."
    )
    if run.ground_truth_labels:
        limits.append(
            "Ground-truth ingredient labels were supplied to the estimation step (labeled condition)."
        )
    tier = run.tier_override or choose_tier(
        views[0].info.quality,
        result.get("scene", "mixed"),
        [card.evidence for card in result.get("cards", [])],
    )
    checkpoint = Checkpoint(
        provider=provider.name,
        model=provider.model,
        prompt_version=f"{PROMPT_VERSION}+{ESTIMATE_PROMPT_VERSION}",
        kb_version=config.kb_version,
        context=context,
        cards=result.get("cards", []),
        assessments=[],
        anchors=result.get("anchors", []),
        calibration=[],
        limitations=limits,
        method="direct_vlm",
        direct_components=result.get("direct_components", []),
        direct_provenance=result.get("direct_provenance", []),
        view_count=len(views),
    )
    latency_ms = 0 if config.mock_mode else round((perf_counter() - start) * 1000)
    components = result.get("direct_components", [])
    report = assemble_direct_report(
        analysis_id=analysis_id,
        created_at=created_at,
        tier=tier,
        image=views[0].info,
        components=components,
        provenance=result.get("direct_provenance", []),
        extra_limitations=limits,
        status=AnalysisStatus.complete if components else AnalysisStatus.partial,
        kb_version=config.kb_version,
        model=provider.model,
        latency_ms=latency_ms,
    )
    return PipelineResult(report, checkpoint.model_dump(mode="json"), provider.calls)


def analyze(
    analysis_id: str,
    image: PreparedImage,
    context: str | None,
    config: Settings,
    conn: sqlite3.Connection,
    tier_override: Tier | None = None,
    images: list[PreparedImage] | None = None,
    ground_truth_labels: list[str] | None = None,
) -> PipelineResult:
    created_at = datetime.now(UTC)
    start = perf_counter()
    views = images or [image]
    provider = get_provider(config, views[0].sha256)
    run = GraphContext(
        image,
        provider,
        KnowledgeBase(conn, chroma_dir=config.chroma_dir),
        context,
        tier_override,
        images=views,
        ground_truth_labels=ground_truth_labels,
    )
    if config.estimation_method == "direct_vlm":
        return _analyze_direct(
            analysis_id, views, context, config, run, provider, created_at, start
        )
    result: GraphState = _GRAPH.invoke({}, context=run)
    limits = result["limitations"]
    if config.mock_mode:
        limits.append(
            "Demo mode uses deterministic sample components. It does not identify foods in the uploaded photo."
        )
    elif provider.model != config.model:
        limits.append("The free fallback vision model supplied the food identification.")
    if not result["calibration"]:
        limits.append(
            "Confidence uses evidence heuristics until weighed development images are available for calibration."
        )
    checkpoint = Checkpoint(
        provider=provider.name,
        model=provider.model,
        kb_version=config.kb_version,
        context=context,
        cards=result["cards"],
        assessments=result["assessments"],
        anchors=result["anchors"],
        calibration=result["calibration"],
        limitations=limits,
    )
    latency_ms = 0 if config.mock_mode else round((perf_counter() - start) * 1000)
    report = make_grounded_report(
        checkpoint,
        config,
        analysis_id,
        created_at,
        result["tier"],
        image.info,
        latency_ms,
    )
    return PipelineResult(report, checkpoint.model_dump(mode="json"), provider.calls)
