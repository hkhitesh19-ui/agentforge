"""Chunking, deterministic embeddings and pgvector retrieval.

The embedding is a local, deterministic lexical hashing model. It is good enough
to test ingestion and retrieval offline and to make the demo work without keys,
but it is not a semantic embedding model. A provider adapter can replace
`embed_text` later without changing the storage or search contract; the column
dimension is the only coupling.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

EMBEDDING_DIMENSIONS = 256
DEFAULT_CHUNK_SIZE = 400
DEFAULT_CHUNK_OVERLAP = 80

_TOKEN_RE = re.compile(r"[a-z0-9]+")
SearchCallable = Callable[[str, int], Awaitable[list[dict[str, Any]]]]


def chunk_text(
    text_value: str,
    *,
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("size must be positive and overlap must be smaller than size")
    normalized = " ".join(text_value.split())
    if not normalized:
        return []

    chunks: list[str] = []
    start = 0
    length = len(normalized)
    while start < length:
        end = min(start + size, length)
        if end < length:
            boundary = normalized.rfind(". ", start + size // 2, end)
            if boundary == -1:
                boundary = normalized.rfind(" ", start + size // 2, end)
            if boundary != -1:
                end = boundary + 1
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return chunks


def embed_text(text_value: str, *, dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    vector = [0.0] * dimensions
    tokens = _TOKEN_RE.findall(text_value.lower())

    def add(token: str, weight: float) -> None:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest, "big") % dimensions
        vector[index] += weight if digest[0] % 2 == 0 else -weight

    for token in tokens:
        add(token, 1.0)
    for first, second in zip(tokens, tokens[1:], strict=False):
        add(f"{first} {second}", 1.5)

    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in values) + "]"


async def search_documents(
    session: AsyncSession, query: str, limit: int = 5
) -> list[dict[str, Any]]:
    statement = text(
        """
        SELECT c.id::text AS chunk_id,
               d.id::text AS document_id,
               d.title,
               c.chunk_index,
               c.content,
               (1 - (c.embedding <=> CAST(:vector AS vector))) AS score
        FROM document_chunks AS c
        JOIN documents AS d ON d.id = c.document_id
        ORDER BY c.embedding <=> CAST(:vector AS vector)
        LIMIT :limit
        """
    )
    rows = (
        await session.execute(
            statement,
            {"vector": vector_literal(embed_text(query)), "limit": limit},
        )
    ).mappings()
    return [dict(row) for row in rows]


def make_document_search(
    session_factory: async_sessionmaker[AsyncSession],
) -> SearchCallable:
    async def search(query: str, limit: int) -> list[dict[str, Any]]:
        async with session_factory() as session:
            return await search_documents(session, query, limit)

    return search
