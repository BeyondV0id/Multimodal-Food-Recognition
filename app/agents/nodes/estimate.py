"""Direct estimation nodes (Wang et al. 2026 Tasks 1-2): labeled/unlabeled nutrient estimation and mapping onto recognized cards."""

from __future__ import annotations

from difflib import SequenceMatcher

from langgraph.runtime import Runtime

from app.agents.state import GraphContext, GraphState
from app.core.assessment import CardInput
from app.core.confidence import band as confidence_band
from app.core.constants import (
    MAX_COMPONENTS,
    MAX_ESTIMATE_TOKENS,
    PERCEPTION_TEMPERATURE,
)
from app.core.perception import (
    IngredientEstimate,
    NutrientEstimates,
    PerceivedComponent,
    box_of,
    label_key,
)
from app.core.schemas import (
    ComponentResult,
    Nutrients,
    ProvenanceRecord,
)
from app.prompts.registry import render_prompt


def estimate_direct(state: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    """Direct nutrient estimation (paper Task 2), labeled or unlabeled."""
    run = runtime.context
    views = run.images or [run.image]
    cards = state["cards"]
    labeled = bool(run.ground_truth_labels)
    if labeled:
        assert run.ground_truth_labels is not None
        by_key = {label_key(card.evidence.label): card for card in cards}
        relabeled: list[CardInput] = []
        for ordinal, label in enumerate(run.ground_truth_labels[:MAX_COMPONENTS]):
            existing = by_key.get(label_key(label))
            if existing is not None:
                relabeled.append(
                    existing.model_copy(
                        update={
                            "ord": ordinal,
                            "evidence": existing.evidence.model_copy(
                                update={"label": label_key(label).replace(" ", "_")}
                            ),
                        }
                    )
                )
            else:
                relabeled.append(
                    CardInput(
                        ord=ordinal,
                        evidence=PerceivedComponent(
                            label=label_key(label).replace(" ", "_"),
                            bbox_norm=[0.0, 0.0, 1.0, 1.0],
                            relative_size="medium",
                            physical_state="mixed",
                            is_container=False,
                            occlusion=0.5,
                        ),
                        identity_score=1.0,
                        flags=["ground_truth_label"],
                    )
                )
        cards = relabeled
    labels = [card.evidence.label for card in cards]
    system, user = render_prompt(
        "estimate",
        ingredients=[{"label": label} for label in labels],
        labeled=labeled,
        context=run.context or "",
    )
    response = run.provider.structured(
        images=[view.data for view in views],
        system=system,
        user=user,
        schema=NutrientEstimates,
        agent="estimate",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_ESTIMATE_TOKENS,
    )
    return {"cards": cards, "estimates": list(response.ingredients)}


def match_estimate(label: str, estimates: list[IngredientEstimate]) -> IngredientEstimate | None:
    key = label_key(label)
    for estimate in estimates:
        if label_key(estimate.label) == key:
            return estimate
    best: IngredientEstimate | None = None
    best_score = 0.55
    for estimate in estimates:
        score = SequenceMatcher(None, key, label_key(estimate.label)).ratio()
        if score > best_score:
            best, best_score = estimate, score
    return best


def assess_direct(state: GraphState, runtime: Runtime[GraphContext]) -> GraphState:
    run = runtime.context
    estimates = state.get("estimates", [])
    labeled = bool(run.ground_truth_labels)
    components: list[ComponentResult] = []
    provenance: list[ProvenanceRecord] = []
    for card in state["cards"]:
        estimate = match_estimate(card.evidence.label, estimates)
        flags = ["direct_vlm_estimate"]
        if labeled:
            flags.append("labeled_condition")
        flags.extend(card.flags)
        if estimate is None:
            flags.append("direct_estimate_missing")
            nutrients = Nutrients()
            confidence = 0.25
            mass = None
            per_100g = None
        else:
            nutrients = Nutrients(
                kcal=estimate.kcal,
                protein_g=estimate.protein_g,
                carb_g=estimate.carb_g,
                fat_g=estimate.fat_g,
                fibre_g=estimate.fibre_g,
            )
            mass = estimate.weight_g
            confidence = card.identity_score
            per_100g = (
                Nutrients(
                    kcal=estimate.kcal * 100.0 / estimate.weight_g,
                    protein_g=estimate.protein_g * 100.0 / estimate.weight_g,
                    carb_g=estimate.carb_g * 100.0 / estimate.weight_g,
                    fat_g=estimate.fat_g * 100.0 / estimate.weight_g,
                    fibre_g=(
                        estimate.fibre_g * 100.0 / estimate.weight_g
                        if estimate.fibre_g is not None
                        else None
                    ),
                )
                if estimate.weight_g > 0
                else None
            )
            for nutrient_name, value in nutrients.model_dump().items():
                if value is not None:
                    provenance.append(
                        ProvenanceRecord(
                            component_ord=card.ord,
                            nutrient=nutrient_name,
                            value=value,
                            source="VLM_DIRECT",
                            source_ref=f"{run.provider.name}:{run.provider.model}",
                            note=(
                                "Direct vision-model estimate following Wang et al. (2026); "
                                + (
                                    "ground-truth ingredient labels supplied."
                                    if labeled
                                    else "self-recognized ingredients."
                                )
                            ),
                        )
                    )
        components.append(
            ComponentResult(
                ord=card.ord,
                label=card.evidence.label,
                display_label=card.evidence.label.replace("_", " ").strip().capitalize(),
                bbox_norm=box_of(card.evidence),
                food=None,
                mass_g=mass,
                mass_range=None,
                portion=None,
                nutrients=nutrients,
                nutrition_per_100g=per_100g,
                confidence=round(confidence, 4),
                confidence_band=confidence_band(confidence),
                flags=list(dict.fromkeys(flags)),
                match_type="none",
            )
        )
    return {"direct_components": components, "direct_provenance": provenance}
