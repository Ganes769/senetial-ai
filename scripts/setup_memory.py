"""One-time setup for agent memory: pgvector extension, table, index, backfill.

Safe to re-run. Usage (from project root):
    python scripts/setup_memory.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from agent.memory.embeddings import EMBED_DIM  # noqa: E402
from agent.memory.store import add_memories  # noqa: E402
from app.database import engine  # noqa: E402

DDL = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    f"""
    CREATE TABLE IF NOT EXISTS memory_items (
        id          BIGSERIAL PRIMARY KEY,
        kind        TEXT NOT NULL,          -- discovery | github_finding | fact
        ref_id      TEXT NOT NULL,
        source_name TEXT,
        title       TEXT,
        content     TEXT,
        metadata    JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        embedding   vector({EMBED_DIM}) NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (kind, ref_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS memory_items_embedding_hnsw "
    "ON memory_items USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX IF NOT EXISTS memory_items_kind_created "
    "ON memory_items (kind, created_at DESC)",
]


def backfill_discoveries(batch_size: int = 32) -> int:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT d.document_external_id, d.source_name, d.title, d.summary,
                       d.category, d.importance, d.url, d.published_at
                FROM discoveries d
                WHERE NOT EXISTS (
                    SELECT 1 FROM memory_items m
                    WHERE m.kind = 'discovery' AND m.ref_id = d.document_external_id
                )
                """
            )
        ).mappings().all()

    total = 0
    for i in range(0, len(rows), batch_size):
        batch = [
            {
                "kind": "discovery",
                "ref_id": r["document_external_id"],
                "source_name": r["source_name"],
                "title": r["title"],
                "content": r["summary"],
                "metadata": {
                    "category": r["category"],
                    "importance": r["importance"],
                    "url": r["url"],
                    "published_at": r["published_at"],
                },
            }
            for r in rows[i : i + batch_size]
        ]
        total += add_memories(batch)
        print(f"  backfilled {total}/{len(rows)}")
    return total


if __name__ == "__main__":
    with engine.begin() as conn:
        for stmt in DDL:
            conn.execute(text(stmt))
    print("memory_items table ready")
    print(f"backfill done: {backfill_discoveries()} discoveries added to memory")
