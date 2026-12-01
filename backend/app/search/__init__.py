"""Search provider registry."""

from __future__ import annotations

from app.config import Settings
from app.search.base import SearchProvider, SearchProviderError, SearchResult
from app.search.providers import PROVIDER_CLASSES

__all__ = [
    "SearchProvider",
    "SearchProviderError",
    "SearchResult",
    "configured_search_providers",
    "get_search_provider",
]


def configured_search_providers(settings: Settings) -> list[str]:
    return [name for name, (_, key_attr) in PROVIDER_CLASSES.items() if settings.secret_value(key_attr)]


def get_search_provider(settings: Settings) -> SearchProvider | None:
    """Return the selected provider, or None when no search API is configured.

    The pipeline refuses to run without a provider - it never fabricates results.
    """
    configured = configured_search_providers(settings)
    choice = settings.search_provider.strip().lower()
    if choice in ("none", "disabled"):
        return None
    if choice:
        if choice not in configured:
            return None
    elif configured:
        choice = configured[0]
    else:
        return None
    cls, key_attr = PROVIDER_CLASSES[choice]
    return cls(
        settings.secret_value(key_attr) or "",
        timeout=settings.search_timeout_seconds,
        requests_per_second=settings.search_requests_per_second,
        max_retries=settings.search_max_retries,
    )
