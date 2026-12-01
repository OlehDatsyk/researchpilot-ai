"""Concrete web search adapters.

* Brave Search API  - https://api.search.brave.com/  (header X-Subscription-Token)
* Tavily Search API - https://api.tavily.com/search (Bearer token)
* Serper (Google SERP API) - https://google.serper.dev/search (header X-API-KEY)

All three are paid/metered third-party services with their own terms; the
adapters only call their documented JSON endpoints and never scrape search
engine result pages.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.search.base import SearchProvider, SearchResult, parse_provider_date, text_of


class BraveSearchProvider(SearchProvider):
    name = "brave"
    label = "Brave Search API"
    endpoint = "https://api.search.brave.com/res/v1/web/search"

    def _send(self, client: httpx.Client, query: str, count: int) -> httpx.Response:
        return client.get(
            self.endpoint,
            params={"q": query, "count": min(max(count, 1), 20), "safesearch": "moderate"},
            headers={"Accept": "application/json", "X-Subscription-Token": self.api_key},
        )

    def _parse(self, data: dict[str, Any]) -> list[SearchResult]:
        web = data.get("web") or {}
        items = web.get("results") if isinstance(web, dict) else None
        results: list[SearchResult] = []
        for i, item in enumerate(items or []):
            if not isinstance(item, dict):
                continue
            profile = item.get("profile") if isinstance(item.get("profile"), dict) else {}
            results.append(
                SearchResult(
                    title=text_of(item.get("title"), 500),
                    url=str(item.get("url") or "").strip(),
                    snippet=text_of(item.get("description")),
                    rank=i,
                    published_date=parse_provider_date(item.get("page_age")),
                    publisher=text_of((profile or {}).get("name"), 200),
                )
            )
        return results


class TavilySearchProvider(SearchProvider):
    name = "tavily"
    label = "Tavily Search API"
    endpoint = "https://api.tavily.com/search"

    def _send(self, client: httpx.Client, query: str, count: int) -> httpx.Response:
        return client.post(
            self.endpoint,
            json={
                "query": query,
                "max_results": min(max(count, 1), 20),
                "search_depth": "basic",
                "include_answer": False,
                "include_raw_content": False,
            },
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )

    def _parse(self, data: dict[str, Any]) -> list[SearchResult]:
        results: list[SearchResult] = []
        for i, item in enumerate(data.get("results") or []):
            if not isinstance(item, dict):
                continue
            results.append(
                SearchResult(
                    title=text_of(item.get("title"), 500),
                    url=str(item.get("url") or "").strip(),
                    snippet=text_of(item.get("content")),
                    rank=i,
                    published_date=parse_provider_date(item.get("published_date")),
                )
            )
        return results


class SerperSearchProvider(SearchProvider):
    name = "serper"
    label = "Serper (Google Search API)"
    endpoint = "https://google.serper.dev/search"

    def _send(self, client: httpx.Client, query: str, count: int) -> httpx.Response:
        return client.post(
            self.endpoint,
            json={"q": query, "num": min(max(count, 1), 20)},
            headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
        )

    def _parse(self, data: dict[str, Any]) -> list[SearchResult]:
        results: list[SearchResult] = []
        for i, item in enumerate(data.get("organic") or []):
            if not isinstance(item, dict):
                continue
            results.append(
                SearchResult(
                    title=text_of(item.get("title"), 500),
                    url=str(item.get("link") or "").strip(),
                    snippet=text_of(item.get("snippet")),
                    rank=i,
                    published_date=parse_provider_date(item.get("date")),
                )
            )
        return results


PROVIDER_CLASSES: dict[str, tuple[type[SearchProvider], str]] = {
    "brave": (BraveSearchProvider, "brave_search_api_key"),
    "tavily": (TavilySearchProvider, "tavily_api_key"),
    "serper": (SerperSearchProvider, "serper_api_key"),
}
