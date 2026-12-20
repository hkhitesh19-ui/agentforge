import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Workflow


async def test_workflow_round_trips_graph_json(
    db_session: AsyncSession, load_fixture: Callable[[str], Any]
) -> None:
    graph = load_fixture("valid/basic-linear.json")
    workflow = Workflow(
        name="Basic linear assistant", description="P0 persistence check", graph=graph
    )

    db_session.add(workflow)
    await db_session.commit()

    stored = await db_session.scalar(select(Workflow).where(Workflow.id == workflow.id))

    assert stored is not None
    assert stored.graph == graph
    assert stored.schema_version == "1"
    assert stored.created_at is not None
    assert stored.updated_at is not None


async def test_graph_column_rejects_non_object_json(db_session: AsyncSession) -> None:
    db_session.add(Workflow(name="Invalid graph", graph=[1, 2, 3]))

    with pytest.raises(IntegrityError):
        await db_session.commit()

    await db_session.rollback()


async def test_schema_version_default_comes_from_the_database(db_session: AsyncSession) -> None:
    workflow_id = uuid.uuid4()
    await db_session.execute(
        text("INSERT INTO workflows (id, name, graph) VALUES (:id, :name, CAST(:graph AS jsonb))"),
        {
            "id": workflow_id,
            "name": "defaults-check",
            "graph": '{"schemaVersion": "1", "nodes": [], "edges": []}',
        },
    )

    stored = await db_session.scalar(
        text("SELECT schema_version FROM workflows WHERE id = :id"), {"id": workflow_id}
    )

    assert stored == "1"
