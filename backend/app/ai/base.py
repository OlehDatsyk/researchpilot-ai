"""Provider-independent structured-output LLM interface."""

from __future__ import annotations

import copy
import json
import logging
import random
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class AIProviderError(Exception):
    def __init__(self, message: str, *, kind: str = "error", retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind  # auth | rate_limit | timeout | bad_response | unavailable | refused | error
        self.retryable = retryable


@dataclass
class RawCompletion:
    data: Any  # parsed JSON object (dict) or JSON text
    input_tokens: int | None
    output_tokens: int | None
    model: str


@dataclass
class AIResult[T: BaseModel]:
    parsed: T
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    attempts: list[dict[str, Any]] = field(default_factory=list)


UsageCallback = Callable[[str, str, int | None, int | None, bool], None]


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return a JSON schema without $ref/$defs/title keys (portable across providers)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any, depth: int = 0) -> Any:
        if depth > 20:
            return {}
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs.get(name, {})), depth + 1)
            return {k: resolve(v, depth + 1) for k, v in node.items() if k not in ("title", "default")}
        if isinstance(node, list):
            return [resolve(v, depth + 1) for v in node]
        return node

    resolved = resolve(schema)
    return resolved if isinstance(resolved, dict) else {}


def extract_json(text: str) -> Any:
    text = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise AIProviderError("Model did not return valid JSON", kind="bad_response")


class LLMProvider(ABC):
    name: str = "base"
    label: str = "LLM"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout: float = 120.0,
        max_output_tokens: int = 4000,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_output_tokens = max_output_tokens
        self.max_retries = max_retries
        self.transport = transport
        self._sleep = sleep

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(self.timeout, connect=10.0), transport=self.transport, trust_env=False
        )

    def generate(
        self,
        system: str,
        user: str,
        output_model: type[T],
        *,
        max_tokens: int | None = None,
        on_usage: UsageCallback | None = None,
        purpose: str = "",
    ) -> AIResult[T]:
        """Call the model and validate the structured output.

        Retries transient provider errors with exponential backoff. If the model
        returns JSON that fails validation, one repair attempt is made with the
        validation error. Each HTTP call is reported through ``on_usage``.
        """
        schema = inline_schema(output_model)
        tokens = min(max_tokens or self.max_output_tokens, self.max_output_tokens)
        user_message = user
        total_in = 0
        total_out = 0
        saw_tokens = False
        last_error: Exception | None = None
        for repair in range(2):
            raw = self._call_with_retries(
                system, user_message, schema, output_model.__name__, tokens, on_usage, purpose
            )
            if raw.input_tokens is not None or raw.output_tokens is not None:
                saw_tokens = True
                total_in += raw.input_tokens or 0
                total_out += raw.output_tokens or 0
            try:
                data = raw.data if isinstance(raw.data, dict | list) else extract_json(str(raw.data))
                parsed = output_model.model_validate(data)
                return AIResult(
                    parsed=parsed,
                    provider=self.name,
                    model=raw.model or self.model,
                    input_tokens=total_in if saw_tokens else None,
                    output_tokens=total_out if saw_tokens else None,
                )
            except (ValidationError, AIProviderError) as exc:
                last_error = exc
                if repair == 0:
                    summary = str(exc)[:1500]
                    user_message = (
                        f"{user}\n\nYour previous reply did not match the required JSON schema. "
                        f"Validation errors:\n{summary}\nReturn only valid JSON matching the schema."
                    )
        raise AIProviderError(
            f"Model output failed validation: {str(last_error)[:300]}", kind="bad_response"
        ) from last_error

    def _call_with_retries(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str,
        max_tokens: int,
        on_usage: UsageCallback | None,
        purpose: str,
    ) -> RawCompletion:
        attempt = 0
        while True:
            attempt += 1
            try:
                raw = self._complete(system, user, schema, schema_name, max_tokens)
                if on_usage:
                    on_usage(self.name, raw.model or self.model, raw.input_tokens, raw.output_tokens, True)
                return raw
            except httpx.TimeoutException as exc:
                error = AIProviderError("AI provider request timed out", kind="timeout", retryable=True)
                error.__cause__ = exc
            except httpx.HTTPError as exc:
                error = AIProviderError(
                    f"Could not reach AI provider ({type(exc).__name__})", kind="unavailable", retryable=True
                )
                error.__cause__ = exc
            except AIProviderError as exc:
                error = exc
            if on_usage:
                on_usage(self.name, self.model, None, None, False)
            if not error.retryable or attempt > self.max_retries:
                raise error
            backoff = min(20.0, 1.0 * 2 ** (attempt - 1)) + random.uniform(0, 0.5)  # noqa: S311  # nosec B311 - retry jitter, not security
            logger.info("AI retry %s after %s (%s, %s)", attempt, error.kind, self.name, purpose)
            self._sleep(backoff)

    @staticmethod
    def check_status(response: httpx.Response) -> None:
        code = response.status_code
        if code in (401, 403):
            raise AIProviderError("AI provider rejected the API key or permissions", kind="auth")
        if code == 429:
            raise AIProviderError(
                "AI provider rate limit or quota reached", kind="rate_limit", retryable=True
            )
        if code in (408, 409) or code >= 500:
            raise AIProviderError(
                f"AI provider unavailable (HTTP {code})", kind="unavailable", retryable=True
            )
        if code >= 400:
            raise AIProviderError(f"AI provider rejected the request (HTTP {code})", kind="error")

    @staticmethod
    def json_body(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as exc:
            raise AIProviderError("AI provider returned invalid JSON", kind="bad_response") from exc
        if not isinstance(data, dict):
            raise AIProviderError("AI provider returned an unexpected payload", kind="bad_response")
        return data

    @abstractmethod
    def _complete(
        self, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int
    ) -> RawCompletion: ...
