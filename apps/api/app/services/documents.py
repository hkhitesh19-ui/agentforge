"""Document ingestion. Chunking and embeddings live in the engine so the API and
worker share one implementation."""

from __future__ import annotations

from agentforge_engine.documents import chunk_text, embed_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentChunk


async def ingest_document(session: AsyncSession, *, title: str, content: str) -> Document:
    document = Document(title=title, content=content)
    session.add(document)
    await session.flush()

    for index, chunk in enumerate(chunk_text(content)):
        session.add(
            DocumentChunk(
                document_id=document.id,
                chunk_index=index,
                content=chunk,
                embedding=embed_text(chunk),
            )
        )

    await session.commit()
    await session.refresh(document)
    return document
