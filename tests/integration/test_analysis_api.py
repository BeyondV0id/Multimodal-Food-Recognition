from __future__ import annotations

import sqlite3
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.api import routes
from app.api.main import create_app
from app.config import Settings
from app.core.errors import PipelineError
from app.core.schemas import AnalysisResponse


def png(size: int = 512) -> bytes:
    image = Image.new("RGB", (size, size), "#959892")
    draw = ImageDraw.Draw(image)
    draw.ellipse((size * 0.08, size * 0.08, size * 0.92, size * 0.92), fill="#ddd6c5")
    draw.ellipse((size * 0.15, size * 0.29, size * 0.52, size * 0.78), fill="#f7edd9")
    draw.ellipse((size * 0.56, size * 0.17, size * 0.79, size * 0.45), fill="#aa7b47")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def upload(client: TestClient, data: bytes | None = None, *, fresh: bool = False):
    return client.post(
        "/v1/analyses",
        params={"fresh": int(fresh)},
        files={"image": ("example.png", png() if data is None else data, "image/png")},
    )


@pytest.fixture
def config(tmp_path: Path) -> Settings:
    return Settings(
        mock_mode=True,
        sqlite_path=tmp_path / "app.db",
        chroma_dir=tmp_path / "chroma",
        artifacts_dir=tmp_path / "artifacts",
    )


@pytest.fixture
def grounded_config(tmp_path: Path) -> Settings:
    return Settings(
        mock_mode=True,
        estimation_method="grounded",
        sqlite_path=tmp_path / "app.db",
        chroma_dir=tmp_path / "chroma",
        artifacts_dir=tmp_path / "artifacts",
    )


