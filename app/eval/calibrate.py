"""Fit and persist piecewise-linear isotonic confidence calibration."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from sklearn.isotonic import IsotonicRegression

from app.config import Settings
from app.core.confidence import calibrate
from app.db.connection import connect
from app.db.schema import init_db
from app.eval.metrics import brier_score, expected_calibration_error


def fit_isotonic_points(samples: Sequence[tuple[float, bool | int]]) -> list[tuple[float, float]]:
    """Fit an isotonic regression curve and return sorted (x, y) breakpoints."""
    if len(samples) < 2:
        raise ValueError("At least 2 calibration samples are required.")
    xs = [min(1.0, max(0.0, float(x))) for x, _ in samples]
    ys = [1.0 if y else 0.0 for _, y in samples]
    if len(set(xs)) < 2:
        raise ValueError(
            "Calibration samples must include at least two distinct raw confidence scores."
        )

    model = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
    model.fit(xs, ys)
    # Deduplicate points while preserving strict increase in x and non-decreasing y.
    deduped: dict[float, float] = {}
    for x, y in sorted(
        zip(model.X_thresholds_.tolist(), model.y_thresholds_.tolist(), strict=True)
    ):
        deduped[round(float(x), 6)] = min(1.0, max(0.0, float(y)))
    points = sorted(deduped.items())
    if len(points) < 2:
        mean_y = sum(ys) / len(ys)
        return [(0.0, mean_y), (1.0, mean_y)]
    return [(float(x), float(y)) for x, y in points]


def save_calibration_model(
    conn: sqlite3.Connection,
    points: Sequence[tuple[float, float]],
    *,
    n_samples: int,
    ece: float | None,
    name: str = "isotonic_v1",
) -> int:
    """Persist an active isotonic calibration curve in SQLite."""
    pts = [[float(x), float(y)] for x, y in points]
    if (
        len(pts) < 2
        or not all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in pts)
        or not all(x0 < x1 and y0 <= y1 for (x0, y0), (x1, y1) in zip(pts, pts[1:]))
    ):
        raise ValueError(
            "Calibration points must have strictly increasing x and monotone y in [0, 1]."
        )

    now = datetime.now(UTC).isoformat()
    with conn:
        conn.execute(
            "UPDATE calibration_model SET is_active=0 WHERE kind='isotonic' AND is_active=1"
        )
        cursor = conn.execute(
            """INSERT INTO calibration_model (name, kind, params_json, n_samples, ece, trained_at, is_active)
               VALUES (?, 'isotonic', ?, ?, ?, ?, 1)""",
            (name, json.dumps({"points": pts}), n_samples, ece, now),
        )
        return int(cursor.lastrowid or 0)


def fit_and_save_calibration(
    conn: sqlite3.Connection,
    samples: Sequence[tuple[float, bool | int]],
    *,
    name: str = "isotonic_v1",
) -> dict[str, object]:
    """Fit isotonic calibration, evaluate ECE/Brier before and after, and save as active."""
    points = fit_isotonic_points(samples)
    raw_pairs = [(float(x), bool(y)) for x, y in samples]
    calibrated_pairs = [(calibrate(x, points), bool(y)) for x, y in samples]
    ece_before = expected_calibration_error(raw_pairs)
    ece_after = expected_calibration_error(calibrated_pairs)
    model_id = save_calibration_model(
        conn, points, n_samples=len(samples), ece=ece_after, name=name
    )
    return {
        "model_id": model_id,
        "name": name,
        "n_samples": len(samples),
        "n_points": len(points),
        "ece_before": ece_before,
        "ece_after": ece_after,
        "brier_before": brier_score(raw_pairs),
        "brier_after": brier_score(calibrated_pairs),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples",
        type=Path,
        required=True,
        help="JSON file of [raw_confidence, correct] pairs or {'raw': ..., 'correct': ...} objects.",
    )
    parser.add_argument("--name", default="isotonic_v1")
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()

    payload = json.loads(args.samples.read_text(encoding="utf-8"))
    samples: list[tuple[float, bool]] = []
    for entry in payload:
        if isinstance(entry, dict):
            samples.append((float(entry["raw"]), bool(entry["correct"])))
        else:
            samples.append((float(entry[0]), bool(entry[1])))

    db_path = args.db or Settings.from_env().sqlite_path
    with closing(connect(db_path)) as conn:
        init_db(conn)
        summary = fit_and_save_calibration(conn, samples, name=args.name)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
