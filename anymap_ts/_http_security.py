"""Shared HTTP, URL, and loopback security validation utilities."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
from collections.abc import Callable
from typing import Any
from urllib.request import HTTPRedirectHandler, Request, build_opener

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_MAX_RESPONSE_BYTES: int = 50 * 1024 * 1024  # 50 MiB


def is_loopback_host(host: str) -> bool:
    """Return True if ``host`` names a loopback interface (127.0.0.1, localhost, ::1)."""
    if not isinstance(host, str):
        return False
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    return cleaned in LOOPBACK_HOSTS


def validate_loopback_host_header(host_header: str | None) -> bool:
    """Return True if an HTTP ``Host`` header is present and strictly targets loopback."""
    if not host_header or not isinstance(host_header, str):
        return False
    raw = host_header.strip()
    if not raw or any(ch in raw for ch in (" ", "\t", "\r", "\n", "@", "/", "\\")):
        return False
    try:
        parsed = urllib.parse.urlsplit(f"http://{raw}")
        _ = parsed.port
    except ValueError:
        return False
    if (
        parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return False
    host = (parsed.hostname or "").lower()
    return host in LOOPBACK_HOSTS


def validate_loopback_origin(origin: str | None) -> bool:
    """Return True if an HTTP ``Origin`` header uses http(s) and a loopback host."""
    if not origin or not isinstance(origin, str):
        return False
    raw = origin.strip()
    if not raw or any(ch in raw for ch in (" ", "\t", "\r", "\n")):
        return False
    try:
        parsed = urllib.parse.urlsplit(raw)
        _ = parsed.port
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if (
        parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return False
    host = (parsed.hostname or "").lower()
    return host in LOOPBACK_HOSTS


def validate_http_url_scheme(url: str) -> str:
    """Ensure ``url`` uses an ``http://`` or ``https://`` scheme with a host."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("URL must be a non-empty string.")
    cleaned = url.strip()
    try:
        parsed = urllib.parse.urlsplit(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid URL {url!r}: {exc}") from exc
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(
            f"Unsupported URL scheme {scheme!r}; only 'http' and 'https' are allowed."
        )
    if not (parsed.hostname or "").strip():
        raise ValueError(f"URL {url!r} must include a valid host.")
    return cleaned


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only if ``ip`` (including any IPv4-mapped IPv6 address) is globally routable."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_ip(ip.ipv4_mapped)
    if not ip.is_global:
        return False
    if (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return True


def validate_public_http_url(url: str, *, require_dns: bool = True) -> str:
    """Validate that ``url`` is an ``http(s)`` URL targeting a public network host.

    Rejects non-HTTP(S) schemes, loopback/local/internal/metadata hostnames,
    non-global IP literals (including IPv4-mapped IPv6 addresses), and hosts
    whose DNS records resolve to non-public IPs. When ``require_dns`` is True
    (default), DNS resolution errors fail closed.

    Known limitation: DNS resolution is performed before the caller opens its
    network connection (for example via ``urllib`` or Chromium), so a classic
    DNS-rebinding TOCTOU window remains if an attacker-controlled authoritative
    resolver returns a public IP on this check and a private IP on the
    subsequent connection.
    """
    cleaned = validate_http_url_scheme(url)
    parsed = urllib.parse.urlsplit(cleaned)
    host = (parsed.hostname or "").strip().lower()
    norm_host = host.rstrip(".")
    if (
        norm_host in LOOPBACK_HOSTS
        or norm_host == "metadata.google.internal"
        or norm_host.endswith(".local")
        or norm_host.endswith(".internal")
        or norm_host.endswith(".localhost")
    ):
        raise ValueError(
            f"Remote URL host {host!r} targets a loopback or internal address and is not allowed."
        )
    try:
        ip = ipaddress.ip_address(norm_host)
    except ValueError:
        ip = None

    if ip is not None:
        if not _is_public_ip(ip):
            raise ValueError(
                f"Remote URL IP {host!r} targets a private or non-public network and is not allowed."
            )
        return cleaned

    try:
        infos = socket.getaddrinfo(norm_host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        if require_dns:
            raise ValueError(
                f"Remote URL host {host!r} could not be resolved in DNS and is not allowed."
            ) from exc
        return cleaned

    if not infos and require_dns:
        raise ValueError(
            f"Remote URL host {host!r} returned no DNS addresses and is not allowed."
        )

    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if not _is_public_ip(resolved_ip):
            raise ValueError(
                f"Remote URL host {host!r} resolves to non-public IP {addr!r} and is not allowed."
            )
    return cleaned


class _ValidatingRedirectHandler(HTTPRedirectHandler):
    """Redirect handler that validates every redirect destination URL."""

    def __init__(self, validator: Callable[[str], str]) -> None:
        super().__init__()
        self._validator = validator

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        self._validator(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_validated_url(
    url_or_req: str | Request,
    *,
    timeout: float = 30.0,
    validator: Callable[[str], str] | None = None,
) -> Any:
    """Open an HTTP(S) URL or Request while validating both initial and redirect targets.

    Known limitation: ``urllib`` resolves hostnames independently when opening
    the socket, so passing ``validate_public_http_url`` as ``validator`` does
    not eliminate a DNS-rebinding TOCTOU window between validation and connect.
    """

    def _effective_validator(target_url: str) -> str:
        cleaned = validate_http_url_scheme(target_url)
        if validator is not None:
            return validator(cleaned)
        return cleaned

    target = url_or_req.full_url if isinstance(url_or_req, Request) else str(url_or_req)
    _effective_validator(target)
    opener = build_opener(_ValidatingRedirectHandler(_effective_validator))
    return opener.open(url_or_req, timeout=timeout)


def read_response_bounded(
    resp: Any,
    max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    *,
    chunk_size: int = 65536,
) -> bytes:
    """Read bytes from an HTTP response object while enforcing a hard size cap."""
    if max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer.")

    headers = getattr(resp, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        cl_raw = headers.get("Content-Length")
        if cl_raw is not None:
            try:
                content_length = int(str(cl_raw).strip())
            except ValueError:
                content_length = -1
            if content_length > max_bytes:
                raise ValueError(
                    f"Remote response Content-Length ({content_length} bytes) exceeds "
                    f"maximum allowed size of {max_bytes} bytes."
                )

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(
                f"Remote response exceeded maximum allowed size of {max_bytes} bytes."
            )
        chunks.append(chunk)
    return b"".join(chunks)


__all__ = [
    "DEFAULT_MAX_RESPONSE_BYTES",
    "LOOPBACK_HOSTS",
    "_ValidatingRedirectHandler",
    "is_loopback_host",
    "open_validated_url",
    "read_response_bounded",
    "validate_http_url_scheme",
    "validate_loopback_host_header",
    "validate_loopback_origin",
    "validate_public_http_url",
]
