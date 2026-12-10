"""Select the offline fixture or a hosted vision provider (Wang et al. roster)."""

from __future__ import annotations

from app.config import Settings
from app.core.constants import PROVIDER_DEFAULT_MODELS, PROVIDER_INFERENCE_URLS, PROVIDER_KEY_ENV
from app.core.errors import PipelineError
from app.providers.base import VisionProvider
from app.providers.mock import MockProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.providers.opencode import OpenCodeProvider


def build_provider(
    provider: str,
    *,
    model: str | None = None,
    api_key: str = "",
    fallback_model: str | None = None,
    timeout: float = 30.0,
) -> VisionProvider:
    """Construct one provider instance (fresh per sample in benchmarks)."""
    if provider == "mock":
        return MockProvider()
    if provider not in PROVIDER_INFERENCE_URLS:
        raise PipelineError(
            "PROVIDER_EXHAUSTED",
            503,
            f"Unknown vision provider '{provider}'.",
            retryable=False,
        )
    if provider == "opencode":
        # Preserve the historical fallback pairing for the free models.
        return OpenAICompatibleProvider(
            name="opencode",
            base_url=PROVIDER_INFERENCE_URLS[provider],
            api_key=api_key,
            model=model or PROVIDER_DEFAULT_MODELS[provider],
            fallback_model=fallback_model,
            timeout=timeout,
            key_env=PROVIDER_KEY_ENV[provider],
        )
    return OpenAICompatibleProvider(
        name=provider,
        base_url=PROVIDER_INFERENCE_URLS[provider],
        api_key=api_key,
        model=model or PROVIDER_DEFAULT_MODELS[provider],
        fallback_model=fallback_model,
        timeout=timeout,
        key_env=PROVIDER_KEY_ENV[provider],
    )


def get_provider(settings: Settings, image_sha256: str | None = None) -> VisionProvider:
    if settings.mock_mode:
        return MockProvider(image_sha256)
    if settings.vlm_provider == "opencode":
        return OpenCodeProvider(settings)
    return build_provider(
        settings.vlm_provider,
        model=settings.model,
        api_key=settings.provider_api_key,
        fallback_model=settings.vlm_fallback_model,
        timeout=settings.opencode_timeout_s,
    )
