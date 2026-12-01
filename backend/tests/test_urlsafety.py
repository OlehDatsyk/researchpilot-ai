"""SSRF protection, URL normalisation and the safe fetcher."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from app.fetcher import SafeFetcher, extract_html
from app.urlsafety import (
    UnsafeURLError,
    domain_of,
    is_public_ip,
    is_safe_display_url,
    normalize_url,
    resolve_public_target,
)

PUBLIC_IP = "93.184.216.34"


def resolver_for(mapping: dict[str, list[str]]):  # type: ignore[no-untyped-def]
    def resolve(host: str, port: int) -> list[str]:
        if host not in mapping:
            raise OSError("NXDOMAIN")
        return mapping[host]

    return resolve


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://127.1/",
        "http://2130706433/",
        "http://0x7f000001/",
        "http://0177.0.0.1/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00::1]/",
        "http://[fe80::1]/",
        "http://metadata.google.internal/",
        "http://service.internal/",
        "http://printer.local/",
        "http://user:pass@example.com/",
        "ftp://example.com/",
        "file:///etc/passwd",
        "gopher://example.com/",
        "javascript:alert(1)",
        "http://example.com:8080/",
        "http://example.com:22/",
        "http://exa mple.com/\r\nHost: evil",
    ],
)
def test_unsafe_urls_rejected(url: str) -> None:
    with pytest.raises(UnsafeURLError):
        resolve_public_target(url, resolver_for({"example.com": [PUBLIC_IP]}))


def test_dns_resolving_to_private_is_rejected() -> None:
    resolver = resolver_for(
        {"rebind.example.com": ["93.184.216.34", "10.0.0.1"], "evil.example.com": ["127.0.0.1"]}
    )
    with pytest.raises(UnsafeURLError):
        resolve_public_target("https://rebind.example.com/", resolver)
    with pytest.raises(UnsafeURLError):
        resolve_public_target("https://evil.example.com/", resolver)


def test_public_url_allowed_and_pins_ip() -> None:
    target = resolve_public_target("https://Example.com/a?b=1", resolver_for({"example.com": [PUBLIC_IP]}))
    assert target.ip == PUBLIC_IP and target.host == "example.com" and target.port == 443
    assert target.path_and_query == "/a?b=1"


def test_is_public_ip() -> None:
    assert is_public_ip("8.8.8.8")
    for ip in ("127.0.0.1", "10.1.1.1", "169.254.169.254", "::1", "::ffff:10.0.0.1", "224.0.0.1", "fc00::1"):
        assert not is_public_ip(ip)


def test_normalize_url_and_domain() -> None:
    assert (
        normalize_url("HTTP://WWW.Example.com/Path/?utm_source=x&b=2&a=1#frag")
        == "https://example.com/Path?a=1&b=2"
    )
    assert normalize_url("https://example.com/a/") == normalize_url("https://example.com/a")
    assert domain_of("https://www.news.example.co.uk/x") == "news.example.co.uk"
    assert not is_safe_display_url("javascript:alert(1)")
    assert not is_safe_display_url("data:text/html,<script>")
    assert is_safe_display_url("https://example.com/x")


def test_extract_html_strips_scripts_and_finds_date() -> None:
    html = """<html><head><title>T</title><meta property="article:published_time" content="2022-01-05T10:00:00Z">
    <script>var secret = 1;</script></head><body><nav>menu</nav><p>Hello world text.</p></body></html>"""
    text, title, published = extract_html(html)
    assert "Hello world" in text and "secret" not in text and "menu" not in text
    assert title == "T" and published == date(2022, 1, 5)
    _, _, none_date = extract_html('<meta name="date" content="not a date">')
    assert none_date is None


def make_fetcher(handler, mapping=None, **kw):  # type: ignore[no-untyped-def]
    return SafeFetcher(
        user_agent="ResearchPilotBot/1.0",
        transport=httpx.MockTransport(handler),
        resolver=resolver_for(mapping or {"site.example.com": [PUBLIC_IP]}),
        **kw,
    )


def test_fetcher_connects_to_validated_ip_and_respects_robots() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text="<p>Public page text here.</p>"
        )

    f = make_fetcher(handler)
    ok = f.fetch("https://site.example.com/article")
    assert ok.status == "accessible" and "Public page" in ok.text
    assert all(host == PUBLIC_IP and hdr == "site.example.com" for host, hdr in seen)
    blocked = f.fetch("https://site.example.com/private/x")
    assert blocked.status == "blocked_by_robots"


def test_fetcher_blocks_redirect_to_internal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    result = make_fetcher(handler).fetch("https://site.example.com/go")
    assert result.status == "blocked_unsafe_url"


def test_fetcher_status_content_type_and_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/paywall":
            return httpx.Response(402)
        if request.url.path == "/pdf":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"a" * 5000)

    f = make_fetcher(handler, max_bytes=1000)
    assert f.fetch("https://site.example.com/paywall").status == "inaccessible"
    assert f.fetch("https://site.example.com/pdf").status == "unsupported_content"
    big = f.fetch("https://site.example.com/big")
    assert big.status == "accessible" and len(big.text) == 1000
    assert f.fetch("http://127.0.0.1/").status == "blocked_unsafe_url"


def test_fetcher_robots_server_error_is_conservative() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(503)
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<p>x</p>")

    assert make_fetcher(handler).fetch("https://site.example.com/a").status == "blocked_by_robots"
