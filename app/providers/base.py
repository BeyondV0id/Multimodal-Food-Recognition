"""Typed provider contract and per-call accounting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.core.errors import PipelineError

Output = TypeVar("Output", bound=BaseModel)


@dataclass(frozen=True)
class CallMeta:
    provider: str
    model: str
    agent: str
    latency_ms: int
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    raw_response_path: Path | None = None
    ok: bool = True
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class VisionProvider(Protocol):
    name: str
    model: str
    calls: list[CallMeta]
    request_budget: int | None

    def structured(
        self,
        *,
        images: list[bytes],
        system: str,
        user: str,
        schema: type[Output],
        agent: str,
        temperature: float,
        max_output_tokens: int,
        seed: int = 7,
    ) -> Output: ...


class SchemaViolation(PipelineError):
    def __init__(self, detail: str, calls: list[CallMeta]) -> None:
        super().__init__("SCHEMA_VIOLATION", 502, detail, retryable=True, calls=calls)
