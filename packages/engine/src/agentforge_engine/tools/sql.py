"""Read-only SQL tool over a local demo dataset.

Defence in depth: the statement is checked (single SELECT/WITH, no comments, no
write keywords), the connection is opened read-only, and SQLite runs with
`query_only`. Row and time limits bound the work. This tool is for the local
sales demo dataset; it is not a gateway to production databases.
"""

from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError

MAX_SQL_LENGTH = 2_000
QUERY_TIME_BUDGET_SECONDS = 3.0
DEFAULT_DB_PATH = "/tmp/agentforge/demo_sales.db"

FORBIDDEN_KEYWORDS = (
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "replace",
    "truncate",
    "attach",
    "detach",
    "pragma",
    "vacuum",
    "reindex",
    "grant",
    "revoke",
    "copy",
    "merge",
    "into",
)

DEMO_ROWS: tuple[tuple[str, str, int, float, str], ...] = (
    ("Widget", "EU", 120, 2400.0, "2026-01-15"),
    ("Widget", "US", 90, 1800.0, "2026-01-15"),
    ("Gadget", "EU", 40, 3200.0, "2026-01-20"),
    ("Gadget", "US", 55, 4400.0, "2026-01-20"),
    ("Gizmo", "EU", 15, 1500.0, "2026-02-02"),
    ("Gizmo", "US", 25, 2500.0, "2026-02-02"),
)


def ensure_demo_sales_db(path: str = DEFAULT_DB_PATH) -> str:
    """Create the local demo dataset once, atomically."""
    target = Path(path)
    if target.exists():
        return str(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    connection = sqlite3.connect(temporary)
    try:
        connection.execute(
            "CREATE TABLE sales ("
            "product TEXT NOT NULL, region TEXT NOT NULL, units INTEGER NOT NULL, "
            "revenue REAL NOT NULL, sold_on TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO sales (product, region, units, revenue, sold_on) VALUES (?, ?, ?, ?, ?)",
            DEMO_ROWS,
        )
        connection.commit()
    finally:
        connection.close()
    os.replace(temporary, target)
    return str(target)


def validate_readonly_sql(sql: str) -> str:
    stripped = sql.strip()
    if not stripped:
        raise ToolError("The query is empty.", code="SQL_EMPTY")
    if len(stripped) > MAX_SQL_LENGTH:
        raise ToolError("The query is too long.", code="SQL_TOO_LONG")
    if ";" in stripped.rstrip(";"):
        raise ToolError("Only one statement is allowed.", code="SQL_MULTIPLE_STATEMENTS")
    stripped = stripped.rstrip(";").strip()
    if "--" in stripped or "/*" in stripped:
        raise ToolError("SQL comments are not allowed.", code="SQL_COMMENTS_NOT_ALLOWED")

    lowered = stripped.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ToolError("Only SELECT or WITH queries are allowed.", code="SQL_NOT_READONLY")

    without_literals = re.sub(r"'(?:[^']|'')*'", "''", lowered)
    for keyword in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{keyword}\b", without_literals):
            raise ToolError(
                f"The query contains a forbidden keyword: {keyword}.",
                code="SQL_FORBIDDEN_KEYWORD",
            )
    return stripped


def _execute(path: str, sql: str, limit: int) -> tuple[list[str], list[tuple[Any, ...]], bool]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
    try:
        connection.execute("PRAGMA query_only = ON")
        deadline = time.monotonic() + QUERY_TIME_BUDGET_SECONDS

        def abort_when_over_budget() -> int:
            return 1 if time.monotonic() > deadline else 0

        connection.set_progress_handler(abort_when_over_budget, 10_000)
        cursor = connection.execute(sql)
        columns = [str(column[0]) for column in cursor.description or []]
        fetched = cursor.fetchmany(limit + 1)
        return columns, fetched[:limit], len(fetched) > limit
    finally:
        connection.close()


class SqlQueryInput(ToolInput):
    query: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)
    max_rows: int = Field(default=50, ge=1, le=200)


class ReadOnlySqlTool:
    name = "sql.query_readonly"
    description = (
        "Run one read-only SELECT against the local demo sales table "
        "(columns: product, region, units, revenue, sold_on)."
    )
    consequential = False
    safety = (
        "Read-only SQL on a local SQLite demo dataset. Single statement only, "
        "write keywords rejected, query_only enforced, row and time limits."
    )
    args_model: type[BaseModel] = SqlQueryInput

    def __init__(self, db_path: str | None = None) -> None:
        self._path = ensure_demo_sales_db(db_path or DEFAULT_DB_PATH)

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, SqlQueryInput)
        sql = validate_readonly_sql(arguments.query)
        try:
            columns, rows, truncated = await asyncio.to_thread(
                _execute, self._path, sql, arguments.max_rows
            )
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if "interrupted" in message:
                raise ToolError("The query exceeded its time budget.", code="SQL_TIMEOUT") from exc
            if "no such table" in message or "no such column" in message:
                raise ToolError(
                    "The query references an unknown table or column.",
                    code="SQL_UNKNOWN_RESOURCE",
                ) from exc
            raise ToolError("The query failed.", code="SQL_ERROR") from exc
        except sqlite3.Error as exc:
            raise ToolError("The query failed.", code="SQL_ERROR") from exc

        return {
            "columns": columns,
            "rows": [list(row) for row in rows],
            "rowCount": len(rows),
            "truncated": truncated,
        }
