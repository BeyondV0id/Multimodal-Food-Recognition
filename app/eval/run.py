"""Evaluate a deployed analysis API against annotated, weighed meals."""

from __future__ import annotations

import argparse
import json
import mimetypes
from pathlib import Path

import httpx

from app.core.schemas import AnalysisResponse
from app.eval.metrics import (
    GroundTruthComponent,
    GroundTruthMeal,
    assign_components,
    compute_eval_metrics,
)

__all__ = [
    "GroundTruthComponent",
    "GroundTruthMeal",
    "_assign",
    "_metrics",
    "main",
]

_assign = assign_components
_metrics = compute_eval_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", choices=["full"], default="full")
    parser.add_argument("--endpoint", required=True, help="Base URL of the analysis API.")
    parser.add_argument("--labels", type=Path, default=Path("data/gold_v1/labels.json"))
    parser.add_argument("--split", choices=["train", "dev", "test"], default="test")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if not args.labels.is_file():
        parser.error(f"Weighed ground-truth labels are required at {args.labels}.")
    labels = [
        GroundTruthMeal.model_validate(entry)
        for entry in json.loads(args.labels.read_text(encoding="utf-8"))
    ]
    meals = [meal for meal in labels if meal.split == args.split]
    if not meals:
        parser.error(f"No annotated meals belong to the {args.split} split.")
    images = (args.labels.parent / "images").resolve()
    report_pairs: list[tuple[AnalysisResponse, GroundTruthMeal]] = []
    failed: list[dict[str, str | int]] = []
    with httpx.Client(base_url=args.endpoint, timeout=180) as client:
        meta_response = client.get("/v1/meta")
        meta_response.raise_for_status()
        meta = meta_response.json()
        if meta["mock_mode"]:
            parser.error("Point the evaluator at the deployed live-analysis API.")
        for meal in meals:
            names = meal.images or [meal.image]
            files = []
            for name in names:
                path = (images / name).resolve()
                if not path.is_relative_to(images) or not path.is_file():
                    parser.error(f"Missing image beneath the dataset images directory: {name}")
                files.append(
                    ("images", (path.name, path.read_bytes(), mimetypes.guess_type(path)[0]))
                )
            response = client.post(
                "/v1/analyses",
                params={"fresh": True},
                files=files,
            )
            if response.status_code == 201:
                report_pairs.append((AnalysisResponse.model_validate_json(response.content), meal))
            else:
                failed.append({"image": meal.image, "http_status": response.status_code})
    output = json.dumps(
        {
            "split": args.split,
            "model": meta["model"],
            "kb_version": meta["kb_version"],
            "prompt_version": meta["prompt_version"],
            "metrics": _metrics(report_pairs),
            "failed_requests": failed,
        },
        indent=2,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
