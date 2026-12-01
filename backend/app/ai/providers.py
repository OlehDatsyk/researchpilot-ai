"""OpenAI, Anthropic and Google Gemini adapters (plain HTTPS, no vendor SDKs).

Each adapter asks for structured JSON output using the provider's native
mechanism where available, and the shared base class validates the result
with Pydantic before it is used anywhere.
"""

from __future__ import annotations

import json
from typing import Any

from app.ai.base import AIProviderError, LLMProvider, RawCompletion


class OpenAIProvider(LLMProvider):
    name = "openai"
    label = "OpenAI"

    def __init__(self, *args: Any, base_url: str = "https://api.openai.com/v1", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.base_url = base_url.rstrip("/")

    def _complete(
        self, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int
    ) -> RawCompletion:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name[:64], "schema": schema, "strict": False},
            },
            "max_completion_tokens": max_tokens,
        }
        with self._client() as client:
            response = client.post(
                f"{self.base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        self.check_status(response)
        data = self.json_body(response)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("OpenAI response had no choices", kind="bad_response") from exc
        if message.get("refusal"):
            raise AIProviderError("The model refused the request", kind="refused")
        if choice.get("finish_reason") == "length":
            raise AIProviderError("Model output was truncated (token limit)", kind="bad_response")
        usage = data.get("usage") or {}
        return RawCompletion(
            data=message.get("content") or "",
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            model=str(data.get("model") or self.model),
        )


class AnthropicProvider(LLMProvider):
    name = "anthropic"
    label = "Anthropic"
    endpoint = "https://api.anthropic.com/v1/messages"

    def _complete(
        self, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int
    ) -> RawCompletion:
        tool_name = "submit_result"
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [
                {
                    "name": tool_name,
                    "description": f"Submit the {schema_name} result as structured data.",
                    "input_schema": schema,
                }
            ],
            "tool_choice": {"type": "tool", "name": tool_name},
        }
        with self._client() as client:
            response = client.post(
                self.endpoint,
                json=body,
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
            )
        self.check_status(response)
        data = self.json_body(response)
        if data.get("stop_reason") == "max_tokens":
            raise AIProviderError("Model output was truncated (token limit)", kind="bad_response")
        if data.get("stop_reason") == "refusal":
            raise AIProviderError("The model refused the request", kind="refused")
        tool_input = None
        for block in data.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == tool_name:
                tool_input = block.get("input")
                break
        if tool_input is None:
            raise AIProviderError("Anthropic response contained no structured result", kind="bad_response")
        usage = data.get("usage") or {}
        return RawCompletion(
            data=tool_input,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            model=str(data.get("model") or self.model),
        )


class GeminiProvider(LLMProvider):
    name = "gemini"
    label = "Google Gemini"
    base = "https://generativelanguage.googleapis.com/v1beta/models"

    def _complete(
        self, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int
    ) -> RawCompletion:
        # The schema is given in the prompt and JSON mode is enforced; the result is validated afterwards.
        prompt = (
            f"{user}\n\nReturn a single JSON object that matches this JSON schema ({schema_name}):\n"
            f"{json.dumps(schema)}"
        )
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        with self._client() as client:
            response = client.post(
                f"{self.base}/{self.model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self.api_key},
            )
        self.check_status(response)
        data = self.json_body(response)
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback") or {}
            if feedback.get("blockReason"):
                raise AIProviderError("Gemini blocked the request", kind="refused")
            raise AIProviderError("Gemini returned no candidates", kind="bad_response")
        candidate = candidates[0]
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise AIProviderError("Model output was truncated (token limit)", kind="bad_response")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        usage = data.get("usageMetadata") or {}
        return RawCompletion(
            data=text,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            model=str(data.get("modelVersion") or self.model),
        )
