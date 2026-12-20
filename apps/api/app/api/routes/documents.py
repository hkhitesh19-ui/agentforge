"""Document ingestion and pgvector retrieval."""

from __future__ import annotations

import uuid

from agentforge_engine.documents import search_documents
from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from app.api.deps import SessionDep
from app.api.models import (
    DocumentCreateRequest,
    DocumentSearchHit,
    DocumentSearchRequest,
    DocumentSearchResponse,
    DocumentSummary,
)
from app.models.document import Document, DocumentChunk
from app.services.documents import ingest_document

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


@router.post("", response_model=DocumentSummary, status_code=201)
async def create_document(
    request: DocumentCreateRequest,
    session: SessionDep,
) -> DocumentSummary:
    document = await ingest_document(session, title=request.title, content=request.content)
    chunk_count = await session.scalar(
        select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == document.id)
    )
    return DocumentSummary(
        id=str(document.id),
        title=document.title,
        chunk_count=int(chunk_count or 0),
        created_at=document.created_at,
    )


@router.get("", response_model=list[DocumentSummary])
async def list_documents(session: SessionDep) -> list[DocumentSummary]:
    rows = (
        await session.execute(
            select(Document, func.count(DocumentChunk.id))
            .outerjoin(DocumentChunk, DocumentChunk.document_id == Document.id)
            .group_by(Document.id)
            .order_by(Document.created_at.desc())
            .limit(50)
        )
    ).all()
    return [
        DocumentSummary(
            id=str(document.id),
            title=document.title,
            chunk_count=int(count),
            created_at=document.created_at,
        )
        for document, count in rows
    ]


@router.post("/search", response_model=DocumentSearchResponse)
async def search(
    request: DocumentSearchRequest,
    session: SessionDep,
) -> DocumentSearchResponse:
    results = await search_documents(session, request.query, request.limit)
    return DocumentSearchResponse(
        query=request.query,
        results=[DocumentSearchHit.model_validate(hit) for hit in results],
    )


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: str, session: SessionDep) -> None:
    try:
        identifier = uuid.UUID(document_id)
    except ValueError as exc:
        raise _document_not_found() from exc
    document = await session.get(Document, identifier)
    if document is None:
        raise _document_not_found()
    await session.delete(document)
    await session.commit()


def _document_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "DOCUMENT_NOT_FOUND", "message": "Document not found"},
    )
