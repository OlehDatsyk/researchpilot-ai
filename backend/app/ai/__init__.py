"""AI provider registry."""

from __future__ import annotations

from app.ai.base import AIProviderError, AIResult, LLMProvider
from app.ai.providers import AnthropicProvider, GeminiProvider, OpenAIProvider
from app.config import Settings

__all__ = [
    "AIProviderError",
    "AIResult",
    "LLMProvider",
    "configured_ai_providers",
    "get_ai_provider",
]

_KEYS = {
    "openai": "openai_api_key",
    "anthropic": "anthropic_api_key",
    "gemini": "gemini_api_key",
}


def configured_ai_providers(settings: Settings) -> list[str]:
    return [name for name, attr in _KEYS.items() if settings.secret_value(attr)]


def get_ai_provider(settings: Settings) -> LLMProvider | None:
    """Return the selected provider or None when no AI credentials are configured."""
    configured = configured_ai_providers(settings)
    choice = settings.ai_provider.strip().lower()
    if choice in ("none", "disabled"):
        return None
    if choice:
        if choice not in configured:
            return None
    elif configured:
        choice = configured[0]
    else:
        return None
    key = settings.secret_value(_KEYS[choice]) or ""
    if choice == "openai":
        return OpenAIProvider(
            key,
            settings.openai_model,
            base_url=settings.openai_base_url,
            timeout=settings.ai_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            max_retries=settings.ai_max_retries,
        )
    if choice == "anthropic":
        return AnthropicProvider(
            key,
            settings.anthropic_model,
            timeout=settings.ai_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            max_retries=settings.ai_max_retries,
        )
    return GeminiProvider(
        key,
        settings.gemini_model,
        timeout=settings.ai_timeout_seconds,
        max_output_tokens=settings.ai_max_output_tokens,
        max_retries=settings.ai_max_retries,
    )
