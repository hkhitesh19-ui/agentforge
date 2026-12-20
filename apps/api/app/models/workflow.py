from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from agentforge_schema import WORKFLOW_SCHEMA_VERSION
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Workflow(Base):
    """A saved workflow draft plus a pointer to the currently published version."""

    __tablename__ = "workflows"
    __table_args__ = (CheckConstraint("jsonb_typeof(graph) = 'object'", name="graph_is_object"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    schema_version: Mapped[str] = mapped_column(
        String(16), nullable=False, default=WORKFLOW_SCHEMA_VERSION, server_default="1"
    )
    graph: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_versions.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
