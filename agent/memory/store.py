"""Read/write agent memory in Postgres (pgvector).

Table is created by scripts/setup_memory.py.
"""

import json
import os
from typing import Any

from sqlalchemy import text

from agent.memory.embeddings import embed_query, embed_texts, memory_text, to_pgvector
from app.database import engine

DUP_THRESHOLD = float(os.getenv("MEMORY_DUP_THRESHOLD", "0.92"))
RELATED_MIN = float(os.getenv("MEMORY_RELATED_MIN", "0.5"))

_INSERT = text(
    """
    INSERT INTO memory_items (kind, ref_id, source_name, title, content, metadata, embedding)
    VALUES (:kind, :ref_id, :source_name, :title, :content,
            CAST(:metadata AS JSONB), CAST(:embedding AS vector))
    ON CONFLICT (kind, ref_id) DO NOTHING
    """
)


def add_memories(rows: list[dict[str, Any]]) -> int:
    """Insert memories. Each row: kind, ref_id, title, content,
    optional source_name, metadata, embedding (computed if missing)."""
    if not rows:
        return 0

    missing = [r for r in rows if not r.get("embedding")]
    if missing:
        vectors = embed_texts([memory_text(r.get("title"), r.get("content")) for r in missing])
        for r, v in zip(missing, vectors):
            r["embedding"] = v

    inserted = 0
    with engine.begin() as conn:
        for r in rows:
            result = conn.execute(
                _INSERT,
                {
                    "kind": r["kind"],
                    "ref_id": str(r["ref_id"]),
                    "source_name": r.get("source_name"),
                    "title": r.get("title"),
                    "content": r.get("content"),
                    "metadata": json.dumps(r.get("metadata") or {}, default=str),
                    "embedding": to_pgvector(r["embedding"]),
                },
            )
            inserted += result.rowcount
    return inserted


def search_memory(
    query: str | list[float],
    k: int = 5,
    kind: str | None = None,
    since_days: int | None = None,
    source: str | None = None,
    min_similarity: float = 0.0,
) -> list[dict[str, Any]]:
    """Return the k most similar memories, highest similarity first."""
    vec = embed_query(query) if isinstance(query, str) else query

    filters = ["1 - (embedding <=> CAST(:q AS vector)) >= :min_sim"]
    params: dict[str, Any] = {"q": to_pgvector(vec), "k": k, "min_sim": min_similarity}
    if kind:
        filters.append("kind = :kind")
        params["kind"] = kind
    if source:
        filters.append("source_name = :source")
        params["source"] = source
    if since_days:
        filters.append("created_at >= now() - make_interval(days => :since_days)")
        params["since_days"] = since_days

    sql = text(
        f"""
        SELECT id, kind, ref_id, source_name, title, content, metadata, created_at,
               1 - (embedding <=> CAST(:q AS vector)) AS similarity
        FROM memory_items
        WHERE {' AND '.join(filters)}
        ORDER BY embedding <=> CAST(:q AS vector)
        LIMIT :k
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, params).mappings().all()
    return [{**dict(r), "similarity": round(float(r["similarity"]), 4)} for r in rows]


def find_duplicate(vec: list[float], threshold: float = DUP_THRESHOLD) -> dict | None:
    hits = search_memory(vec, k=1, min_similarity=threshold)
    return hits[0] if hits else None


def list_memories(kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sql = (
        "SELECT id, kind, ref_id, source_name, title, content, metadata, created_at "
        "FROM memory_items "
        + ("WHERE kind = :kind " if kind else "")
        + "ORDER BY created_at DESC LIMIT :limit"
    )
    with engine.connect() as conn:
        rows = conn.execute(text(sql), {"kind": kind, "limit": limit}).mappings().all()
    return [dict(r) for r in rows]
