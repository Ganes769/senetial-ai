"""Sentinel chat: a friendly general assistant that also knows what Sentinel
has monitored (arXiv, OpenAI news, GitHub) and cites it when relevant (RAG)."""

import json
import os
import re
from datetime import datetime
from typing import Any

from dotenv import load_dotenv
from langchain_ollama import ChatOllama

from agent.memory.github_memory import github_overview
from agent.memory.store import search_memory

load_dotenv()

CHAT_MIN_SIMILARITY = float(os.getenv("CHAT_MIN_SIMILARITY", "0.55"))

SYSTEM_PROMPT = """You are Sentinel, a friendly and helpful AI assistant.
You are warm, upbeat and to the point. Match the user's tone: casual for small talk,
precise for technical questions. Use markdown (lists, short headings, code blocks)
when it makes the answer easier to read.

You can help with anything: everyday questions, advice, cooking, travel, health
basics, writing, emails, coding, math, studying, planning the day, and so on.
For these, answer normally from your own knowledge. Do not cite sources for them.

You also monitor AI news, research papers and GitHub activity for the user.
Relevant items you have seen may appear below as numbered sources.
- When the question is about AI news, research, companies, product releases or
  the user's GitHub repos, base your answer on those sources and cite them
  inline like [1] or [2][3].
- Ignore sources that are not relevant to the question, and never cite them.
- If the user asks about recent AI news that the sources don't cover, say you
  haven't tracked that yet instead of making up recent events.
- If a request is unclear, ask a short clarifying question."""


def _now_line() -> str:
    # Lets Sentinel answer "what day is it?" and plan around today.
    now = datetime.now().astimezone()
    return f"Current date and time: {now:%A, %d %B %Y, %H:%M} ({now.tzname()})."


NO_SOURCES = "No monitored sources matched this message. Answer from general knowledge."

GITHUB_INTENT = re.compile(
    r"\b(git ?hub|repos?|repositor(y|ies)|commits?|pull requests?|prs?|issues?|"
    r"ci|builds?|workflows?|branch(es)?|merged?|releases?|my code|my projects?)\b",
    re.IGNORECASE,
)

GITHUB_RULES = """For questions about the user's own GitHub: use the live GitHub snapshot
below for lists and counts (it is exact), and the numbered sources for details of
specific commits, PRs, issues and CI failures (cite them). Don't invent repos or events."""


def _github_context(question: str, history: list[dict], hits: list[dict]) -> str | None:
    recent_user = " ".join(m["content"] for m in history[-2:] if m.get("role") == "user")
    asks_github = GITHUB_INTENT.search(f"{recent_user} {question}")
    hit_github = any((h.get("source_name") or "").startswith("github") for h in hits[:3])
    if not (asks_github or hit_github):
        return None
    try:
        return f"{GITHUB_RULES}\n\n{github_overview()}"
    except Exception:
        return None


def _meta(hit: dict[str, Any]) -> dict:
    meta = hit.get("metadata") or {}
    return json.loads(meta) if isinstance(meta, str) else meta


def _format_sources(hits: list[dict[str, Any]]) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        date = _meta(h).get("published_at") or str(h.get("created_at"))
        blocks.append(
            f"[{i}] {h['title']}\n"
            f"source: {h.get('source_name')} | date: {str(date)[:10]}\n"
            f"{(h.get('content') or '')[:800]}"
        )
    return "Sources:\n" + "\n\n".join(blocks)


def _retrieval_query(question: str, history: list[dict]) -> str:
    # Follow-ups like "tell me more" need the previous user turn for context.
    prev = [m["content"] for m in history if m.get("role") == "user"][-1:]
    return " ".join(prev + [question])


def _cited_numbers(answer: str) -> set[int]:
    return {int(n) for n in re.findall(r"\[(\d{1,2})\]", answer)}


def answer_question(
    question: str,
    history: list[dict] | None = None,
    k: int = 8,
    kind: str | None = None,
    since_days: int | None = None,
) -> dict[str, Any]:
    history = history or []

    try:
        hits = search_memory(
            _retrieval_query(question, history),
            k=k,
            kind=kind,
            since_days=since_days,
            min_similarity=CHAT_MIN_SIMILARITY,
        )
    except Exception:
        # Memory unavailable (e.g. embedding model down): still chat normally.
        hits = []

    llm = ChatOllama(
        model=os.getenv("OLLAMA_CHAT_MODEL") or os.getenv("OLLAMA_MODEL", "llama3.2"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        temperature=0.6,
    )
    context = _format_sources(hits) if hits else NO_SOURCES
    github = _github_context(question, history, hits)
    if github:
        context = f"{github}\n\n{context}"
    messages = [("system", f"{SYSTEM_PROMPT}\n\n{_now_line()}\n\n{context}")]
    for m in history[-6:]:
        messages.append((m["role"], m["content"]))
    messages.append(("user", question))

    answer = llm.invoke(messages).content

    # Only return the sources the answer actually cites.
    cited = _cited_numbers(answer)
    sources = [
        {
            "n": i,
            "title": h["title"],
            "source": h.get("source_name"),
            "url": _meta(h).get("url"),
            "similarity": h["similarity"],
            "ref_id": h["ref_id"],
        }
        for i, h in enumerate(hits, 1)
        if i in cited
    ]
    return {
        "answer": answer,
        "sources": sources,
        "mode": "memory" if sources else ("github" if github else "general"),
    }
