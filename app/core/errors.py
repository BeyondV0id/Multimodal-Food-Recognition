"""Typed failures that the HTTP boundary converts to problem details."""

from __future__ import annotations

from typing import Any


class PipelineError(Exception):
    def __init__(
        self,
        code: str,
        status_code: int,
        detail: str,
        *,
        retryable: bool = False,
        calls: list[Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.status_code = status_code
        self.detail = detail
        self.retryable = retryable
        self.calls = calls or []
