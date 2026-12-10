"""Vision through OpenCode Console's free hosted OpenAI-compatible endpoint."""

from __future__ import annotations

from app.config import Settings
from app.core.constants import OPENCODE_INFERENCE_URL
from app.providers.openai_compatible import ModelUnavailable, OpenAICompatibleProvider

__all__ = ["ModelUnavailable", "OpenCodeProvider"]


class OpenCodeProvider(OpenAICompatibleProvider):
    def __init__(self, settings: Settings) -> None:
        super().__init__(
            name="opencode",
            base_url=OPENCODE_INFERENCE_URL,
            api_key=settings.opencode_api_key,
            model=settings.model,
            fallback_model=settings.vlm_fallback_model,
            timeout=settings.opencode_timeout_s,
            key_env="OPENCODE_API_KEY",
        )
