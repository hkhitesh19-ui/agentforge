"""Dedicated Playwright browser sandbox container (SSRF-guarded, token-protected)."""

from __future__ import annotations

import ipaddress
import os
import secrets
import socket
from urllib.parse import urlparse

from fastapi import FastAPI, Header, HTTPException
from playwright.async_api import async_playwright
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="AgentForge browser-sandbox", version="0.1.0")


class InspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2_000)
    timeoutSeconds: float = Field(default=12.0, ge=2.0, le=25.0)


class InspectResponse(BaseModel):
    url: str
    status: int
    title: str
    textExcerpt: str


def _require_token(authorization: str | None) -> None:
    expected = os.environ.get("SANDBOX_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Browser sandbox token not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    provided = authorization[7:].strip()
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _validate_public_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="Only http/https URLs are allowed")
    host = parsed.hostname
    if host.lower() in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(status_code=400, detail="Private/loopback hosts are blocked")
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise HTTPException(status_code=400, detail="Private IP targets are blocked")
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail=f"DNS resolution failed for {host}") from exc
    return raw_url


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "browser-sandbox"}


async def _guard_route(route) -> None:  # type: ignore[no-untyped-def]
    try:
        _validate_public_url(route.request.url)
    except HTTPException:
        await route.abort("blockedbyclient")
        return
    await route.continue_()


@app.post("/inspect", response_model=InspectResponse)
async def inspect_page(
    body: InspectRequest,
    authorization: str | None = Header(default=None),
) -> InspectResponse:
    _require_token(authorization)
    target = _validate_public_url(body.url)
    timeout_ms = int(body.timeoutSeconds * 1000)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.route("**/*", _guard_route)
            resp = await page.goto(target, wait_until="domcontentloaded", timeout=timeout_ms)
            status = resp.status if resp else 0
            title = (await page.title())[:300]
            text = (await page.inner_text("body"))[:3_000]
            return InspectResponse(url=page.url, status=status, title=title, textExcerpt=text)
        finally:
            await browser.close()
