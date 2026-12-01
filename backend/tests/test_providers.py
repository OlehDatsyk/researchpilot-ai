"""Search and AI provider adapters against mocked HTTP transports (no network, no paid calls)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.ai import configured_ai_providers, get_ai_provider
from app.ai.base import AIProviderError, inline_schema
from app.ai.providers import AnthropicProvider, GeminiProvider, OpenAIProvider
from app.ai.schemas import ChatAnswer, ResearchPlan
from app.search import get_search_provider
from app.search.base import SearchProviderError, parse_provider_date
from app.search.providers import BraveSearchProvider, SerperSearchProvider, TavilySearchProvider
from tests.conftest import make_settings


def transport(handler: Any) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def no_sleep(_s: float) -> None:
    return None


# ---------------------------------------------------------------- search


def test_brave_parses_results_and_sends_key() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("X-Subscription-Token")
        seen["q"] = request.url.params.get("q")
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {
                            "title": "<strong>Title</strong> A",
                            "url": "https://a.example.com/x",
                            "description": "Desc A",
                            "page_age": "2024-02-03T10:00:00",
                            "profile": {"name": "A News"},
                        },
                        {"title": "No url"},
                    ]
                }
            },
        )

    p = BraveSearchProvider("brave-key", transport=transport(handler), requests_per_second=0)
    results = p.search("heat pumps", 5)
    assert seen == {"key": "brave-key", "q": "heat pumps"}
    assert len(results) == 1
    assert results[0].title == "Title A"
    assert results[0].published_date == "2024-02-03"
    assert results[0].publisher == "A News"


def test_tavily_and_serper_parse() -> None:
    def tavily(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer tv-key"
        assert json.loads(request.content)["query"] == "q"
        return httpx.Response(
            200, json={"results": [{"title": "T", "url": "https://t.example.org", "content": "C"}]}
        )

    def serper(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-KEY"] == "sp-key"
        return httpx.Response(
            200,
            json={
                "organic": [
                    {"title": "S", "link": "https://s.example.org", "snippet": "Sn", "date": "3 days ago"},
                    {"title": "S2", "link": "https://s2.example.org", "snippet": "Sn", "date": "Mar 3, 2024"},
                ]
            },
        )

    t = TavilySearchProvider("tv-key", transport=transport(tavily), requests_per_second=0).search("q")
    assert t[0].url == "https://t.example.org" and t[0].snippet == "C"
    s = SerperSearchProvider("sp-key", transport=transport(serper), requests_per_second=0).search("q")
    assert s[0].published_date is None, "relative dates must not be converted into invented absolute dates"
    assert s[1].published_date == "2024-03-03"


def test_search_auth_error_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={})

    p = BraveSearchProvider("bad", transport=transport(handler), requests_per_second=0, sleep=no_sleep)
    with pytest.raises(SearchProviderError) as exc:
        p.search("x")
    assert exc.value.kind == "auth"
    assert calls["n"] == 1


def test_search_retries_rate_limit_then_succeeds() -> None:
    responses = iter(
        [
            httpx.Response(429),
            httpx.Response(503),
            httpx.Response(200, json={"organic": [{"title": "ok", "link": "https://ok.example.com"}]}),
        ]
    )
    p = SerperSearchProvider(
        "k",
        transport=transport(lambda r: next(responses)),
        requests_per_second=0,
        max_retries=2,
        sleep=no_sleep,
    )
    assert p.search("x")[0].title == "ok"


def test_search_timeout_and_malformed() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    p = TavilySearchProvider(
        "k", transport=transport(timeout), requests_per_second=0, max_retries=1, sleep=no_sleep
    )
    with pytest.raises(SearchProviderError) as exc:
        p.search("x")
    assert exc.value.kind == "timeout"
    bad = TavilySearchProvider(
        "k", transport=transport(lambda r: httpx.Response(200, text="<html>")), requests_per_second=0
    )
    with pytest.raises(SearchProviderError) as exc2:
        bad.search("x")
    assert exc2.value.kind == "bad_response"
    weird = TavilySearchProvider(
        "k",
        transport=transport(lambda r: httpx.Response(200, json={"results": "nope"})),
        requests_per_second=0,
    )
    assert weird.search("x") == []


def test_provider_date_parsing() -> None:
    assert parse_provider_date("2024-13-40") is None
    assert parse_provider_date("2999-01-01") is None
    assert parse_provider_date("yesterday") is None
    assert parse_provider_date("12 March 2021") == "2021-03-12"


def test_search_registry_selection() -> None:
    assert get_search_provider(make_settings()) is None
    s = make_settings(tavily_api_key="k", serper_api_key="k2")
    assert get_search_provider(s).name == "tavily"  # type: ignore[union-attr]
    assert get_search_provider(make_settings(serper_api_key="k", search_provider="serper")).name == "serper"  # type: ignore[union-attr]
    # Explicit provider without a key -> None (never silently fall back to something else)
    assert get_search_provider(make_settings(serper_api_key="k", search_provider="brave")) is None


# -------------------------------------------------------------------- AI


PLAN = {
    "interpretation": "i",
    "subtopics": [{"name": "a", "objective": "b"}],
    "queries": [{"query": "q", "subtopic": "a"}],
}


def test_openai_structured_output_and_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["Authorization"] == "Bearer sk-test"
        assert body["response_format"]["type"] == "json_schema"
        assert "$ref" not in json.dumps(body["response_format"]["json_schema"]["schema"])
        return httpx.Response(
            200,
            json={
                "model": "gpt-x",
                "choices": [{"message": {"content": json.dumps(PLAN)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    usage: list[Any] = []
    p = OpenAIProvider("sk-test", "gpt-x", transport=transport(handler), sleep=no_sleep)
    result = p.generate("sys", "user", ResearchPlan, on_usage=lambda *a: usage.append(a))
    assert result.parsed.subtopics[0].name == "a"
    assert (result.input_tokens, result.output_tokens) == (11, 7)
    assert usage == [("openai", "gpt-x", 11, 7, True)]


def test_anthropic_tool_use_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["x-api-key"] == "ak"
        assert body["tool_choice"] == {"type": "tool", "name": "submit_result"}
        return httpx.Response(
            200,
            json={
                "model": "claude-test",
                "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "name": "submit_result", "input": PLAN}],
                "usage": {"input_tokens": 5, "output_tokens": 3},
            },
        )

    result = AnthropicProvider("ak", "claude-test", transport=transport(handler)).generate(
        "s", "u", ResearchPlan
    )
    assert result.parsed.interpretation == "i" and result.input_tokens == 5


def test_gemini_json_mode_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "gk"
        assert request.url.path.endswith("/gemini-test:generateContent")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "```json\n" + json.dumps(PLAN) + "\n```"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4},
            },
        )

    result = GeminiProvider("gk", "gemini-test", transport=transport(handler)).generate(
        "s", "u", ResearchPlan
    )
    assert result.parsed.queries[0].query == "q" and result.output_tokens == 4


def test_ai_errors() -> None:
    for status, kind in ((401, "auth"), (400, "error")):
        p = OpenAIProvider(
            "k", "m", transport=transport(lambda r, s=status: httpx.Response(s, json={})), sleep=no_sleep
        )
        with pytest.raises(AIProviderError) as exc:
            p.generate("s", "u", ResearchPlan)
        assert exc.value.kind == kind
    truncated = AnthropicProvider(
        "k",
        "m",
        transport=transport(lambda r: httpx.Response(200, json={"stop_reason": "max_tokens", "content": []})),
    )
    with pytest.raises(AIProviderError):
        truncated.generate("s", "u", ResearchPlan)
    blocked = GeminiProvider(
        "k",
        "m",
        transport=transport(
            lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
        ),
    )
    with pytest.raises(AIProviderError) as exc3:
        blocked.generate("s", "u", ResearchPlan)
    assert exc3.value.kind == "refused"


def test_ai_retries_transient_errors() -> None:
    responses = iter(
        [
            httpx.Response(529, json={}),
            httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps({"answer": "a"})}}], "usage": {}}
            ),
        ]
    )
    usage: list[Any] = []
    p = OpenAIProvider(
        "k", "m", transport=transport(lambda r: next(responses)), max_retries=2, sleep=no_sleep
    )
    result = p.generate("s", "u", ChatAnswer, on_usage=lambda *a: usage.append(a))
    assert result.parsed.answer == "a"
    assert [u[-1] for u in usage] == [False, True]


def test_ai_validation_failure_after_repair() -> None:
    p = OpenAIProvider(
        "k",
        "m",
        transport=transport(
            lambda r: httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps({"wrong": True})}}]}
            )
        ),
        sleep=no_sleep,
    )
    with pytest.raises(AIProviderError) as exc:
        p.generate("s", "u", ResearchPlan)
    assert exc.value.kind == "bad_response"


def test_inline_schema_has_no_refs() -> None:
    schema = inline_schema(ResearchPlan)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    assert schema["properties"]["subtopics"]["items"]["properties"]["name"]["type"] == "string"


def test_ai_registry() -> None:
    assert get_ai_provider(make_settings()) is None
    s = make_settings(anthropic_api_key="a", gemini_api_key="g")
    assert configured_ai_providers(s) == ["anthropic", "gemini"]
    assert get_ai_provider(s).name == "anthropic"  # type: ignore[union-attr]
    assert get_ai_provider(make_settings(gemini_api_key="g", ai_provider="gemini")).name == "gemini"  # type: ignore[union-attr]
    assert get_ai_provider(make_settings(gemini_api_key="g", ai_provider="openai")) is None
