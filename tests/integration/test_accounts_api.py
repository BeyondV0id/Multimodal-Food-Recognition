from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.api.main import create_app
from app.config import Settings


def png() -> bytes:
    image = Image.new("RGB", (512, 512), "#959892")
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, 470, 470), fill="#ddd6c5")
    draw.ellipse((75, 150, 265, 400), fill="#f7edd9")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def config(tmp_path: Path) -> Settings:
    return Settings(
        mock_mode=True,
        sqlite_path=tmp_path / "app.db",
        chroma_dir=tmp_path / "chroma",
        artifacts_dir=tmp_path / "artifacts",
        user_db_url=f"sqlite:///{(tmp_path / 'users.db').as_posix()}",
        jwt_secret="test-secret-for-accounts-api-only",
    )


def register(client: TestClient, email: str = "harsha@example.com") -> dict:
    response = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "CorrectHorse9", "display_name": "Harsha"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def upload(client: TestClient):
    return client.post(
        "/v1/analyses",
        files={"image": ("meal.png", png(), "image/png")},
    )


def test_register_login_session_and_password_rotation(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        payload = register(client)
        assert payload["authenticated"] is True
        assert payload["user"]["email"] == "harsha@example.com"
        assert payload["profile"]["targets"]["kcal"] > 1000

        assert client.get("/v1/auth/session").json()["authenticated"] is True
        assert client.get("/v1/account/profile").status_code == 200

        duplicate = client.post(
            "/v1/auth/register",
            json={"email": "harsha@example.com", "password": "CorrectHorse9", "display_name": "X"},
        )
        assert duplicate.status_code == 409

        weak = client.post(
            "/v1/auth/register",
            json={"email": "other@example.com", "password": "short", "display_name": "X"},
        )
        assert weak.status_code == 422

        changed = client.post(
            "/v1/auth/password",
            json={"current_password": "CorrectHorse9", "new_password": "NewCorrectHorse10"},
        )
        assert changed.status_code == 200
        assert client.post("/v1/auth/logout").status_code == 204
        assert client.get("/v1/auth/session").json()["authenticated"] is False
        old = client.post(
            "/v1/auth/login",
            json={"email": "harsha@example.com", "password": "CorrectHorse9"},
        )
        assert old.status_code == 401
        new = client.post(
            "/v1/auth/login",
            json={"email": "harsha@example.com", "password": "NewCorrectHorse10"},
        )
        assert new.status_code == 200


def test_analysis_is_owned_and_feeds_daily_score(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        register(client)
        created = upload(client)
        assert created.status_code == 201, created.text
        analysis_id = created.json()["analysis_id"]

        daily = client.get("/v1/scores/daily")
        assert daily.status_code == 200, daily.text
        body = daily.json()
        assert body["has_meals"] is True
        assert body["totals"]["kcal"] is not None
        assert body["targets"]["kcal"] > 0
        assert body["score"] > 0
        assert len(body["meals"]) == 1

        weekly = client.get("/v1/scores/weekly")
        assert weekly.status_code == 200
        assert weekly.json()["logged_days"] == 1

        meals = client.get("/v1/account/meals").json()
        assert meals[0]["analysis_id"] == analysis_id

        # A second account shares the same server but not the report.
        client.post("/v1/auth/logout")
        register(client, "abhigna@example.com")
        assert client.get(f"/v1/analyses/{analysis_id}").status_code == 404
        chat = client.post(
            f"/v1/analyses/{analysis_id}/chat", json={"message": "How many calories?"}
        )
        assert chat.status_code == 404
        assert client.get("/v1/scores/daily").json()["has_meals"] is False

        # The same photo is analysed separately instead of reusing another user's cache.
        second = upload(client)
        assert second.status_code == 201
        assert second.json()["analysis_id"] != analysis_id


def test_profile_update_changes_targets_and_plan(config: Settings) -> None:
    with TestClient(create_app(config)) as client:
        register(client)
        update = client.put(
            "/v1/account/profile",
            json={
                "sex": "female",
                "birth_year": 1998,
                "height_cm": 165,
                "weight_kg": 60,
                "activity_level": "light",
                "goal": "lose",
                "diet_pattern": "vegan",
                "allergies": ["nuts"],
                "dislikes": ["mushroom"],
                "timezone": "Asia/Kolkata",
            },
        )
        assert update.status_code == 200, update.text
        profile = update.json()
        assert profile["age"] == 28
        assert profile["targets"]["kcal"] > 0
        assert profile["diet_pattern"] == "vegan"

        invalid = client.put(
            "/v1/account/profile",
            json={"sex": "female", "birth_year": 2026, "height_cm": 165, "weight_kg": 60},
        )
        assert invalid.status_code == 422

        plan = client.post("/v1/recommendations")
        assert plan.status_code == 201, plan.text
        body = plan.json()
        assert body["plan"]["meals"]
        assert body["plan"]["status"] in {"generated", "needs_review", "fallback"}
        for meal in body["plan"]["meals"]:
            assert meal["items"]
            for item in meal["items"]:
                assert item["nutrients"]["kcal"] is not None

        latest = client.get("/v1/recommendations/latest")
        assert latest.status_code == 200
        assert latest.json()["id"] == body["id"]
