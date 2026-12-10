from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.constants import DEFAULT_VLM_FALLBACK_MODEL, DEFAULT_VLM_MODEL
from app.core.errors import PipelineError
from app.core.perception import Decomposition
from app.providers.opencode import OpenCodeProvider


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload
        self.request = httpx.Request(
            "POST", "https://opencode.ai/inference/openai/v1/chat/completions"
        )

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=self.request,
                response=self,  # type: ignore[arg-type]
            )

    def json(self) -> dict[str, Any]:
        return self._payload


def test_opencode_falls_back_from_primary_to_secondary_on_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_models: list[str] = []
    valid_json = json.dumps(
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

    def fake_post(
        _url: str, *, headers: dict[str, str], json: dict[str, Any], **_kwargs: Any
    ) -> _FakeResponse:
        assert headers["Authorization"] == "Bearer test-key"
        model = str(json["model"])
        seen_models.append(model)
        if model == DEFAULT_VLM_MODEL:
            return _FakeResponse(429, {"error": "rate limit"})
        return _FakeResponse(
            200,
            {
                "choices": [{"message": {"content": f"```json\n{valid_json}\n```"}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 45},
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    cfg = Settings(mock_mode=False, opencode_api_key="test-key")
    provider = OpenCodeProvider(cfg)
    parsed = provider.structured(
        images=[b"jpeg-bytes"],
        system="sys",
        user="usr",
        schema=Decomposition,
        agent="perception",
        temperature=0.0,
        max_output_tokens=1024,
    )
    assert isinstance(parsed, Decomposition)
    assert seen_models == [DEFAULT_VLM_MODEL, DEFAULT_VLM_FALLBACK_MODEL]
    assert provider.model == DEFAULT_VLM_FALLBACK_MODEL
    assert len(provider.calls) == 2
    assert provider.calls[0].ok is False
    assert provider.calls[1].ok is True
    assert provider.calls[1].input_tokens == 120
    assert provider.calls[1].output_tokens == 45


def test_opencode_missing_key_raises_exhausted() -> None:
    cfg = Settings(mock_mode=False, opencode_api_key="")
    provider = OpenCodeProvider(cfg)
    with pytest.raises(PipelineError) as exc:
        provider.structured(
            images=[b"jpeg-bytes"],
            system="sys",
            user="usr",
            schema=Decomposition,
            agent="perception",
            temperature=0.0,
            max_output_tokens=1024,
        )
    assert exc.value.code == "PROVIDER_EXHAUSTED"
