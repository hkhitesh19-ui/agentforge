"""Version creation and graph comparison.

A published version is a frozen snapshot. Publishing the same draft twice reuses
the existing version instead of growing history with identical entries.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.version import WorkflowVersion
from app.models.workflow import Workflow

GRAPH_FIELDS = ("nodes", "edges")


def canonical(graph: dict[str, Any]) -> str:
    return json.dumps(graph, sort_keys=True, separators=(",", ":"), default=str)


async def latest_version(session: AsyncSession, workflow_id: uuid.UUID) -> WorkflowVersion | None:
    return (
        await session.execute(
            select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id == workflow_id)
            .order_by(WorkflowVersion.version_number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def version_by_number(
    session: AsyncSession, workflow_id: uuid.UUID, version_number: int
) -> WorkflowVersion | None:
    return (
        await session.execute(
            select(WorkflowVersion).where(
                WorkflowVersion.workflow_id == workflow_id,
                WorkflowVersion.version_number == version_number,
            )
        )
    ).scalar_one_or_none()


async def publish(session: AsyncSession, workflow: Workflow) -> tuple[WorkflowVersion, bool]:
    latest = await latest_version(session, workflow.id)
    if latest is not None and canonical(latest.graph) == canonical(workflow.graph):
        workflow.published_version_id = latest.id
        await session.commit()
        return latest, False

    version = WorkflowVersion(
        workflow_id=workflow.id,
        version_number=(latest.version_number + 1) if latest else 1,
        graph=workflow.graph,
    )
    session.add(version)
    await session.flush()
    workflow.published_version_id = version.id
    await session.commit()
    await session.refresh(version)
    return version, True


def diff_graphs(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_nodes = {
        str(node.get("id")): node for node in before.get("nodes", []) if isinstance(node, dict)
    }
    after_nodes = {
        str(node.get("id")): node for node in after.get("nodes", []) if isinstance(node, dict)
    }
    before_edges = {
        str(edge.get("id")): edge for edge in before.get("edges", []) if isinstance(edge, dict)
    }
    after_edges = {
        str(edge.get("id")): edge for edge in after.get("edges", []) if isinstance(edge, dict)
    }

    changed = []
    for node_id in sorted(before_nodes.keys() & after_nodes.keys()):
        fields = [
            field
            for field in ("type", "label", "config")
            if before_nodes[node_id].get(field) != after_nodes[node_id].get(field)
        ]
        if fields:
            changed.append({"id": node_id, "fields": fields})

    setting_keys = (set(before) | set(after)) - set(GRAPH_FIELDS)
    settings = [
        {"key": key, "before": before.get(key), "after": after.get(key)}
        for key in sorted(setting_keys)
        if before.get(key) != after.get(key)
    ]

    return {
        "nodes_added": sorted(after_nodes.keys() - before_nodes.keys()),
        "nodes_removed": sorted(before_nodes.keys() - after_nodes.keys()),
        "nodes_changed": changed,
        "edges_added": sorted(after_edges.keys() - before_edges.keys()),
        "edges_removed": sorted(before_edges.keys() - after_edges.keys()),
        "settings_changed": settings,
    }
