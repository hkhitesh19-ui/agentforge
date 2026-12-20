"""Use-case templates.

The catalogue lives in the engine package so the API, tests and any future CLI
read the same graphs. Importing a template only creates a draft; publishing and
running stay explicit actions.
"""

from __future__ import annotations

from agentforge_engine.templates import TEMPLATES, template_by_id
from fastapi import APIRouter, HTTPException

from app.api.deps import SessionDep
from app.api.models import ImportTemplateRequest, ImportTemplateResponse, TemplateResponse
from app.models.workflow import Workflow

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])


@router.get("", response_model=list[TemplateResponse])
async def list_templates() -> list[TemplateResponse]:
    return [
        TemplateResponse(
            id=template.id,
            title=template.title,
            use_case=template.use_case,
            summary=template.summary,
            status=template.status,
            requirements=list(template.requirements),
            approvals=list(template.approvals),
            graph=template.graph,
        )
        for template in TEMPLATES
    ]


@router.post("/{template_id}/import", response_model=ImportTemplateResponse, status_code=201)
async def import_template(
    template_id: str, request: ImportTemplateRequest | None, session: SessionDep
) -> ImportTemplateResponse:
    template = template_by_id(template_id)
    if template is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown template"}
        )
    name = (request.name if request else None) or template.graph["name"]
    workflow = Workflow(name=name, graph=template.graph)
    session.add(workflow)
    await session.commit()
    await session.refresh(workflow)
    return ImportTemplateResponse(id=str(workflow.id), name=workflow.name, graph=workflow.graph)
