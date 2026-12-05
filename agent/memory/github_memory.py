"""The user's GitHub as agent memory.

- sync_github_memory(): embeds repos, raw events (commits, PRs, issues, CI)
  and GitHub discoveries that are not in memory yet. Safe to call repeatedly.
- github_overview(): a live, structured snapshot (repos + recent activity)
  for the chat prompt, so counts and lists are exact rather than retrieved.
"""

from typing import Any

from sqlalchemy import text

from agent.memory.store import add_memories
from app.database import engine

BATCH = 32


def _add_in_batches(rows: list[dict[str, Any]]) -> int:
    total = 0
    for i in range(0, len(rows), BATCH):
        total += add_memories(rows[i : i + BATCH])
    return total


def _missing_repos() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT r.full_name, r.description, r.language, r.stars, r.forks,
                   r.is_private, r.html_url, r.github_updated_at
            FROM github_repositories r
            WHERE NOT EXISTS (SELECT 1 FROM memory_items m
                              WHERE m.kind = 'github_repo' AND m.ref_id = r.full_name)
        """)).mappings().all()
    return [
        {
            "kind": "github_repo",
            "ref_id": r["full_name"],
            "source_name": "github:repository",
            "title": f"GitHub repository {r['full_name']}",
            "content": (
                f"{r['description'] or 'No description.'} "
                f"Language: {r['language'] or 'unknown'}. Stars: {r['stars']}, forks: {r['forks']}. "
                f"{'Private' if r['is_private'] else 'Public'} repository."
            ),
            "metadata": {"url": r["html_url"], "published_at": r["github_updated_at"]},
        }
        for r in rows
    ]


def _missing_events() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT e.id, e.event_type, e.repo_full_name, e.title, e.body,
                   e.url, e.status, e.created_at_github
            FROM github_events e
            WHERE NOT EXISTS (SELECT 1 FROM memory_items m
                              WHERE m.kind = 'github_event' AND m.ref_id = e.id::text)
            ORDER BY e.created_at_github DESC NULLS LAST
        """)).mappings().all()
    return [
        {
            "kind": "github_event",
            "ref_id": str(r["id"]),
            "source_name": f"github:{r['event_type']}",
            "title": f"[{r['repo_full_name']}] {r['event_type']}: {r['title'] or ''}".strip(),
            "content": (
                f"Status: {r['status'] or 'n/a'}. "
                f"Date: {str(r['created_at_github'])[:10]}. "
                f"{(r['body'] or '')[:1500]}"
            ),
            "metadata": {
                "url": r["url"],
                "repo": r["repo_full_name"],
                "event_type": r["event_type"],
                "published_at": r["created_at_github"],
            },
        }
        for r in rows
    ]


def _missing_discoveries() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT d.document_external_id, d.source_name, d.title, d.summary,
                   d.category, d.importance, d.url, d.published_at
            FROM discoveries d
            WHERE NOT EXISTS (SELECT 1 FROM memory_items m
                              WHERE m.kind = 'discovery' AND m.ref_id = d.document_external_id)
        """)).mappings().all()
    return [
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
        for r in rows
    ]


def sync_github_memory() -> dict[str, int]:
    return {
        "repos": _add_in_batches(_missing_repos()),
        "events": _add_in_batches(_missing_events()),
        "discoveries": _add_in_batches(_missing_discoveries()),
    }


def github_overview(days: int = 14) -> str:
    """Exact snapshot of the user's GitHub for the chat prompt."""
    with engine.connect() as conn:
        repos = conn.execute(text("""
            SELECT full_name, language, stars, is_private, description
            FROM github_repositories
            ORDER BY github_updated_at DESC NULLS LAST
        """)).mappings().all()
        activity = conn.execute(text("""
            SELECT repo_full_name, event_type, count(*) AS n,
                   max(created_at_github) AS last_at
            FROM github_events
            WHERE created_at_github >= now() - make_interval(days => :days)
            GROUP BY 1, 2
            ORDER BY last_at DESC
        """), {"days": days}).mappings().all()
        ci = conn.execute(text("""
            SELECT repo_full_name, title, created_at_github
            FROM github_events
            WHERE event_type = 'ci_failure'
            ORDER BY created_at_github DESC NULLS LAST
            LIMIT 5
        """)).mappings().all()

    if not repos:
        return "The user's GitHub: no repositories synced yet."

    lines = [f"The user's GitHub (live data, exact). Repositories ({len(repos)}):"]
    for r in repos:
        desc = (r["description"] or "").strip()[:80]
        lines.append(
            f"- {r['full_name']} ({r['language'] or 'n/a'}, {r['stars']} stars, "
            f"{'private' if r['is_private'] else 'public'})" + (f": {desc}" if desc else "")
        )

    lines.append(f"\nActivity in the last {days} days (repo, type, count, latest):")
    if activity:
        for a in activity:
            lines.append(
                f"- {a['repo_full_name']}: {a['n']} {a['event_type']} "
                f"(latest {str(a['last_at'])[:10]})"
            )
    else:
        lines.append("- none")

    if ci:
        lines.append("\nMost recent CI failures:")
        for c in ci:
            lines.append(f"- {c['repo_full_name']}: {c['title']} ({str(c['created_at_github'])[:10]})")

    return "\n".join(lines)
