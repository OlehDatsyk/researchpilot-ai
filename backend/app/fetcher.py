"""SSRF-safe page retrieval used for source accessibility checks.

* Every hop (including redirects) is validated with :func:`resolve_public_target`.
* The TCP connection goes to the validated IP; TLS SNI and certificate
  verification use the original host name.
* robots.txt is honoured for our user agent.
* Response size, content type and time are bounded.
* Paywalled / login-protected pages are not bypassed: non-2xx responses are
  simply recorded as inaccessible.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

import httpx

from app.urlsafety import PublicTarget, Resolver, UnsafeURLError, resolve_public_target

logger = logging.getLogger(__name__)

_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe", "template"}
_DATE_META_KEYS = {
    "article:published_time",
    "og:article:published_time",
    "datepublished",
    "date",
    "dc.date",
    "dc.date.issued",
    "citation_publication_date",
    "citation_date",
    "pubdate",
    "publish-date",
    "sailthru.date",
}


@dataclass
class FetchResult:
    status: str  # accessible | inaccessible | blocked_by_robots | blocked_unsafe_url | unsupported_content
    http_status: int | None = None
    final_url: str | None = None
    content_type: str = ""
    text: str = ""
    title: str = ""
    published_date: date | None = None
    error: str | None = None


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.meta: dict[str, str] = {}
        self.jsonld: list[str] = []
        self._skip_depth = 0
        self._in_title = False
        self._in_jsonld = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or attr.get("itemprop") or "").lower()
            if key and attr.get("content"):
                self.meta.setdefault(key, attr["content"])
            return
        if tag == "script" and attr.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr", "section", "article"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        if tag == "script":
            self._in_jsonld = False
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self.jsonld.append(data)
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip_depth:
            return
        self.parts.append(data)


def _parse_iso_date(value: str) -> date | None:
    value = value.strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    if not match:
        return None
    try:
        parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    if parsed.year < 1900 or parsed > date.today():
        return None
    return parsed


def _find_jsonld_date(blobs: list[str]) -> date | None:
    for blob in blobs:
        try:
            data = json.loads(blob)
        except (json.JSONDecodeError, ValueError):
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                value = item.get("datePublished")
                if isinstance(value, str):
                    parsed = _parse_iso_date(value)
                    if parsed:
                        return parsed
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
    return None


def extract_html(html: str) -> tuple[str, str, date | None]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        logger.debug("HTML parse error", exc_info=True)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    published = None
    for key in _DATE_META_KEYS:
        if key in parser.meta:
            published = _parse_iso_date(parser.meta[key])
            if published:
                break
    if published is None:
        published = _find_jsonld_date(parser.jsonld)
    return text, title[:500], published


@dataclass
class SafeFetcher:
    user_agent: str
    timeout: float = 10.0
    max_bytes: int = 2_000_000
    max_redirects: int = 3
    resolver: Resolver | None = None
    transport: httpx.BaseTransport | None = None
    _robots_cache: dict[str, RobotFileParser | None] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(self.timeout, connect=min(5.0, self.timeout)),
            follow_redirects=False,
            transport=self.transport,
            trust_env=False,  # never route through proxies configured in the environment
        )

    def _request(self, client: httpx.Client, target: PublicTarget) -> httpx.Response:
        ip = target.ip
        host_for_url = f"[{ip}]" if ":" in ip else ip
        url = f"{target.scheme}://{host_for_url}:{target.port}{target.path_and_query}"
        host_header = target.host if target.port in (80, 443) else f"{target.host}:{target.port}"
        request = client.build_request(
            "GET",
            url,
            headers={
                "Host": host_header,
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
                "Accept-Language": "en;q=0.9,*;q=0.5",
            },
            extensions={"sni_hostname": target.host},
        )
        return client.send(request, stream=True)

    def _get(self, url: str) -> tuple[httpx.Response, bytes, str]:
        """GET with validated redirects. Returns (response, body, final_url)."""
        current = url
        with self._client() as client:
            for _ in range(self.max_redirects + 1):
                target = resolve_public_target(current, self.resolver)
                response = self._request(client, target)
                try:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            return response, b"", current
                        current = urljoin(current, location)
                        continue
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            break
                    return response, bytes(body[: self.max_bytes]), current
                finally:
                    response.close()
        raise UnsafeURLError("Too many redirects")

    def _robots_for(self, url: str) -> RobotFileParser | None:
        target = resolve_public_target(url, self.resolver)
        origin = f"{target.scheme}://{target.host}"
        with self._lock:
            if origin in self._robots_cache:
                return self._robots_cache[origin]
        parser: RobotFileParser | None = RobotFileParser()
        try:
            response, body, _ = self._get(origin + "/robots.txt")
            if response.status_code >= 500:
                parser = None  # server error -> treat as disallowed (conservative)
            elif response.status_code >= 400:
                parser.parse([])  # type: ignore[union-attr]  # no robots.txt -> allowed
            else:
                parser.parse(body.decode("utf-8", errors="replace").splitlines())  # type: ignore[union-attr]
        except (httpx.HTTPError, UnsafeURLError):
            parser = None
        with self._lock:
            self._robots_cache[origin] = parser
        return parser

    def allowed_by_robots(self, url: str) -> bool:
        parser = self._robots_for(url)
        if parser is None:
            return False
        return parser.can_fetch(self.user_agent.split("/")[0], url)

    def fetch(self, url: str) -> FetchResult:
        try:
            resolve_public_target(url, self.resolver)
        except UnsafeURLError as exc:
            return FetchResult(status="blocked_unsafe_url", error=str(exc))
        try:
            if not self.allowed_by_robots(url):
                return FetchResult(status="blocked_by_robots", error="Disallowed or unavailable robots.txt")
            started = time.monotonic()
            response, body, final_url = self._get(url)
        except UnsafeURLError as exc:
            return FetchResult(status="blocked_unsafe_url", error=str(exc))
        except httpx.TimeoutException:
            return FetchResult(status="inaccessible", error="Request timed out")
        except httpx.HTTPError as exc:
            return FetchResult(status="inaccessible", error=f"Connection error: {type(exc).__name__}")
        logger.debug("fetched %s in %.2fs", url, time.monotonic() - started)
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if response.status_code >= 400 or response.status_code < 200:
            return FetchResult(
                status="inaccessible",
                http_status=response.status_code,
                final_url=final_url,
                error=f"HTTP {response.status_code}",
            )
        if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
            return FetchResult(
                status="unsupported_content",
                http_status=response.status_code,
                final_url=final_url,
                content_type=content_type,
            )
        encoding = response.encoding or "utf-8"
        try:
            raw = body.decode(encoding, errors="replace")
        except LookupError:
            raw = body.decode("utf-8", errors="replace")
        if content_type == "text/plain":
            text, title, published = raw, "", None
        else:
            text, title, published = extract_html(raw)
        return FetchResult(
            status="accessible",
            http_status=response.status_code,
            final_url=final_url,
            content_type=content_type,
            text=text[:200_000],
            title=title,
            published_date=published,
        )
