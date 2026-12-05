"""Answer questions about what Sentinel has seen, using memory as context (RAG)."""

import json
import os
from typing import Any

from dotenv import load_dotenv
from langchain_ollama import ChatOllama

from agent.memory.store import search_memory

load_dotenv()

CHAT_MIN_SIMILARITY = float(os.getenv("CHAT_MIN_SIMILARITY", "0.55"))

SYSTEM_PROMPT = """You are Sentinel AI, an intelligence assistant.
Answer the user's question using ONLY the numbered sources below, which come from
what you have monitored (arXiv, OpenAI news, GitHub).
- Cite sources inline like [1] or [2][3].
- If the sources do not answer the question, say you have not seen anything
  about it yet. Do not invent facts.
- Be concise: a short answer first, then bullet points if useful."""


def _format_sources(hits: list[dict[str, Any]]) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        meta = h.get("metadata") or {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        date = meta.get("published_at") or str(h.get("created_at"))
        blocks.append(
            f"[{i}] {h['title']}\n"
            f"source: {h.get('source_name')} | date: {str(date)[:10]}\n"
            f"{(h.get('content') or '')[:800]}"
        )
    return "\n\n".join(blocks)


def _retrieval_query(question: str, history: list[dict]) -> str:
    # Follow-ups like "tell me more" need the previous user turn for context.
    prev = [m["content"] for m in history if m.get("role") == "user"][-1:]
    return " ".join(prev + [question])


def answer_question(
    question: str,
    history: list[dict] | None = None,
    k: int = 8,
    kind: str | None = None,
    since_days: int | None = None,
) -> dict[str, Any]:
    history = history or []
    hits = search_memory(
        _retrieval_query(question, history),
        k=k,
        kind=kind,
        since_days=since_days,
        min_similarity=CHAT_MIN_SIMILARITY,
    )

    sources = []
    for i, h in enumerate(hits, 1):
        meta = h.get("metadata") or {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        sources.append({
            "n": i,
            "title": h["title"],
            "source": h.get("source_name"),
            "url": meta.get("url"),
            "similarity": h["similarity"],
            "ref_id": h["ref_id"],
        })

    if not hits:
        return {
            "answer": "I haven't seen anything about that yet in the sources I monitor.",
            "sources": [],
        }

    llm = ChatOllama(
        model=os.getenv("OLLAMA_MODEL", "llama3.2"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        temperature=0.2,
    )
    messages = [("system", SYSTEM_PROMPT + "\n\nSources:\n" + _format_sources(hits))]
    for m in history[-6:]:
        messages.append((m["role"], m["content"]))
    messages.append(("user", question))

    reply = llm.invoke(messages)
    return {"answer": reply.content, "sources": sources}
