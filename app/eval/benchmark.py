"""Comparative VLM benchmark following Wang et al. (2026).

Conditions per model: ingredient recognition at each progressive view
prefix (A, A+B, ...), direct nutrient estimation unlabeled (self-recognized
labels) and labeled (ground-truth labels), plus an optional grounded
pipeline condition served over HTTP. Datasets are normalized labels.json
files (gold_v1 Indian weighed meals and the Nutrition5K subset converted to
the same schema; see docs/13-paper-method-wang2026.md). A fresh provider
client is built per sample, temperature pinned to the paper's 0.2.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import Any

from app.config import Settings
from app.core.constants import (
    MAX_ESTIMATE_TOKENS,
    MAX_PERCEPTION_TOKENS,
    PERCEPTION_TEMPERATURE,
)
from app.core.perception import Decomposition, NutrientEstimates, clean_components
from app.eval.metrics import GroundTruthMeal
from app.eval.paper import (
    aggregate_nutrient_errors,
    progressive_deltas,
    recognition_scores,
)
from app.prompts.registry import render_prompt
from app.providers import build_provider
from app.providers.base import VisionProvider

MODEL_ROSTER: dict[str, tuple[str, str]] = {
    "mock": ("mock", "mock-thali-v1"),
    "hy4-flash-free": ("opencode", "hy4-flash-free"),
    "gemini-2.5-flash": ("gemini", "gemini-2.5-flash"),
    "gpt-4.1-mini": ("openai", "gpt-4.1-mini"),
    "llama-4-scout": ("groq", "meta-llama/llama-4-scout-17b-16e-instruct"),
}


def load_labels(path: Path) -> list[GroundTruthMeal]:
    return [GroundTruthMeal.model_validate(row) for row in json.loads(path.read_text())]


def _views(meal: GroundTruthMeal, images_dir: Path) -> list[bytes]:
    names = meal.images or [meal.image]
    data: list[bytes] = []
    for name in names:
        path = (images_dir / name).resolve()
        if not path.is_relative_to(images_dir.resolve()) or not path.is_file():
            raise FileNotFoundError(f"Missing benchmark image: {name}")
        data.append(path.read_bytes())
    return data


def _truth_labels(meal: GroundTruthMeal) -> list[str]:
    return [c.canonical_food or c.label for c in meal.components]


def _truth_totals(meal: GroundTruthMeal) -> dict[str, float | None]:
    return {
        "kcal": meal.kcal,
        "weight_g": sum(c.mass_g for c in meal.components),
        "fat_g": meal.fat_g,
        "carb_g": meal.carb_g,
        "protein_g": meal.protein_g,
    }


def _fresh(roster_name: str, settings: Settings) -> VisionProvider:
    provider_name, model = MODEL_ROSTER[roster_name]
    return build_provider(
        provider_name,
        model=model,
        api_key=settings.api_key_for(provider_name),
        fallback_model=settings.vlm_fallback_model if provider_name == "opencode" else None,
        timeout=settings.opencode_timeout_s,
    )


def _recognize(provider: VisionProvider, views: list[bytes], prefix: int) -> list[str]:
    system, user = render_prompt("perception", context="")
    response = provider.structured(
        images=views[:prefix],
        system=system,
        user=user,
        schema=Decomposition,
        agent="perception",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_PERCEPTION_TOKENS,
    )
    foods, _ = clean_components(response)
    return [food.label for food in foods]


def _estimate(
    provider: VisionProvider, views: list[bytes], labels: list[str], labeled: bool
) -> dict[str, float | None]:
    system, user = render_prompt(
        "estimate",
        ingredients=[{"label": label} for label in labels],
        labeled=labeled,
        context="",
    )
    response = provider.structured(
        images=views,
        system=system,
        user=user,
        schema=NutrientEstimates,
        agent="estimate",
        temperature=PERCEPTION_TEMPERATURE,
        max_output_tokens=MAX_ESTIMATE_TOKENS,
    )
    totals: dict[str, float | None] = {
        "kcal": 0.0,
        "weight_g": 0.0,
        "fat_g": 0.0,
        "carb_g": 0.0,
        "protein_g": 0.0,
    }
    for item in response.ingredients:
        totals["kcal"] = (totals["kcal"] or 0.0) + item.kcal
        totals["weight_g"] = (totals["weight_g"] or 0.0) + item.weight_g
        totals["fat_g"] = (totals["fat_g"] or 0.0) + item.fat_g
        totals["carb_g"] = (totals["carb_g"] or 0.0) + item.carb_g
        totals["protein_g"] = (totals["protein_g"] or 0.0) + item.protein_g
    return totals


def _call_stats(provider: VisionProvider) -> dict[str, float]:
    return {
        "latency_s": sum(call.latency_ms for call in provider.calls) / 1000.0,
        "prompt_tokens": float(sum(call.input_tokens for call in provider.calls)),
        "completion_tokens": float(sum(call.output_tokens for call in provider.calls)),
        "calls": float(len(provider.calls)),
    }


def run_benchmark(
    *,
    meals: list[GroundTruthMeal],
    images_dir: Path,
    models: list[str],
    conditions: set[str],
    settings: Settings,
    endpoint: str | None = None,
) -> dict[str, Any]:
    results: dict[str, Any] = {"models": {}, "failures": []}
    for roster_name in models:
        provider_name, model = MODEL_ROSTER[roster_name]
        if provider_name != "mock" and not settings.api_key_for(provider_name):
            results["failures"].append(
                {"model": roster_name, "error": f"no API key for provider {provider_name}; skipped"}
            )
            continue
        entry: dict[str, Any] = {"provider": provider_name, "model": model}
        if "recognition" in conditions:
            max_views = max((len(m.images or [m.image]) for m in meals), default=1)
            by_prefix: dict[int, list[tuple[float, float, float]]] = {
                k: [] for k in range(1, max_views + 1)
            }
            latencies: list[float] = []
            for meal in meals:
                try:
                    views = _views(meal, images_dir)
                    for prefix in by_prefix:
                        if prefix > len(views):
                            continue
                        provider = _fresh(roster_name, settings)
                        predicted = _recognize(provider, views, prefix)
                        by_prefix[prefix].append(recognition_scores(predicted, _truth_labels(meal)))
                        latencies.extend(c.latency_ms / 1000.0 for c in provider.calls)
                except Exception as exc:  # noqa: BLE001 - record and continue the roster
                    results["failures"].append(
                        {"model": roster_name, "image": meal.image, "error": str(exc)}
                    )
            rounds = []
            entry["recognition_by_prefix"] = {}
            for prefix, scores in sorted(by_prefix.items()):
                if not scores:
                    continue
                averaged = tuple(mean(s[i] for s in scores) for i in range(3))
                rounds.append(averaged)  # type: ignore[arg-type]
                entry["recognition_by_prefix"][f"A+{prefix - 1}views"] = {
                    "precision": averaged[0],
                    "recall": averaged[1],
                    "f1": averaged[2],
                    "n": len(scores),
                }
            entry["progressive_deltas"] = progressive_deltas(rounds)  # type: ignore[arg-type]
            entry["mean_latency_s"] = mean(latencies) if latencies else None
        for condition, labeled in (("nutrient-unlabeled", False), ("nutrient-labeled", True)):
            if condition not in conditions:
                continue
            pairs: list[tuple[dict[str, float | None], dict[str, float | None]]] = []
            for meal in meals:
                try:
                    views = _views(meal, images_dir)
                    if labeled:
                        labels = _truth_labels(meal)
                    else:
                        labels = _recognize(_fresh(roster_name, settings), views, len(views))
                    estimate = _estimate(_fresh(roster_name, settings), views, labels, labeled)
                    pairs.append((estimate, _truth_totals(meal)))
                except Exception as exc:  # noqa: BLE001
                    results["failures"].append(
                        {"model": roster_name, "image": meal.image, "error": str(exc)}
                    )
            entry[condition] = aggregate_nutrient_errors(pairs)
        if "grounded" in conditions:
            entry["grounded"] = _grounded_condition(
                meals, images_dir, endpoint, results, roster_name
            )
        results["models"][roster_name] = entry
    return results


def _grounded_condition(
    meals: list[GroundTruthMeal],
    images_dir: Path,
    endpoint: str | None,
    results: dict[str, Any],
    roster_name: str,
) -> dict[str, Any] | None:
    if not endpoint:
        results["failures"].append(
            {"model": roster_name, "error": "grounded condition requires --endpoint"}
        )
        return None
    import httpx

    from app.core.schemas import AnalysisResponse

    pairs: list[tuple[dict[str, float | None], dict[str, float | None]]] = []
    with httpx.Client(base_url=endpoint, timeout=180) as client:
        for meal in meals:
            names = meal.images or [meal.image]
            files = []
            for name in names:
                path = (images_dir / name).resolve()
                if not path.is_relative_to(images_dir.resolve()) or not path.is_file():
                    continue
                files.append(("images", (path.name, path.read_bytes(), "application/octet-stream")))
            if not files:
                continue
            response = client.post("/v1/analyses", params={"fresh": True}, files=files)
            if response.status_code != 201:
                results["failures"].append(
                    {"model": roster_name, "image": meal.image, "error": response.text[:200]}
                )
                continue
            report = AnalysisResponse.model_validate_json(response.content)
            totals = report.meal.totals
            pairs.append(
                (
                    {
                        "kcal": report.meal.kcal_p50,
                        "weight_g": sum(c.mass_g or 0.0 for c in report.components),
                        "fat_g": totals.fat_g,
                        "carb_g": totals.carb_g,
                        "protein_g": totals.protein_g,
                    },
                    _truth_totals(meal),
                )
            )
    return aggregate_nutrient_errors(pairs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-name", default="gold_v1")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--images-dir", type=Path, required=True)
    parser.add_argument(
        "--models", default="mock,hy4-flash-free,gemini-2.5-flash,gpt-4.1-mini,llama-4-scout"
    )
    parser.add_argument(
        "--conditions",
        default="recognition,nutrient-unlabeled,nutrient-labeled",
        help="Comma list: recognition,nutrient-unlabeled,nutrient-labeled,grounded",
    )
    parser.add_argument("--endpoint", default=None, help="Required for the grounded condition.")
    parser.add_argument("--split", choices=["train", "dev", "test"], default="test")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    settings = Settings.from_env()
    meals = [m for m in load_labels(args.labels) if m.split == args.split]
    if args.limit:
        meals = meals[: args.limit]
    if not meals:
        parser.error(f"No meals in split {args.split} at {args.labels}")
    output = run_benchmark(
        meals=meals,
        images_dir=args.images_dir.resolve(),
        models=[m.strip() for m in args.models.split(",") if m.strip()],
        conditions={c.strip() for c in args.conditions.split(",") if c.strip()},
        settings=settings,
        endpoint=args.endpoint,
    )
    output["dataset"] = args.dataset_name
    output["n_meals"] = len(meals)
    output["estimation_method"] = settings.estimation_method
    text = json.dumps(output, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n")
        print(f"Wrote benchmark results to {args.output}")
    else:
        print(text)


if __name__ == "__main__":
    main()
