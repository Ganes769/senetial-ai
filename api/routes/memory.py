from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from agent.memory.store import list_memories, search_memory

router = APIRouter(prefix="/api/v1/memory", tags=["Memory"])


class MemorySearchRequest(BaseModel):
    query: str = Field(min_length=1)
    k: int = Field(5, ge=1, le=50)
    kind: Optional[str] = None
    source: Optional[str] = None
    since_days: Optional[int] = Field(None, ge=1)
    min_similarity: float = Field(0.0, ge=0, le=1)


@router.get("/")
def get_memories(kind: Optional[str] = None, limit: int = Query(50, ge=1, le=200)):
    rows = list_memories(kind=kind, limit=limit)
    return {"count": len(rows), "memories": rows}


@router.post("/search")
def search(body: MemorySearchRequest):
    try:
        rows = search_memory(
            body.query,
            k=body.k,
            kind=body.kind,
            source=body.source,
            since_days=body.since_days,
            min_similarity=body.min_similarity,
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"memory search failed: {e}")
    return {"count": len(rows), "results": rows}
