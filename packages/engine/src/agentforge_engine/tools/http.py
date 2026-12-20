"""Outbound HTTP tool with SSRF protections.

Rejected before any socket is opened: non-HTTP schemes, credentials in the URL,
loopback/private/link-local/reserved addresses (including IPv6 and IPv4-mapped
addresses), metadata hostnames, and auth-bearing headers. Redirects are not
followed, and responses are size-capped.

Residual risk: the host is resolved, checked, then resolved again by httpx, so a
DNS-rebinding attacker could answer differently the second time. Set
`HTTP_TOOL_ALLOWED_HOSTS` to an explicit allowlist to remove that gap.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError

MAX_RESPONSE_BYTES = 64 * 1024
MAX_BODY_CHARS = 20_000
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
}
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")
FORBIDDEN_HEADERS = {
    "authorization",
    "cookie",
    "proxy-authorization",
    "x-api-key",
    "x-auth-token",
}

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]


class UnsafeUrl(ToolError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"URL rejected: {reason}", code="SSRF_BLOCKED")


def _allowed_hosts() -> set[str]:
    raw = os.environ.get("HTTP_TOOL_ALLOWED_HOSTS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


async def _default_resolver(host: str, port: int) -> Sequence[str]:
    def lookup() -> list[str]:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return [str(info[4][0]) for info in infos]

    return await asyncio.to_thread(lookup)


def _ensure_public(address: str) -> None:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError as exc:
        raise UnsafeUrl("host did not resolve to an IP address") from exc
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        parsed = mapped
    if not parsed.is_global:
        raise UnsafeUrl("target address is not public")


async def ensure_public_url(url: str, *, resolver: Resolver | None = None) -> str:
    if len(url) > 2048:
        raise UnsafeUrl("URL is too long")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeUrl("only http and https are allowed")
    if parts.username or parts.password:
        raise UnsafeUrl("credentials in the URL are not allowed")
    hostname = (parts.hostname or "").rstrip(".").lower()
    if not hostname:
        raise UnsafeUrl("URL has no host")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(BLOCKED_SUFFIXES):
        raise UnsafeUrl("host is not allowed")

    allowlist = _allowed_hosts()
    if allowlist and hostname not in allowlist:
        raise UnsafeUrl("host is not in HTTP_TOOL_ALLOWED_HOSTS")

    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeUrl("URL has an invalid port") from exc

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        addresses = await (resolver or _default_resolver)(hostname, port)
    else:
        addresses = [str(literal)]

    if not addresses:
        raise UnsafeUrl("host did not resolve")
    for address in addresses:
        _ensure_public(address)
    return url


class HttpRequestInput(ToolInput):
    url: str = Field(min_length=1, max_length=2048)
    method: Literal["GET", "POST"] = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = Field(default=None, max_length=10_000)
    timeout_ms: int = Field(default=5_000, ge=100, le=10_000)

    @field_validator("headers")
    @classmethod
    def _check_headers(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 10:
            raise ValueError("at most 10 headers are allowed")
        for name, header_value in value.items():
            lowered = name.lower()
            if lowered in FORBIDDEN_HEADERS:
                raise ValueError(f"header {lowered} is not allowed; use a configured integration")
            if len(name) > 64 or len(header_value) > 512:
                raise ValueError("header name or value is too long")
        return value


class HttpRequestTool:
    name = "http.request"
    description = (
        "Fetch a public HTTP or HTTPS URL. Private addresses, credentials in URLs, "
        "auth headers and redirects are rejected. The response body is capped."
    )
    consequential = False
    safety = (
        "Outbound network. Public addresses only (SSRF-protected), no redirects, "
        "64 KB response cap, 10 s timeout."
    )
    args_model: type[BaseModel] = HttpRequestInput

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, HttpRequestInput)
        url = await ensure_public_url(arguments.url, resolver=self._resolver)
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=arguments.timeout_ms / 1000,
                follow_redirects=False,
            ) as client:
                response = await client.request(
                    arguments.method,
                    url,
                    headers=arguments.headers,
                    content=arguments.body,
                )
        except httpx.TimeoutException as exc:
            raise ToolError("The request timed out.", code="HTTP_TIMEOUT") from exc
        except httpx.HTTPError as exc:
            raise ToolError(
                f"The request failed with {type(exc).__name__}.", code="HTTP_ERROR"
            ) from exc

        content = response.content[:MAX_RESPONSE_BYTES]
        return {
            "status": response.status_code,
            "contentType": response.headers.get("content-type"),
            "truncated": len(response.content) > MAX_RESPONSE_BYTES,
            "body": content.decode("utf-8", errors="replace")[:MAX_BODY_CHARS],
        }
