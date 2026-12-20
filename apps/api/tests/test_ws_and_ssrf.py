from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.routes import runs as runs_route
from app.main import app


class _FakeStore:
    def __init__(self, events: list[tuple[str, dict[str, Any]]]) -> None:
        self._events = events

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        return {"id": run_id, "status": "running"} if run_id == "run-live" else None

    async def read_events(
        self, run_id: str, *, last_id: str = "0-0", block_ms: int = 1000
    ) -> list[tuple[str, dict[str, Any]]]:
        return [(eid, ev) for eid, ev in self._events if eid > last_id]


def test_websocket_streams_ordered_events_and_supports_reconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = [
        ("1-0", {"type": "node_start", "nodeId": "start"}),
        ("2-0", {"type": "node_end", "nodeId": "start"}),
        ("3-0", {"type": "done", "status": "succeeded"}),
    ]
    monkeypatch.setattr(runs_route, "_store", lambda: _FakeStore(events))
    client = TestClient(app)

    with client.websocket_connect("/api/v1/runs/run-live/ws") as ws:
        got = [ws.receive_json()["type"] for _ in range(3)]
    assert got == ["node_start", "node_end", "done"]

    with client.websocket_connect("/api/v1/runs/run-live/ws?lastEventId=1-0") as ws:
        resumed = [ws.receive_json()["type"] for _ in range(2)]
    assert resumed == ["node_end", "done"]


def _load_browser_sandbox_module() -> Any:
    import sys
    import types

    if "playwright.async_api" not in sys.modules:
        pw_mod = types.ModuleType("playwright")
        pw_async = types.ModuleType("playwright.async_api")
        pw_async.async_playwright = None  # type: ignore[attr-defined]
        sys.modules.setdefault("playwright", pw_mod)
        sys.modules.setdefault("playwright.async_api", pw_async)

    path = Path("/app/apps/browser-sandbox/main.py")
    if not path.exists():
        path = Path(__file__).resolve().parents[2] / "browser-sandbox" / "main.py"
    spec = importlib.util.spec_from_file_location("browser_sandbox_main", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8000",
        "http://[::1]:8000",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
    ],
)
def test_browser_sandbox_ssrf_blocks_private_and_non_http_targets(blocked_url: str) -> None:
    mod = _load_browser_sandbox_module()
    with pytest.raises(HTTPException) as exc_info:
        mod._validate_public_url(blocked_url)
    assert exc_info.value.status_code == 400


async def test_browser_sandbox_route_guard_blocks_redirect_to_metadata() -> None:
    mod = _load_browser_sandbox_module()
    aborted: list[str] = []
    continued: list[str] = []

    class _FakeRequest:
        def __init__(self, url: str) -> None:
            self.url = url

    class _FakeRoute:
        def __init__(self, url: str) -> None:
            self.request = _FakeRequest(url)

        async def abort(self, reason: str = "") -> None:
            aborted.append(reason)

        async def continue_(self) -> None:
            continued.append(self.request.url)

    await mod._guard_route(_FakeRoute("http://169.254.169.254/latest/meta-data"))
    assert aborted == ["blockedbyclient"]
    assert continued == []


async def test_live_provider_rate_limit_blocks_after_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.requests import Request as StarletteRequest

    from app.api.routes import runs as runs_route

    counts: dict[str, int] = {}

    class _FakeRedis:
        async def incr(self, key: str) -> int:
            counts[key] = counts.get(key, 0) + 1
            return counts[key]

        async def expire(self, key: str, ttl: int) -> bool:
            return True

    monkeypatch.setenv("LIVE_RUN_RATE_LIMIT_PER_HOUR", "2")
    monkeypatch.setattr(runs_route, "get_redis", lambda: _FakeRedis())
    req = StarletteRequest({"type": "http", "headers": [(b"x-forwarded-for", b"203.0.113.9")]})

    # mock provider is never rate-limited
    await runs_route._enforce_live_provider_rate_limit(req, "mock")
    await runs_route._enforce_live_provider_rate_limit(req, "openai")
    await runs_route._enforce_live_provider_rate_limit(req, "openai")
    with pytest.raises(HTTPException) as exc_info:
        await runs_route._enforce_live_provider_rate_limit(req, "openai")
    assert exc_info.value.status_code == 429
    assert exc_info.value.headers == {"Retry-After": "3600"}
