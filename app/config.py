"""Configuration shared by the command-line, API and analysis pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from app.core.constants import (
    DEFAULT_KB_VERSION,
    DEFAULT_VLM_FALLBACK_MODEL,
    DEFAULT_VLM_MODEL,
    FREE_VISION_MODELS,
    LIVE_VLM_PROVIDERS,
    MAX_IMAGE_SIDE,
    MAX_ROUNDS,
    MAX_UPLOAD_MB,
    MIN_IMAGE_SIDE,
    MOCK_MODEL,
    OPENCODE_TIMEOUT_S,
    PROVIDER_DEFAULT_MODELS,
    RATE_LIMIT_HOURLY,
)

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    mock_mode: bool = True
    app_env: str = "dev"
    # Wang et al. (2026) paper method ("direct_vlm") is the default product
    # pipeline; "grounded" keeps the previous DB-grounded calculator as the
    # benchmark baseline condition. See docs/13-paper-method-wang2026.md.
    estimation_method: str = "direct_vlm"
    vlm_provider: str = "opencode"
    vlm_model: str = DEFAULT_VLM_MODEL
    vlm_fallback_model: str | None = DEFAULT_VLM_FALLBACK_MODEL
    opencode_api_key: str = field(default="", repr=False)
    openai_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    groq_api_key: str = field(default="", repr=False)
    opencode_timeout_s: float = OPENCODE_TIMEOUT_S
    kb_version: str = DEFAULT_KB_VERSION
    sqlite_path: Path = ROOT / "data" / "app.db"
    chroma_dir: Path = ROOT / "data" / "chroma"
    artifacts_dir: Path = ROOT / "data" / "artifacts"
    max_upload_mb: int = MAX_UPLOAD_MB
    max_image_side: int = MAX_IMAGE_SIDE
    max_clarify_rounds: int = MAX_ROUNDS
    rate_limit_hourly: int = RATE_LIMIT_HOURLY
    api_base_url: str = "http://127.0.0.1:8000"
    # User accounts, profiles, meal log, scores and recommendation plans.
    # Empty means "SQLite next to the analysis database"; docker-compose sets a
    # PostgreSQL URL (postgresql+psycopg://...) for the local deployment.
    user_db_url: str = ""
    jwt_secret: str = field(default="", repr=False)
    jwt_ttl_hours: int = 168
    cookie_secure: bool = False
    allow_guest: bool = True

    def __post_init__(self) -> None:
        if self.estimation_method not in {"direct_vlm", "grounded"}:
            raise ValueError("ESTIMATION_METHOD must be direct_vlm or grounded.")
        if not self.mock_mode and self.vlm_provider not in LIVE_VLM_PROVIDERS:
            raise ValueError(
                "VLM_PROVIDER must be one of: " + ", ".join(sorted(LIVE_VLM_PROVIDERS)) + "."
            )
        if not self.mock_mode and self.vlm_provider == "opencode":
            selected = {self.vlm_model}
            if self.vlm_fallback_model:
                selected.add(self.vlm_fallback_model)
            if not selected <= FREE_VISION_MODELS:
                raise ValueError(
                    "Choose an allowed free hosted vision model for VLM_MODEL and VLM_FALLBACK_MODEL."
                )
        if (
            self.max_upload_mb < 1
            or self.max_image_side < MIN_IMAGE_SIDE
            or not 0 <= self.max_clarify_rounds <= MAX_ROUNDS
            or self.rate_limit_hourly < 1
            or self.opencode_timeout_s <= 0
            or not 1 <= self.jwt_ttl_hours <= 24 * 365
        ):
            raise ValueError("Upload, image, clarification, rate or timeout limits are invalid.")

    @property
    def session_db_url(self) -> str:
        """SQLAlchemy URL for account data (PostgreSQL in Docker, SQLite in tests)."""
        if self.user_db_url:
            return self.user_db_url
        return f"sqlite:///{(self.sqlite_path.parent / 'users.db').as_posix()}"

    @property
    def jwt_secret_path(self) -> Path:
        return self.sqlite_path.parent / ".jwt_secret"

    @property
    def provider(self) -> str:
        return "mock" if self.mock_mode else self.vlm_provider

    @property
    def provider_api_key(self) -> str:
        """Server-side key for the selected live provider (never exposed)."""
        return {
            "opencode": self.opencode_api_key,
            "openai": self.openai_api_key,
            "gemini": self.gemini_api_key,
            "groq": self.groq_api_key,
        }.get(self.vlm_provider, "")

    def api_key_for(self, provider: str) -> str:
        return {
            "opencode": self.opencode_api_key,
            "openai": self.openai_api_key,
            "gemini": self.gemini_api_key,
            "groq": self.groq_api_key,
        }.get(provider, "")

    @property
    def model(self) -> str:
        if self.mock_mode:
            return MOCK_MODEL
        if self.vlm_provider != "opencode" and self.vlm_model == DEFAULT_VLM_MODEL:
            return PROVIDER_DEFAULT_MODELS[self.vlm_provider]
        return self.vlm_model

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv(ROOT / ".env", override=False)
        defaults = cls()
        raw_mock_mode = os.getenv("MOCK_MODE", "1")
        if raw_mock_mode not in ("0", "1"):
            raise ValueError("MOCK_MODE must be 0 or 1.")
        fallback = os.getenv("VLM_FALLBACK_MODEL")
        provider = os.getenv("VLM_PROVIDER") or defaults.vlm_provider
        default_fallback = defaults.vlm_fallback_model if provider == "opencode" else None
        return cls(
            mock_mode=raw_mock_mode == "1",
            app_env=os.getenv("APP_ENV", defaults.app_env),
            estimation_method=os.getenv("ESTIMATION_METHOD", defaults.estimation_method)
            .strip()
            .lower(),
            vlm_provider=provider,
            vlm_model=(os.getenv("VLM_MODEL") or "").strip() or defaults.vlm_model,
            vlm_fallback_model=default_fallback if fallback is None else (fallback.strip() or None),
            opencode_api_key=os.getenv("OPENCODE_API_KEY", "").strip(),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            opencode_timeout_s=float(os.getenv("OPENCODE_TIMEOUT_S", defaults.opencode_timeout_s)),
            kb_version=os.getenv("KB_VERSION") or defaults.kb_version,
            sqlite_path=Path(os.getenv("SQLITE_PATH", defaults.sqlite_path)),
            chroma_dir=Path(os.getenv("CHROMA_DIR", defaults.chroma_dir)),
            artifacts_dir=Path(os.getenv("ARTIFACTS_DIR", defaults.artifacts_dir)),
            max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", defaults.max_upload_mb)),
            max_image_side=int(os.getenv("MAX_IMAGE_SIDE", defaults.max_image_side)),
            max_clarify_rounds=int(os.getenv("MAX_CLARIFY_ROUNDS", defaults.max_clarify_rounds)),
            rate_limit_hourly=int(os.getenv("RATE_LIMIT_HOURLY", defaults.rate_limit_hourly)),
            api_base_url=os.getenv("API_BASE_URL") or defaults.api_base_url,
            user_db_url=os.getenv("USER_DB_URL", "").strip(),
            jwt_secret=os.getenv("JWT_SECRET", "").strip(),
            jwt_ttl_hours=int(os.getenv("JWT_TTL_HOURS", defaults.jwt_ttl_hours)),
            cookie_secure=os.getenv("COOKIE_SECURE", "0") == "1",
            allow_guest=os.getenv("ALLOW_GUEST", "1") == "1",
        )