def test_meal_chat_keeps_focus_and_uses_report_values(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        analysis = upload(client)
        assert analysis.status_code == 201, analysis.text
        report = AnalysisResponse.model_validate(analysis.json())
        path = f"/v1/analyses/{report.analysis_id}/chat"

        ranking = client.post(path, json={"message": "Which food had the most calories?"})
        assert ranking.status_code == 200, ranking.text
        result = ranking.json()
        winner = max(
            (part for part in report.components if part.nutrients.kcal is not None),
            key=lambda part: part.nutrients.kcal or 0,
        )
        assert result["focus"] == {"component_ords": [winner.ord], "metric": "kcal"}
        assert winner.display_label in result["answer"]

        follow_up = client.post(
            path, json={"message": "And its protein?", "focus": result["focus"]}
        )
        assert follow_up.status_code == 200, follow_up.text
        result = follow_up.json()
        assert result["focus"] == {"component_ords": [winner.ord], "metric": "protein_g"}
        assert winner.nutrients.protein_g is not None
        expected = f"{winner.nutrients.protein_g:,.1f}".removesuffix(".0")
        assert f"{expected} g" in result["answer"]

        source = client.post(
            path, json={"message": "Where did that come from?", "focus": result["focus"]}
        )
        assert "Vision model" in source.json()["answer"]

        unknown = client.post(
            path, json={"message": "More about that", "focus": {"component_ords": [999]}}
        )
        assert unknown.json()["answer"] == "Which food in the report do you mean?"


def test_text_chat_without_upload(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        response = client.post(
            "/v1/chat",
            json={
                "message": "How do you estimate depth?",
                "history": [{"question": "Can I ask about the app?", "answer": "Yes."}],
            },
        )
        assert response.status_code == 200, response.text
        assert "food density" in response.json()["answer"]
        assert client.post("/v1/chat", json={"message": "   "}).status_code == 422


def test_mock_replay_correction_and_delete(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        assert client.get("/healthz").status_code == 200
        meta = client.get("/v1/meta").json()
        assert meta["mock_mode"] is True
        assert meta["estimation_method"] == "direct_vlm"
        assert meta["features"]["progressive_multi_view"] is True
        assert meta["n_foods"] > 0
        assert meta["n_dishes"] > 0

        created = upload(client)
        assert created.status_code == 201, created.text
        report = AnalysisResponse.model_validate(created.json())
        assert report.components and report.provenance
        # Paper method: nutrients are direct VLM estimates, not KB-matched foods.
        assert all(c.food is None and c.nutrients.kcal is not None for c in report.components)
        assert {p.source for p in report.provenance} == {"VLM_DIRECT"}
        assert report.status.value == "complete"
        assert report.questions == []
        path = f"/v1/analyses/{report.analysis_id}"
        assert client.get(path).json() == created.json()
        assert upload(client).json() == created.json()
        rerun = upload(client, fresh=True).json()
        assert rerun["analysis_id"] != report.analysis_id
        assert rerun["components"] == created.json()["components"]

        raw = client.get("/v1/foods/search", params={"q": "rice", "state": "raw"}).json()
        cooked = client.get("/v1/foods/search", params={"q": "rice", "state": "cooked"}).json()
        any_state = client.get("/v1/foods/search", params={"q": "rice", "state": "any"}).json()
        assert raw["results"] and cooked["results"] and any_state["results"]
        assert {r["physical_state"] for r in raw["results"]} == {"raw"}
        assert {r["physical_state"] for r in cooked["results"]} == {"cooked"}
        assert {"raw", "cooked"} <= {r["physical_state"] for r in any_state["results"]}
        chosen = cooked["results"][0]

        original = report.components[0]
        response = client.patch(
            f"{path}/components/{original.ord}", json={"mass_g": 100, "food_id": chosen["food_id"]}
        )
        assert response.status_code == 200, response.text
        corrected = AnalysisResponse.model_validate(response.json())
        component = next(c for c in corrected.components if c.ord == original.ord)
        assert component.mass_g == 100
        assert component.confidence == 1.0
        # Direct estimates scale proportionally with a user-corrected mass.
        assert component.nutrients.kcal == pytest.approx(
            original.nutrients.kcal * 100.0 / original.mass_g  # type: ignore[operator]
        )
        assert corrected.created_at == report.created_at

        added = client.post(f"{path}/components", json={"food_id": chosen["food_id"], "mass_g": 30})
        assert added.status_code == 200, added.text
        assert len(added.json()["components"]) == len(report.components) + 1
        with sqlite3.connect(config.sqlite_path) as db:
            row = db.execute(
                "SELECT provider, model, prompt_version, kb_version, compute_version FROM analysis WHERE id=?",
                (report.analysis_id,),
            ).fetchone()
            assert row and row[0] == "mock" and all(row)
            assert db.execute(
                "SELECT count(*) FROM feedback WHERE analysis_id=?", (report.analysis_id,)
            ).fetchone() == (3,)
            assert (
                db.execute(
                    "SELECT count(*) FROM llm_call WHERE analysis_id=?", (report.analysis_id,)
                ).fetchone()[0]
                >= 1
            )

        assert client.delete(path).status_code == 204
        assert not (config.artifacts_dir / report.analysis_id).exists()
        missing = client.get(path)
        assert missing.status_code == 404
        assert missing.headers["content-type"] == "application/problem+json"
        with sqlite3.connect(config.sqlite_path) as db:
            assert db.execute(
                "SELECT count(*) FROM feedback WHERE analysis_id=?", (report.analysis_id,)
            ).fetchone() == (0,)


def test_direct_report_has_no_clarification_questions(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        created = upload(client)
        assert created.status_code == 201, created.text
        data = created.json()
        assert data["status"] == "complete"
        assert data["questions"] == []
        path = f"/v1/analyses/{data['analysis_id']}/clarify"
        skipped = client.post(path, json={"skip_remaining": True})
        assert skipped.status_code == 409
        assert skipped.headers["content-type"] == "application/problem+json"


def test_multi_view_upload_runs_progressive_recognition(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        created = client.post(
            "/v1/analyses",
            params={"fresh": 1},
            files=[
                ("images", ("view_a.png", png(), "image/png")),
                ("images", ("view_b.png", png(640), "image/png")),
            ],
        )
        assert created.status_code == 201, created.text
        report = AnalysisResponse.model_validate(created.json())
        assert report.components
        assert all(c.nutrients.kcal is not None for c in report.components)
        with sqlite3.connect(config.sqlite_path) as db:
            # Two progressive perception prefixes + one direct estimation call.
            calls = db.execute(
                "SELECT count(*) FROM llm_call WHERE analysis_id=?", (report.analysis_id,)
            ).fetchone()[0]
            assert calls >= 3


def test_grounded_unknown_question_and_skip(grounded_config: Settings) -> None:
    with TestClient(create_app(grounded_config)) as client:
        created = upload(client)
        assert created.status_code == 201, created.text
        data = created.json()
        assert data["status"] == "needs_clarification"
        assert 1 <= len(data["questions"]) <= 2
        path = f"/v1/analyses/{data['analysis_id']}/clarify"
        invalid = client.post(path, json={"answers": [{"question_id": "expired", "value": "rice"}]})
        assert invalid.status_code == 422
        assert invalid.headers["content-type"] == "application/problem+json"
        finished = client.post(path, json={"skip_remaining": True})
        assert finished.status_code == 200, finished.text
        assert finished.json()["status"] == "complete"
        assert finished.json()["questions"] == []
        assert client.post(path, json={"skip_remaining": True}).status_code == 409


def test_validation_and_provider_failure(config: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(create_app(config)) as client:
        invalid = upload(client, b"not an image")
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "IMAGE_UNREADABLE"
        small = upload(client, png(64))
        assert small.status_code == 422
        assert small.json()["code"] == "IMAGE_TOO_SMALL"
        unsupported = client.post(
            "/v1/analyses", files={"image": ("test.gif", b"gif", "image/gif")}
        )
        assert unsupported.status_code == 415

    def unavailable_provider(*_args, **_kwargs):
        raise PipelineError("PROVIDER_EXHAUSTED", 503, "Free vision quota reached.", retryable=True)

    monkeypatch.setattr(routes, "analyze", unavailable_provider)
    unavailable = replace(config, mock_mode=False, opencode_api_key="test-key")
    with TestClient(create_app(unavailable)) as client:
        assert client.get("/healthz").status_code == 200
        result = upload(client)
        assert result.status_code == 503, result.text
        assert result.headers["content-type"] == "application/problem+json"
        assert result.json()["retryable"] is True


def test_free_text_clarification_resolves_cross_state_food_and_preserves_rice_state(
    grounded_config: Settings,
) -> None:
    with TestClient(create_app(grounded_config)) as client:
        created = upload(client)
        assert created.status_code == 201, created.text
        report = AnalysisResponse.model_validate(created.json())
        free_text_q = next(
            (q for q in report.questions if q.kind == "free_text" and q.allow_free_text), None
        )
        assert free_text_q is not None
        assert free_text_q.component_ord is not None

        answered = client.post(
            f"/v1/analyses/{report.analysis_id}/clarify",
            json={"answers": [{"question_id": free_text_q.id, "value": "curd"}]},
        )
        assert answered.status_code == 200, answered.text
        updated = AnalysisResponse.model_validate(answered.json())
        resolved_comp = next(c for c in updated.components if c.ord == free_text_q.component_ord)
        assert resolved_comp.food is not None
        assert resolved_comp.food.name == "Yogurt, plain, whole milk"
        assert updated.meal.n_matched > report.meal.n_matched
        assert updated.meal.totals.kcal is not None
        assert report.meal.totals.kcal is not None
        assert updated.meal.totals.kcal > report.meal.totals.kcal

        # Answering "rice" on an unidentified gravy slot must resolve to cooked rice, never raw rice.
        second = upload(client, fresh=True).json()
        q2 = next(q for q in second["questions"] if q["kind"] == "free_text")
        rice_ans = client.post(
            f"/v1/analyses/{second['analysis_id']}/clarify",
            json={"answers": [{"question_id": q2["id"], "value": "rice"}]},
        )
        assert rice_ans.status_code == 200, rice_ans.text
        rice_comp = next(
            c for c in rice_ans.json()["components"] if c["ord"] == q2["component_ord"]
        )
        assert rice_comp["food"]["physical_state"] == "cooked"
        assert rice_comp["food"]["source_ref"] == "169757"
