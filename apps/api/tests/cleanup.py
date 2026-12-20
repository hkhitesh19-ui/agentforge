"""Delete only rows a test created, so running tests never wipes local data."""

from __future__ import annotations

from sqlalchemy import text

from app.db.session import SessionFactory


async def snapshot_ids(table: str) -> set[str]:
    async with SessionFactory() as session:
        rows = await session.execute(text(f"SELECT id::text FROM {table}"))
        return {str(row[0]) for row in rows}


async def delete_new_rows(table: str, before: set[str]) -> None:
    async with SessionFactory() as session:
        if before:
            await session.execute(
                text(f"DELETE FROM {table} WHERE id::text <> ALL(CAST(:ids AS text[]))"),
                {"ids": sorted(before)},
            )
        else:
            await session.execute(text(f"DELETE FROM {table}"))
        await session.commit()
