import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

ROOT = str(Path(__file__).resolve().parents[3])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from langgraph.graph import END, StateGraph
from sqlalchemy import text

from agent.ingestion.github.github_prompts import GITHUB_AGENT_PROMPT
from agent.ingestion.github.github_tools import get_repository_info
from agent.ingestion.github.service import sync_github
from agent.memory.github_memory import sync_github_memory
from app.database import engine
from schema.schema import GitHubAnalysis

load_dotenv()


class GitHubAgentState(TypedDict, total=False):
    sync_result: dict
    events: list
    themes: list
    analyses: list
    saved_count: int
    memory_sync: dict
    errors: list


PRIORITY_EVENT_TYPES = (
    "security_advisory",
    "ci_failure",
    "release",
    "issue",
    "pull_request",
)


def _external_id(event: dict) -> str:
    return f"github:{event['event_type']}:{event['external_id']}"


def sync_github_data(state: GitHubAgentState) -> dict:
    errors: list[str] = list(state.get("errors") or [])
    try:
        import asyncio

        sync_result = asyncio.run(sync_github())
    except Exception as error:
        errors.append(f"sync: {type(error).__name__}: {error!r}")
        sync_result = {"status": "failed", "error": str(error)}
    return {"sync_result": sync_result, "errors": errors}


def load_unanalyzed_events(state: GitHubAgentState) -> dict:
    limit = int(os.getenv("GITHUB_AGENT_EVENT_LIMIT", "15"))
    errors = list(state.get("errors") or [])

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, event_type, repo_full_name, external_id,
                       title, body, url, status, created_at_github
                FROM github_events
                WHERE event_type = ANY(CAST(:types AS text[]))
                ORDER BY created_at_github DESC NULLS LAST
                LIMIT :limit
                """
            ),
            {"types": list(PRIORITY_EVENT_TYPES), "limit": limit * 3},
        ).mappings().all()

    candidates = [dict(row) for row in rows]
    if not candidates:
        return {"events": [], "errors": errors}

    external_ids = [_external_id(event) for event in candidates]
    with engine.connect() as conn:
        existing = conn.execute(
            text(
                """
                SELECT document_external_id
                FROM discoveries
                WHERE document_external_id = ANY(CAST(:ids AS text[]))
                """
            ),
            {"ids": external_ids},
        ).fetchall()

    already = {row[0] for row in existing}
    events = [
        event
        for event in candidates
        if _external_id(event) not in already
    ][:limit]

    return {"events": events, "errors": errors}


def load_themes(state: GitHubAgentState) -> dict:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, name, description
                FROM themes
                WHERE is_active = TRUE
                ORDER BY id
                """
            )
        ).mappings().all()
    return {"themes": [dict(row) for row in rows]}


def analyze_events(state: GitHubAgentState) -> dict:
    llm = ChatOllama(
        model=os.getenv("OLLAMA_MODEL", "llama3.2"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        temperature=0,
    ).with_structured_output(GitHubAnalysis)

    themes = state.get("themes", [])
    theme_blob = json.dumps(themes, ensure_ascii=False)
    analyses = []
    errors = list(state.get("errors") or [])

    for event in state.get("events", []):
        repo_name = event.get("repo_full_name") or ""
        repo_context = {}
        try:
            repo_context = get_repository_info.invoke({"repo_name": repo_name})
        except Exception as error:
            errors.append(f"repo_info:{repo_name}: {error}")

        prompt = f"""{GITHUB_AGENT_PROMPT}

Themes JSON:
{theme_blob}

Repository context JSON:
{json.dumps(repo_context, ensure_ascii=False, default=str)[:2000]}

GitHub event:
event_type: {event.get('event_type')}
repo: {repo_name}
title: {event.get('title')}
status: {event.get('status')}
url: {event.get('url')}
created_at: {event.get('created_at_github')}
body: {(event.get('body') or '')[:3500]}

Return structured analysis fields only.
If this is routine noise, set severity=ignore, should_alert=false,
importance=low, and relevance_score < 0.3.
"""
        try:
            result: GitHubAnalysis = llm.invoke(prompt)
            analyses.append(
                {
                    "event": event,
                    "analysis": result.model_dump(),
                }
            )
        except Exception as error:
            errors.append(
                f"{_external_id(event)}: {type(error).__name__}: {error}"
            )

    return {"analyses": analyses, "errors": errors}


def save_discoveries(state: GitHubAgentState) -> dict:
    insert_q = text(
        """
        INSERT INTO discoveries (
          document_external_id, source_name, title, summary,
          what_happened, why_it_matters, importance, relevance_score,
          theme_ids, category, url, published_at, discovered_at
        ) VALUES (
          :document_external_id, :source_name, :title, :summary,
          :what_happened, :why_it_matters, :importance, :relevance_score,
          CAST(:theme_ids AS JSONB), :category, :url, :published_at, :discovered_at
        )
        ON CONFLICT (document_external_id) DO NOTHING
        """
    )
    saved = 0
    now = datetime.now(timezone.utc)

    with engine.begin() as conn:
        for row in state.get("analyses", []):
            event = row["event"]
            analysis = row["analysis"]

            if analysis.get("severity") == "ignore":
                continue
            if analysis.get("relevance_score", 0) < 0.3:
                continue
            if not analysis.get("should_alert", False) and analysis.get(
                "importance"
            ) == "low":
                continue

            result = conn.execute(
                insert_q,
                {
                    "document_external_id": _external_id(event),
                    "source_name": f"github:{event.get('event_type')}",
                    "title": event.get("title") or "GitHub event",
                    "summary": analysis.get("summary"),
                    "what_happened": analysis.get("what_happened"),
                    "why_it_matters": analysis.get("why_it_matters"),
                    "importance": analysis.get("importance"),
                    "relevance_score": analysis.get("relevance_score"),
                    "theme_ids": json.dumps(analysis.get("theme_ids") or []),
                    "category": analysis.get("category")
                    or analysis.get("severity")
                    or event.get("event_type"),
                    "url": event.get("url"),
                    "published_at": event.get("created_at_github"),
                    "discovered_at": now,
                },
            )
            if result.rowcount == 1:
                saved += 1

    return {"saved_count": saved}


def update_memory(state: GitHubAgentState) -> dict:
    """Embed new repos, events and GitHub discoveries so chat can use them."""
    errors = list(state.get("errors") or [])
    try:
        return {"memory_sync": sync_github_memory(), "errors": errors}
    except Exception as error:
        errors.append(f"memory: {type(error).__name__}: {error}")
        return {"memory_sync": {}, "errors": errors}


def _has_events(state: GitHubAgentState) -> str:
    return "load_themes" if state.get("events") else "update_memory"


builder = StateGraph(GitHubAgentState)
builder.add_node("sync_github_data", sync_github_data)
builder.add_node("load_unanalyzed_events", load_unanalyzed_events)
builder.add_node("load_themes", load_themes)
builder.add_node("analyze_events", analyze_events)
builder.add_node("save_discoveries", save_discoveries)
builder.add_node("update_memory", update_memory)

builder.set_entry_point("sync_github_data")
builder.add_edge("sync_github_data", "load_unanalyzed_events")
builder.add_conditional_edges(
    "load_unanalyzed_events",
    _has_events,
    {"load_themes": "load_themes", "update_memory": "update_memory"},
)
builder.add_edge("load_themes", "analyze_events")
builder.add_edge("analyze_events", "save_discoveries")
builder.add_edge("save_discoveries", "update_memory")
builder.add_edge("update_memory", END)

github_graph = builder.compile()
