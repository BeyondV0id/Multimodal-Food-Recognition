"""Vision through any OpenAI-compatible chat-completions endpoint.

One implementation serves OpenCode, OpenAI, Gemini (OpenAI-compatible
endpoint) and Groq, following the multi-model protocol of Wang et al.
(2026): every model is called independently, temperature 0.2, structured
JSON validated against a Pydantic schema, per-call latency/token logging.
"""

from __future__ import annotations

import base64
import json
import re
from time import perf_counter, sleep
from typing import Any

import httpx
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import ValidationError

from app.core.constants import MAX_PROVIDER_ATTEMPTS, PROVIDER_RETRY_DELAY_S
from app.core.errors import PipelineError
from app.providers.base import CallMeta, Output, SchemaViolation


class ModelUnavailable(PipelineError):
    """The current model cannot answer and a sibling model may still be available."""


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        fallback_model: str | None = None,
        timeout: float = 30.0,
        key_env: str = "API_KEY",
    ) -> None:
        self.name = name
        self.base_url = base_url
        self.model = model
        self._primary = model
        self._fallback = fallback_model
        self._api_key = api_key
        self._key_env = key_env
        self.timeout = timeout
        self.calls: list[CallMeta] = []
        self.request_budget: int | None = None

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
    ) -> Output:
        if not self._api_key:
            raise PipelineError(
                "PROVIDER_EXHAUSTED",
                503,
                f"Configure {self._key_env} on the API server.",
                retryable=True,
            )
        preferred = self._primary if agent == "perception" else self.model
        alternate = next(
            (model for model in (self._fallback, self._primary) if model and model != preferred),
            None,
        )

        def call_model(model: str) -> Output:
            item = self._attempt(
                model, images, system, user, schema, agent, temperature, max_output_tokens
            )
            if agent == "perception":
                self.model = model
            return item

        chosen: Runnable[None, Output] = RunnableLambda(lambda _: call_model(preferred))
        runnable = (
            chosen.with_fallbacks(
                [RunnableLambda(lambda _: call_model(alternate))],
                exceptions_to_handle=(ModelUnavailable, SchemaViolation),
            )
            if alternate
            else chosen
        )
        try:
            return runnable.invoke(None)
        except PipelineError as exc:
            exc.calls = list(self.calls)
            raise

    def _attempt(
        self,
        model: str,
        images: list[bytes],
        system: str,
        user: str,
        schema: type[Output],
        agent: str,
        temperature: float,
        max_output_tokens: int,
    ) -> Output:
        shape = json.dumps(schema.model_json_schema(), separators=(",", ":"))
        image_parts = [
            {
                "type": "image_url",
                "image_url": {
                    "url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
                },
            }
            for data in images
        ]
        error: PipelineError
        for attempt in range(MAX_PROVIDER_ATTEMPTS):
            if self.request_budget is not None and len(self.calls) >= self.request_budget:
                raise PipelineError(
                    "PROVIDER_EXHAUSTED", 503, "The visual verification request budget was reached."
                )
            start = perf_counter()
            data: dict[str, Any] = {}
            retry = False
            instruction = system + "\nReturn exactly one JSON object with this schema:\n" + shape
            if attempt:
                instruction += "\nThe previous response failed validation. Return the complete object without a code fence."
            try:
                response = httpx.post(
                    self.base_url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "model": model,
                        "stream": False,
                        "temperature": temperature,
                        "max_tokens": max_output_tokens,
                        "messages": [
                            {"role": "system", "content": instruction},
                            {
                                "role": "user",
                                "content": [{"type": "text", "text": user}, *image_parts],
                            },
                        ],
                    },
                    timeout=httpx.Timeout(self.timeout, connect=5.0),
                    trust_env=False,
                )
                response.raise_for_status()
                envelope = response.json()
                if not isinstance(envelope, dict):
                    raise ValueError("Expected an OpenAI-compatible response object.")
                data = envelope
                content = data["choices"][0]["message"]["content"]
                if isinstance(content, list):
                    content = "".join(
                        str(part.get("text", ""))
                        for part in content
                        if isinstance(part, dict) and part.get("type") == "text"
                    )
                if isinstance(content, str):
                    content = content.strip()
                    if content.startswith("```") and content.endswith("```"):
                        lines = content.splitlines()
                        if (
                            len(lines) >= 2
                            and lines[0].startswith("```")
                            and lines[-1].strip() == "```"
                        ):
                            content = "\n".join(lines[1:-1]).strip()
                try:
                    item = schema.model_validate_json(content, strict=True)
                except (ValidationError, ValueError, TypeError):
                    # Repair one observed VLM quirk: boxes emitted as
                    # ``[[...]][0]`` (invalid JSON). Retry once, else raise.
                    repaired = re.sub(r"\]\[0\](?=\s*[,}\]])", "]", content)
                    if repaired == content:
                        raise
                    item = schema.model_validate_json(repaired, strict=True)
            except httpx.TimeoutException:
                error = ModelUnavailable(
                    "PROVIDER_TIMEOUT",
                    504,
                    f"{self.name} did not respond within the configured timeout.",
                    retryable=True,
                )
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                reasons = {
                    400: f"{self.name} rejected the vision request.",
                    401: f"{self.name} rejected the API key. Check the server's {self._key_env}.",
                    403: f"{self.name} denied access to the configured model.",
                    404: "The configured vision model is unavailable.",
                    429: f"{self.name}'s usage limit was reached. Try again later.",
                }
                error_type = (
                    ModelUnavailable if status in (404, 429) or status >= 500 else PipelineError
                )
                error = error_type(
                    "PROVIDER_EXHAUSTED",
                    503,
                    reasons.get(
                        status, f"{self.name} could not complete the request (HTTP {status})."
                    ),
                    retryable=status in (404, 429) or status >= 500,
                )
                retry = status >= 500
            except httpx.HTTPError:
                error = PipelineError(
                    "PROVIDER_EXHAUSTED",
                    503,
                    f"The API server could not reach {self.name}.",
                    retryable=True,
                )
            except (ValidationError, IndexError, KeyError, TypeError, ValueError) as exc:
                detail = f"{self.name} returned invalid {schema.__name__} JSON."
                if isinstance(exc, ValidationError):
                    issue = exc.errors(include_input=False, include_url=False)[0]
                    location = ".".join(map(str, issue["loc"]))
                    if location:
                        detail = (
                            f"{self.name} returned invalid {schema.__name__} JSON at {location}."
                        )
                error = SchemaViolation(detail, [])
                retry = True
            else:
                self._record(model, agent, start, data)
                return item
            self._record(model, agent, start, data, error.code)
            if not retry:
                break
            if attempt + 1 < MAX_PROVIDER_ATTEMPTS:
                sleep(PROVIDER_RETRY_DELAY_S * 2**attempt)
        raise error

    def _record(
        self, model: str, agent: str, start: float, data: dict[str, Any], error: str | None = None
    ) -> None:
        usage = data.get("usage")
        token_counts = usage if isinstance(usage, dict) else {}
        input_tokens = token_counts.get("prompt_tokens")
        output_tokens = token_counts.get("completion_tokens")
        self.calls.append(
            CallMeta(
                provider=self.name,
                model=model,
                agent=agent,
                latency_ms=round((perf_counter() - start) * 1000),
                input_tokens=input_tokens if isinstance(input_tokens, int) else 0,
                output_tokens=output_tokens if isinstance(output_tokens, int) else 0,
                ok=error is None,
                error=error,
            )
        )
