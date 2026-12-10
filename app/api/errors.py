"""HTTP problem details for the public API."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.errors import PipelineError
from app.core.store import AnalysisInProgress, MissingAnalysis

logger = logging.getLogger(__name__)

TITLES = {
    "IMAGE_UNREADABLE": "The uploaded image could not be opened",
    "IMAGE_TOO_SMALL": "The uploaded image is too small",
    "IMAGE_TOO_LARGE": "The uploaded image is too large",
    "UNSUPPORTED_MEDIA_TYPE": "Unsupported image format",
    "PROVIDER_TIMEOUT": "The vision model timed out",
    "PROVIDER_UNAVAILABLE": "The vision model is unavailable",
    "PROVIDER_EXHAUSTED": "The vision model is unavailable",
    "SCHEMA_VIOLATION": "The vision model returned an invalid response",
    "KB_UNAVAILABLE": "The nutrition knowledge base is unavailable",
    "RATE_LIMITED": "Too many analyses",
    "NOT_FOUND": "Analysis or resource not found",
    "STATE_CONFLICT": "The analysis is in a different state",
    "INVALID_REQUEST": "The request contains invalid values",
    "INTERNAL_ERROR": "The analysis could not be completed",
    "UNAUTHENTICATED": "Sign in required",
    "FORBIDDEN": "This action is not allowed",
    "EMAIL_TAKEN": "An account already uses this email",
    "ACCOUNT_DISABLED": "This account is disabled",
    "WEAK_PASSWORD": "The password does not meet the policy",
}


class Problem(Exception):
    def __init__(
        self,
        code: str,
        status: int,
        detail: str,
        *,
        retryable: bool = False,
        analysis_id: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.status = status
        self.detail = detail
        self.retryable = retryable
        self.analysis_id = analysis_id

    def response(self) -> JSONResponse:
        problem: dict[str, str | int | bool] = {
            "type": f"https://errors.local/{self.code.lower().replace('_', '-')}",
            "title": TITLES.get(self.code, "The request could not be completed"),
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "retryable": self.retryable,
        }
        if self.analysis_id is not None:
            problem["analysis_id"] = self.analysis_id
        return JSONResponse(problem, status_code=self.status, media_type="application/problem+json")


def register_errors(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def problem_handler(_request: Request, error: Problem) -> JSONResponse:
        return error.response()

    @app.exception_handler(PipelineError)
    async def pipeline_error(request: Request, error: PipelineError) -> JSONResponse:
        return Problem(
            error.code,
            error.status_code,
            error.detail,
            retryable=error.retryable,
            analysis_id=request.path_params.get("analysis_id"),
        ).response()

    @app.exception_handler(MissingAnalysis)
    async def not_found(_request: Request, error: MissingAnalysis) -> JSONResponse:
        return Problem("NOT_FOUND", 404, "This analysis is unavailable.").response()

    @app.exception_handler(AnalysisInProgress)
    async def in_progress(_request: Request, error: AnalysisInProgress) -> JSONResponse:
        return Problem(
            "STATE_CONFLICT",
            409,
            "This photo is already being analysed. Try again shortly.",
            retryable=True,
            analysis_id=str(error),
        ).response()

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        fields = [
            f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
            for issue in error.errors()[:4]
        ]
        return Problem(
            "INVALID_REQUEST",
            422,
            ". ".join(fields),
            analysis_id=request.path_params.get("analysis_id"),
        ).response()

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if error.status_code == 404 else "INVALID_REQUEST"
        return Problem(code, error.status_code, str(error.detail)).response()

    @app.exception_handler(Exception)
    async def internal_error(request: Request, error: Exception) -> JSONResponse:
        logger.error("API error for %s", request.url.path, exc_info=error)
        return Problem(
            "INTERNAL_ERROR",
            500,
            "The analysis service encountered an error.",
            analysis_id=request.path_params.get("analysis_id"),
        ).response()
