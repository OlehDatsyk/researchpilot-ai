"""URL validation, normalisation and SSRF protection.

Any server-side retrieval must go through :func:`resolve_public_target`, which
rejects non-HTTP schemes, credentials in URLs, unusual ports, internal host
names and every address that is not globally routable (loopback, RFC 1918,
link-local incl. cloud metadata 169.254.169.254, CGNAT, multicast, reserved,
IPv4-mapped IPv6 private ranges, ...). The caller then connects to the
*validated IP address* so a DNS answer cannot change between check and use
(DNS-rebinding protection).
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {None, 80, 443}
BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".intranet",
    ".lan",
    ".home",
    ".corp",
    ".localdomain",
    ".home.arpa",
)
BLOCKED_HOSTS = {
    "localhost",
    "metadata",
    "metadata.google.internal",
    "instance-data",
}
TRACKING_PARAMS = re.compile(
    r"^(utm_[a-z_]+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|yclid|_hsenc|_hsmi|ref_src|cmpid)$",
    re.I,
)

Resolver = Callable[[str, int], list[str]]


class UnsafeURLError(ValueError):
    """Raised when a URL may not be fetched server-side."""


@dataclass(frozen=True)
class PublicTarget:
    url: str
    scheme: str
    host: str  # IDNA-encoded host name
    port: int
    path_and_query: str
    ip: str


def default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            return is_public_ip(str(mapped))
        if ip.teredo is not None:
            return False
    return bool(
        ip.is_global
        and not ip.is_multicast
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def parse_http_url(url: str) -> tuple[str, str, int | None, str]:
    """Return (scheme, idna_host, port, path_and_query) or raise UnsafeURLError."""
    if not isinstance(url, str) or len(url) > 2048:
        raise UnsafeURLError("URL is missing or too long")
    if any(ch in url for ch in ("\r", "\n", "\t", "\x00", "\\")):
        raise UnsafeURLError("URL contains forbidden characters")
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError("Only http and https URLs are allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    host = (parts.hostname or "").strip().rstrip(".").lower()
    if not host:
        raise UnsafeURLError("URL has no host")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("Invalid port") from exc
    try:
        idna_host = host if _is_ip_literal(host) else host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeURLError("Invalid host name") from exc
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return scheme, idna_host, port, path


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def resolve_public_target(url: str, resolver: Resolver | None = None) -> PublicTarget:
    scheme, host, port, path = parse_http_url(url)
    if port not in ALLOWED_PORTS:
        raise UnsafeURLError("Only the default HTTP(S) ports are allowed")
    if host in BLOCKED_HOSTS or host.endswith(BLOCKED_HOST_SUFFIXES):
        raise UnsafeURLError("Internal host names are not allowed")
    # Reject decimal / hex / octal integer host forms such as http://2130706433/
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]+|[0-7.]+", host) and not _is_ip_literal(host):
        raise UnsafeURLError("Numeric host names are not allowed")
    effective_port = port or (443 if scheme == "https" else 80)
    if _is_ip_literal(host):
        addresses = [host]
    else:
        try:
            addresses = (resolver or default_resolver)(host, effective_port)
        except (OSError, UnicodeError) as exc:
            raise UnsafeURLError("Host name could not be resolved") from exc
    if not addresses:
        raise UnsafeURLError("Host name could not be resolved")
    for address in addresses:
        if not is_public_ip(address):
            raise UnsafeURLError("URL resolves to a non-public network address")
    return PublicTarget(
        url=url,
        scheme=scheme,
        host=host,
        port=effective_port,
        path_and_query=path,
        ip=addresses[0],
    )


def is_safe_display_url(url: str) -> bool:
    """True for http(s) URLs safe to render as links (no javascript:, data:, credentials)."""
    try:
        parse_http_url(url)
    except UnsafeURLError:
        return False
    return True


def normalize_url(url: str) -> str:
    """Canonical form used for duplicate detection.

    Lower-cases scheme/host, removes ``www.``, default ports, fragments,
    tracking parameters and trailing slashes, and sorts the query string.
    """
    scheme, host, port, _ = parse_http_url(url)
    parts = urlsplit(url.strip())
    if host.startswith("www."):
        host = host[4:]
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)
    ]
    query = urlencode(sorted(query_pairs))
    return urlunsplit(("https" if scheme in ("http", "https") else scheme, netloc, path, query, ""))


def domain_of(url: str) -> str:
    try:
        _, host, _, _ = parse_http_url(url)
    except UnsafeURLError:
        return ""
    return host[4:] if host.startswith("www.") else host
