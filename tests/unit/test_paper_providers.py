from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.constants import GEMINI_INFERENCE_URL, PROVIDER_DEFAULT_MODELS
from app.core.errors import PipelineError
from app.core.perception import Decomposition
from app.providers import build_provider, get_provider

_VALID = json.dumps(
    {
        "components": [
            {
                "label": "steamed_rice",
                "local_name": None,
                "bbox_norm": [0.1, 0.1, 0.6, 0.6],
                "relative_size": "medium",
                "physical_state": "cooked",
                "is_container": False,
                "role": "food",
                "occlusion": 0.0,
                "is_composite": False,
                "ingredients": [],
                "notes": None,
            }
        ],
        "scene_complexity": "simple",
        "image_usability": 0.9,
        "reason": None,
    }
)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.status_code = 200
        self._payload = payload
        self.request = httpx.Request("POST", GEMINI_INFERENCE_URL)

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


def test_settings_resolve_provider_default_models_and_keys() -> None:
    gemini = Settings(mock_mode=False, vlm_provider="gemini", gemini_api_key="g-key")
    assert gemini.model == PROVIDER_DEFAULT_MODELS["gemini"]
    assert gemini.provider_api_key == "g-key"
    assert gemini.estimation_method == "direct_vlm"
    openai = Settings(mock_mode=False, vlm_provider="openai", openai_api_key="o-key")
    assert openai.model == PROVIDER_DEFAULT_MODELS["openai"]
    # The historical OpenCode default model is preserved.
    opencode = Settings(mock_mode=False, opencode_api_key="c-key")
    assert opencode.model == PROVIDER_DEFAULT_MODELS["opencode"]


def test_get_provider_selects_configured_live_provider() -> None:
    cfg = Settings(mock_mode=False, vlm_provider="groq", groq_api_key="gr-key")
    provider = get_provider(cfg)
    assert provider.name == "groq"
    assert provider.model == PROVIDER_DEFAULT_MODELS["groq"]


def test_gemini_provider_posts_to_openai_compatible_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_post(
        url: str, *, headers: dict[str, str], json: dict[str, Any], **_kw: Any
    ) -> _FakeResponse:
        seen["url"] = url
        seen["auth"] = headers["Authorization"]
        seen["model"] = json["model"]
        return _FakeResponse(
            {
                "choices": [{"message": {"content": _VALID}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = build_provider("gemini", api_key="g-key")
    parsed = provider.structured(
        images=[b"jpeg-bytes"],
        system="sys",
        user="usr",
        schema=Decomposition,
        agent="perception",
        temperature=0.2,
        max_output_tokens=4096,
    )
    assert isinstance(parsed, Decomposition)
    assert seen["url"] == GEMINI_INFERENCE_URL
    assert seen["auth"] == "Bearer g-key"
    assert seen["model"] == PROVIDER_DEFAULT_MODELS["gemini"]


def test_provider_repairs_nested_bbox_and_normalizes_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live-regression: Gemini emitted `[[0,227,319,738]][0]` for bbox_norm."""
    quirky = _VALID.replace(
        '"bbox_norm": [0.1, 0.1, 0.6, 0.6]',
        '"bbox_norm": [[0, 227, 319, 738]][0]',
    )
    assert "${" not in quirky

    def fake_post(_url: str, **_kw: Any) -> _FakeResponse:
        return _FakeResponse({"choices": [{"message": {"content": quirky}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = build_provider("gemini", api_key="g-key")
    parsed = provider.structured(
        images=[b"jpeg-bytes"],
        system="sys",
        user="usr",
        schema=Decomposition,
        agent="perception",
        temperature=0.2,
        max_output_tokens=4096,
    )
    assert parsed.components[0].bbox_norm == [0.0, 0.227, 0.319, 0.738]


def test_bbox_validator_accepts_thousand_scale_without_nesting() -> None:
    from app.core.perception import PerceivedComponent

    component = PerceivedComponent.model_validate(
        {
            "label": "rice",
            "bbox_norm": [100, 200, 500, 800],
            "relative_size": "large",
            "physical_state": "cooked",
            "is_container": False,
            "occlusion": 0.0,
        }
    )
    assert component.bbox_norm == [0.1, 0.2, 0.5, 0.8]


def test_missing_provider_key_raises_typed_error() -> None:
    provider = build_provider("openai", api_key="")
    with pytest.raises(PipelineError) as exc:
        provider.structured(
            images=[b"jpeg-bytes"],
            system="sys",
            user="usr",
            schema=Decomposition,
            agent="perception",
            temperature=0.2,
            max_output_tokens=4096,
        )
    assert exc.value.code == "PROVIDER_EXHAUSTED"
    assert "OPENAI_API_KEY" in exc.value.detail
