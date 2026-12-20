"""A small stand-in for a shop's order API.

It exists so the shop order assistant can call a real HTTP service instead of a
fixture, and so the handoff path writes a real ticket. It is deliberately
minimal: SQLite storage, bearer auth, two resources. It is not a production
order system.

Auth fails closed: if `ORDER_API_TOKEN` is empty the service refuses every
request instead of running open.
"""

from __future__ import annotations

import hmac
import os
import secrets
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

DEFAULT_DB_PATH = "/app/data/orders.db"

SEED_ORDERS: tuple[tuple[str, str, str, str, str], ...] = (
    ("1001", "shipped", "BlueDart", "BD-4471-8821", "2026-12-22"),
    ("1002", "processing", "", "", "2026-12-27"),
    ("1003", "delivered", "Delhivery", "DL-9920-1145", "2026-12-16"),
)


class HandoffRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    reason: str = Field(default="unresolved", min_length=1, max_length=200)
    orderId: str | None = Field(default=None, max_length=64)


class OrderResponse(BaseModel):
    orderId: str
    status: str
    carrier: str
    tracking: str
    eta: str


class HandoffResponse(BaseModel):
    ticketId: str
    queue: str
    question: str
    reason: str
    orderId: str | None
    createdAt: str


def _db_path() -> str:
    return os.environ.get("ORDER_DB_PATH", DEFAULT_DB_PATH)


def _connect() -> sqlite3.Connection:
    path = _db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with closing(_connect()) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                carrier TEXT NOT NULL,
                tracking TEXT NOT NULL,
                eta TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS handoffs (
                ticket_id TEXT PRIMARY KEY,
                question TEXT NOT NULL,
                reason TEXT NOT NULL,
                order_id TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        for order_id, order_status, carrier, tracking, eta in SEED_ORDERS:
            connection.execute(
                "INSERT OR IGNORE INTO orders VALUES (?, ?, ?, ?, ?)",
                (order_id, order_status, carrier, tracking, eta),
            )


def _expected_token() -> str:
    return os.environ.get("ORDER_API_TOKEN", "")


def require_token(
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    expected = _expected_token()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ORDER_API_TOKEN is not configured",
        )
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="AgentForge order service", version="0.1.0", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"status": "ok", "auth": "configured" if _expected_token() else "missing"}


@app.get("/orders/{order_id}", response_model=OrderResponse, dependencies=[Depends(require_token)])
def get_order(order_id: str) -> OrderResponse:
    with closing(_connect()) as connection:
        row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return OrderResponse(
        orderId=row["order_id"],
        status=row["status"],
        carrier=row["carrier"],
        tracking=row["tracking"],
        eta=row["eta"],
    )


@app.post(
    "/handoffs",
    response_model=HandoffResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_token)],
)
def create_handoff(payload: HandoffRequest) -> HandoffResponse:
    ticket_id = f"HND-{secrets.token_hex(3).upper()}"
    created_at = datetime.now(UTC).isoformat()
    with closing(_connect()) as connection, connection:
        connection.execute(
            "INSERT INTO handoffs VALUES (?, ?, ?, ?, ?)",
            (ticket_id, payload.question, payload.reason, payload.orderId, created_at),
        )
    return HandoffResponse(
        ticketId=ticket_id,
        queue="support",
        question=payload.question,
        reason=payload.reason,
        orderId=payload.orderId,
        createdAt=created_at,
    )


@app.get("/handoffs", dependencies=[Depends(require_token)])
def list_handoffs() -> list[HandoffResponse]:
    with closing(_connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM handoffs ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
    return [
        HandoffResponse(
            ticketId=row["ticket_id"],
            queue="support",
            question=row["question"],
            reason=row["reason"],
            orderId=row["order_id"],
            createdAt=row["created_at"],
        )
        for row in rows
    ]
