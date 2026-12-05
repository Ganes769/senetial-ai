from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.chat import answer_question

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    question: str = Field(min_length=1)
    history: list[ChatMessage] = []
    k: int = Field(8, ge=1, le=20)
    kind: Optional[str] = None
    since_days: Optional[int] = Field(None, ge=1)


@router.post("/")
def chat(body: ChatRequest):
    try:
        return answer_question(
            body.question,
            history=[m.model_dump() for m in body.history],
            k=body.k,
            kind=body.kind,
            since_days=body.since_days,
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"chat failed: {e}")
