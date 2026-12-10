from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime

import pytest

from app.core.schemas import (
    AnalysisResponse,
    AnalysisStatus,
    ComponentResult,
    ImageInfo,
    MassRange,
    MealSummary,
    Nutrients,
    Tier,
)
from app.db.connection import connect
from app.db.schema import init_db
from app.eval.calibrate import fit_and_save_calibration
from app.eval.metrics import (
    GroundTruthComponent,
    GroundTruthMeal,
    auroc,
    compute_eval_metrics,
    spearman_rho,
)
from app.rag.retriever import KnowledgeBase


def _report(mass_g: float, kcal: float, confidence: float) -> AnalysisResponse:
    return AnalysisResponse(
        analysis_id="a" * 32,
        status=AnalysisStatus.complete,
        created_at=datetime.now(UTC),
        tier=Tier.T1,
        image=ImageInfo(width=512, height=512, quality=0.85),
        meal=MealSummary(
            n_components=1,
            n_matched=1,
            matched_mass_pct=1.0,
            kcal_p10=kcal * 0.8,
            kcal_p50=kcal,
            kcal_p90=kcal * 1.2,
            totals=Nutrients(kcal=kcal, protein_g=10.0, carb_g=30.0, fat_g=5.0),
            confidence=confidence,
        ),
        components=[
            ComponentResult(
                ord=0,
                label="steamed_rice",
                display_label="White rice, cooked",
                bbox_norm=(0.1, 0.1, 0.6, 0.6),
                mass_g=mass_g,
                mass_range=MassRange(low=mass_g * 0.75, high=mass_g * 1.25),
                nutrients=Nutrients(kcal=kcal, protein_g=10.0, carb_g=30.0, fat_g=5.0),
                confidence=confidence,
                confidence_band="high" if confidence >= 0.8 else "medium",
            )
        ],
        disclaimer="For informational purposes only.",
        kb_version="2026.11.1",
        model="mock-thali-v1",
    )


def test_eval_metrics_computes_f1_mae_coverage_and_calibration() -> None:
    reports = [
        (
            _report(150.0, 200.0, 0.90),
            GroundTruthMeal(
                image="meal1.jpg",
                split="test",
                components=[GroundTruthComponent(label="steamed_rice", mass_g=140.0)],
                kcal=190.0,
                protein_g=9.0,
                carb_g=28.0,
                fat_g=5.0,
            ),
        ),
        (
            _report(100.0, 150.0, 0.40),
            GroundTruthMeal(
                image="meal2.jpg",
                split="test",
                components=[GroundTruthComponent(label="steamed_rice", mass_g=220.0)],
                kcal=300.0,
                protein_g=14.0,
                carb_g=45.0,
                fat_g=8.0,
            ),
        ),
    ]
    metrics = compute_eval_metrics(reports)
    assert metrics["evaluated_images"] == 2
    assert metrics["identity_f1"] == 1.0
    assert metrics["matched_component_mass_mae_g"] == pytest.approx((10.0 + 120.0) / 2)
    assert metrics["mass_within_30_pct"] == pytest.approx(0.5)
    assert metrics["interval_coverage_80_pct"] == pytest.approx(0.5)
    assert metrics["meal_energy_mae_kcal"] == pytest.approx((10.0 + 150.0) / 2)
    assert metrics["selective_accuracy_high"] == 1.0
    assert metrics["auroc"] == 1.0
    assert spearman_rho([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]) == pytest.approx(1.0)
    assert auroc([(0.9, True), (0.8, True)]) is None


def test_isotonic_calibration_round_trip_in_sqlite() -> None:
    samples = [
        (0.15, False),
        (0.25, False),
        (0.35, False),
        (0.45, True),
        (0.55, False),
        (0.65, True),
        (0.75, True),
        (0.85, True),
        (0.95, True),
    ]
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        summary = fit_and_save_calibration(conn, samples, name="unit_isotonic")
        assert summary["n_samples"] == len(samples)
        assert float(summary["ece_after"]) <= float(summary["ece_before"]) + 1e-9  # type: ignore[arg-type]

        pts = KnowledgeBase(conn).calibration_points()
        assert len(pts) >= 2
        assert all(x0 < x1 and y0 <= y1 for (x0, y0), (x1, y1) in zip(pts, pts[1:]))
